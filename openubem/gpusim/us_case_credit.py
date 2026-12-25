"""Refrigerated case credits (EnergyPlus 23.1 ``RefrigeratedCase.cc``) as kernel inputs.

Citations: input processing ``GetRefrigerationInput`` lines 665-669, 973-979,
1301-1354; ``RefrigCaseData::CalculateCase`` lines 11153-11464.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from openubem.gpusim.subset import ParsedIdfObject
from openubem.gpusim.us_other_energy import (
    _CASE_IDX,
    _build_schedule_cache,
    _field,
    _float_field,
    _resolve_hourly_schedule,
)

CASE_BLOCK_TYPE = "OPENUBEM:ZONEREFRIGERATIONCASE"
CASE_CURVE_TYPE = "OPENUBEM:REFRIGERATIONCASECURVE"
CASE_PAR_STRIDE = 24
CASE_HOUR_STRIDE = 4

AS_TYPES: dict[str, int] = {
    "none": 0,
    "constant": 1,
    "relativehumidity": 2,
    "linear": 2,
    "dewpoint": 3,
    "heatbalance": 4,
}
LAT_TYPES: dict[str, int] = {
    "casetemperaturemethod": 0,
    "relativehumiditymethod": 1,
    "dewpointmethod": 2,
}
RAIR = 0.3169
_CURVE_TERMS: dict[str, int] = {
    "curve:linear": 2,
    "curve:quadratic": 3,
    "curve:cubic": 4,
}


def _standard_pressure_pa(by_type: dict[str, list[ParsedIdfObject]]) -> float:
    sites = by_type.get("SITE:LOCATION", [])
    elevation = _float_field(sites[0], 4, 0.0) if sites else 0.0
    return 101325.0 * (1.0 - 2.25577e-5 * elevation) ** 5.2559


def _psat_pa(t_c: float) -> float:
    k = t_c + 273.15
    if t_c < 0.0:
        v = (
            -5.6745359e3 / k + 6.3925247 - 9.677843e-3 * k + 6.2215701e-7 * k**2
            + 2.0747825e-9 * k**3 - 9.484024e-13 * k**4 + 4.1635019 * np.log(k)
        )
    else:
        v = (
            -5.8002206e3 / k + 1.3914993 - 4.8640239e-2 * k + 4.1764768e-5 * k**2
            - 1.4452093e-8 * k**3 + 6.5459673 * np.log(k)
        )
    return float(np.exp(v))


def _dew_point_c(t_c: float, rh_pct: float, pb: float) -> float:
    target = _psat_pa(t_c) * rh_pct / 100.0
    target = min(target, 0.99 * pb)
    lo, hi = -100.0, 100.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if _psat_pa(mid) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _curve(curve: ParsedIdfObject) -> tuple[list[float], float, float, float, float]:
    """Coefficients, input limits and output limits of an embedded case curve."""
    terms = _CURVE_TERMS.get(_field(curve, 0).casefold())
    if terms is None:
        raise ValueError(f"Unsupported case curve type: {_field(curve, 0)}")
    coef = [_float_field(curve, 2 + k, 0.0) for k in range(terms)]
    coef += [0.0] * (4 - terms)
    base = 2 + terms
    return (
        coef,
        _float_field(curve, base, -1.0e30),
        _float_field(curve, base + 1, 1.0e30),
        _float_field(curve, base + 2, -1.0e30),
        _float_field(curve, base + 3, 1.0e30),
    )


def _curve_value(curve: ParsedIdfObject, x: float) -> float:
    c, xmin, xmax, omin, omax = _curve(curve)
    xc = min(max(x, xmin), xmax)
    y = c[0] + c[1] * xc + c[2] * xc**2 + c[3] * xc**3
    return min(max(y, omin), omax)


def build_zone_cases(
    by_type: dict[str, list[ParsedIdfObject]],
    objects: list[ParsedIdfObject],
    search_dirs: list[Path],
) -> dict[str, list[tuple[np.ndarray, np.ndarray]]]:
    """``{zone name casefolded: [(constants, hourly [8760, 4]), ...]}``.

    Constants follow ``CASE_PAR_STRIDE``; the hourly columns are case on,
    case lighting W, case credit fraction and drip-down fraction.
    """
    blocks = by_type.get(CASE_BLOCK_TYPE, [])
    if not blocks:
        return {}
    consts, compacts, files = _build_schedule_cache(objects, search_dirs)
    curves = {_field(c, 1).casefold(): c for c in by_type.get(CASE_CURVE_TYPE, [])}
    pb_std = _standard_pressure_pa(by_type)

    def num(obj: ParsedIdfObject, name: str, default: float = 0.0) -> float:
        return _float_field(obj, _CASE_IDX[name], default)

    def text(obj: ParsedIdfObject, name: str, default: str = "") -> str:
        return _field(obj, _CASE_IDX[name], default)

    def sched(name: str, default: float) -> np.ndarray:
        return _resolve_hourly_schedule(
            name, consts, compacts, files, search_dirs, default
        )

    out: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {}
    for ca in blocks:
        length = num(ca, "Case Length")
        t_rated = num(ca, "Rated Ambient Temperature", 23.9)
        rh_rated = num(ca, "Rated Ambient Relative Humidity", 55.0)
        t_case = num(ca, "Case Operating Temperature")
        total_cap = num(ca, "Rated Total Cooling Capacity per Unit Length")
        lhr = num(ca, "Rated Latent Heat Ratio")
        rtf = num(ca, "Rated Runtime Fraction", 0.85)
        light_std = num(ca, "Standard Case Lighting Power per Unit Length")
        light_inst = num(ca, "Installed Case Lighting Power per Unit Length", light_std)
        f_light = num(ca, "Fraction of Lighting Energy to Case", 1.0)
        as_per_m = num(ca, "Case Anti-Sweat Heater Power per Unit Length")
        f_as = num(ca, "Fraction of Anti-Sweat Heater Energy to Case")
        fan_std = num(ca, "Standard Case Fan Power per Unit Length")
        height = num(ca, "Case Height", 1.5)
        sens_credit = (
            total_cap * (1.0 - lhr) * rtf * length
            - (light_std * f_light + as_per_m * f_as + fan_std) * length
        )
        as_type = AS_TYPES[text(ca, "Anti-Sweat Heater Control Type", "None").casefold() or "none"]
        rated_dp = _dew_point_c(t_rated, rh_rated, pb_std)
        rcase = 0.0
        if as_type == 4 and height > 0.0:
            denom = as_per_m / height - (rated_dp - t_rated) / RAIR
            rcase = max(0.0, (rated_dp - t_case) / denom)

        lat_type = LAT_TYPES[
            text(ca, "Latent Case Credit Curve Type", "CaseTemperatureMethod").casefold()
            or "casetemperaturemethod"
        ]
        curve = curves[text(ca, "Latent Case Credit Curve Name").casefold()]
        coef, xmin, xmax, omin, omax = _curve(curve)
        if lat_type == 0:
            coef = [_curve_value(curve, t_case), 0.0, 0.0, 0.0]
        ra = min(0.8, num(ca, "Under Case HVAC Return Air Fraction"))
        ra_factor = (1.0 - (0.8 - ra) / 0.8) * 0.5

        par = np.array(
            [
                t_rated, rh_rated, t_case, sens_credit,
                total_cap * length * lhr * rtf, f_light, as_per_m * length, f_as,
                as_type, num(ca, "Humidity at Zero Anti-Sweat Heater Energy"),
                num(ca, "Minimum Anti-Sweat Heater Power per Unit Length") * length,
                height, rated_dp, rcase, lat_type, *coef, xmin, xmax, omin, omax,
                ra_factor,
            ],
            dtype=np.float32,
        )

        on = sched(text(ca, "Availability Schedule Name"), 1.0) > 0.0
        light = sched(text(ca, "Case Lighting Schedule Name"), 1.0) * light_inst * length
        credit = sched(text(ca, "Case Credit Fraction Schedule Name"), 1.0)
        if (text(ca, "Case Defrost Type", "OffCycle").casefold() or "offcycle") == "none":
            drip = np.zeros(8760)
        else:
            defrost = sched(text(ca, "Case Defrost Schedule Name"), 0.0)
            drip_name = text(ca, "Case Defrost Drip-Down Schedule Name")
            drip = np.maximum(sched(drip_name, 0.0), defrost) if drip_name else defrost
        hours = np.stack([on, light, credit, drip], axis=1).astype(np.float32)
        out.setdefault(text(ca, "Zone Name").casefold(), []).append((par, hours))
    return out
