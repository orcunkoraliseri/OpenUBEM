"""Fresh air and economizer of the U.S. HVAC templates, against hand calculations.

One adiabatic zone (10 x 10 x 3 m) with constant weather, constant infiltration
and constant equipment gains has a steady load that can be computed by hand.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from openubem.gpusim.backends.general_host import run_general_host
from openubem.gpusim.general_model import (
    _compile_one_general_building,
    pack_compiled_general_buildings,
)
from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim
from openubem.gpusim.weather import WeatherSeries

PB = 101325.0
SPH = 6
PEOPLE = 4
PER_PERSON = 0.01
V_OA = PEOPLE * PER_PERSON
V_INF = 0.1
T_HEAT, T_COOL = 20.0, 24.0
T_SUP_HEAT, T_SUP_COOL = 50.0, 12.8
HFG = 2.501e6


def _cp(w: float) -> float:
    return 1004.84 + max(w, 1.0e-5) * 1858.95


def _rho(t: float, w: float) -> float:
    return PB / (287.0 * (t + 273.15) * (1.0 + 1.6077687 * max(w, 1.0e-5)))


RHO_STD = _rho(20.0, 0.0)


def _weather(t_out: float, w_out: float) -> WeatherSeries:
    n_run, n_day = 8760 * SPH, 24 * SPH
    values = {
        "dry_bulb": t_out,
        "dew_point": t_out - 10.0,
        "rel_hum": 50.0,
        "baro_press": PB,
        "hum_rat": w_out,
        "horiz_ir": 300.0,
        "sky_temp": t_out,
        "wind_speed": 0.0,
        "wind_dir": 0.0,
        "wet_bulb": t_out - 3.0,
        "is_rain": 0.0,
        "dni": 0.0,
        "dhi": 0.0,
        "solcos_x": 0.0,
        "solcos_y": 0.0,
        "solcos_z": 0.0,
    }
    arrays: dict[str, np.ndarray] = {}
    for name, value in values.items():
        arrays[name] = np.full(n_run, value)
        arrays[f"warmup_{name}"] = np.full(n_day, value)
    return WeatherSeries(elevation=0.0, steps_per_hour=SPH, **arrays)


def _surfaces(zone: str, x0: float) -> list[str]:
    a, b = x0, x0 + 10.0
    faces = {
        "S": ("Wall", [(a, 0, 3), (a, 0, 0), (b, 0, 0), (b, 0, 3)]),
        "E": ("Wall", [(b, 0, 3), (b, 0, 0), (b, 10, 0), (b, 10, 3)]),
        "N": ("Wall", [(b, 10, 3), (b, 10, 0), (a, 10, 0), (a, 10, 3)]),
        "W": ("Wall", [(a, 10, 3), (a, 10, 0), (a, 0, 0), (a, 0, 3)]),
        "R": ("Roof", [(a, 10, 3), (a, 0, 3), (b, 0, 3), (b, 10, 3)]),
        "F": ("Floor", [(a, 0, 0), (a, 10, 0), (b, 10, 0), (b, 0, 0)]),
    }
    out = []
    for key, (kind, verts) in faces.items():
        coords = ",".join(f"{v}" for p in verts for v in p)
        out.append(
            f"BuildingSurface:Detailed,{zone}_{key},{kind},Cons,{zone},,Adiabatic,,"
            f"NoSun,NoWind,autocalculate,4,{coords};"
        )
    return out


def _zone_template(
    zone: str,
    kind: str,
    *,
    oa: tuple[str, str, str, str] = ("Flow/Person", "0.01", "0", "0"),
    supply: str = "1.0",
    dsoa: str = "",
) -> str:
    oa_text = ",".join(oa)
    if kind == "unitary":
        return (
            f"HVACTemplate:Zone:Unitary,{zone},Sys_{zone},Tstat,{supply},,,{oa_text},,,None,,"
            f"autosize,SystemSupplyAirTemperature,12.8,11.11,SystemSupplyAirTemperature,50,30,"
            f"{dsoa};"
        )
    if kind == "vav":
        return (
            f"HVACTemplate:Zone:VAV,{zone},Sys_{zone},Tstat,{supply},,,Constant,0.3,,,{oa_text};"
        )
    return (
        f"HVACTemplate:Zone:FanCoil,{zone},Tstat,{supply},,,{oa_text};"
    )


def _system(zone: str, kind: str, economizer: str, availability: str = "") -> str:
    if kind == "unitary":
        fields = [f"Sys_{zone}", availability, "Tstat"] + [""] * 48
        fields[22] = "autosize"
        fields[24] = economizer
        return "HVACTemplate:System:Unitary," + ",".join(fields) + ";"
    fields = [f"Sys_{zone}", availability] + [""] * 56
    fields[27] = economizer
    return "HVACTemplate:System:PackagedVAV," + ",".join(fields) + ";"


def _idf(
    gain_w: float,
    zones: list[tuple[str, str]],
    extra: list[str] | None = None,
) -> str:
    parts = [
        "Version,23.1;",
        f"Timestep,{SPH};",
        "Building,Box,0,City,0.04,0.4,FullExterior,25,6;",
        "RunPeriod,Run,1,1,,12,31,,Sunday,No,No,No,Yes,Yes;",
        "GlobalGeometryRules,UpperLeftCorner,Counterclockwise,Relative;",
        "Material:NoMass,Panel,MediumRough,2.0,0.9,0.7,0.7;",
        "Construction,Cons,Panel;",
        "Schedule:Constant,One,,1;",
        "Schedule:Constant,Zero,,0;",
        f"Schedule:Constant,Heat,,{T_HEAT};",
        f"Schedule:Constant,Cool,,{T_COOL};",
        "HVACTemplate:Thermostat,Tstat,Heat,,Cool;",
    ]
    for i, (name, hvac) in enumerate(zones):
        parts += [f"Zone,{name},0,0,0,0,1,1,3,300,100;", *_surfaces(name, 20.0 * i)]
        parts += [
            f"People,P_{name},{name},One,People,{PEOPLE},,,0.3,autocalculate,Zero;",
            f"ElectricEquipment,E_{name},{name},One,EquipmentLevel,{gain_w},,,0,0,0;",
            f"ZoneInfiltration:DesignFlowRate,I_{name},{name},One,Flow/Zone,{V_INF},,,,1,0,0,0;",
        ]
        parts.append(hvac)
    return "\n".join(parts + (extra or [])) + "\n"


def _single(
    gain_w: float,
    kind: str,
    *,
    economizer: str = "NoEconomizer",
    availability: str = "",
    **template: object,
) -> str:
    hvac = [_zone_template("Z1", kind, **template)]
    if kind != "fancoil":
        hvac.append(_system("Z1", kind, economizer, availability))
    return _idf(gain_w, [("Z1", "\n".join(hvac))])


def _compile(text: str, weather: WeatherSeries, name: str = "box") -> dict:
    return _compile_one_general_building(
        text, name, [Path(".")], weather, compute_shading=False
    )


def _run(idf: str, t_out: float, w_out: float = 0.004):
    weather = _weather(t_out, w_out)
    adapted, _ = adapt_us_idf_for_gpusim(idf)
    batch = pack_compiled_general_buildings(
        [_compile(adapted, weather)], np.zeros(1, dtype=np.int32)
    )
    return batch, run_general_host(batch, [weather], max_workers=1)


def _mean_w(hourly_j: np.ndarray) -> float:
    return float(np.sum(hourly_j)) / (8760.0 * 3600.0)


def _room_heating_w(gain_w: float, t_out: float, w: float) -> float:
    return _rho(t_out, w) * V_INF * _cp(w) * (T_HEAT - t_out) - gain_w


@pytest.mark.parametrize("kind", ["unitary", "fancoil", "vav"])
def test_fresh_air_heating_matches_hand_calculation(kind: str) -> None:
    t_out, w, gain = -5.0, 0.004, 500.0
    supply = 2.0 if kind == "vav" else 1.0
    _, res = _run(_single(gain, kind, supply=f"{supply}"), t_out, w)

    q_room = _room_heating_w(gain, t_out, w)
    m_room = q_room / (_cp(w) * (T_SUP_HEAT - T_HEAT))
    m_design = RHO_STD * supply
    m_oa_min = RHO_STD * V_OA
    m_oa = {
        "unitary": m_oa_min * m_room / m_design,
        "fancoil": m_oa_min,
        "vav": m_oa_min * max(m_room, 0.3 * m_design) / m_design,
    }[kind]
    q_coil = q_room + m_oa * _cp(w) * (T_HEAT - t_out)

    assert _mean_w(res.hourly_heating_j) == pytest.approx(q_room, rel=3e-3)
    assert _mean_w(res.hourly_coil_heating_j) == pytest.approx(q_coil, rel=3e-3)
    assert _mean_w(res.hourly_coil_cooling_j) == 0.0
    assert _mean_w(res.hourly_coil_latent_j) == 0.0


def test_autosized_design_flow_is_the_peak_room_load() -> None:
    t_out, w, gain = -5.0, 0.004, 500.0
    _, res = _run(_single(gain, "unitary", supply="autosize"), t_out, w)

    q_room = _room_heating_w(gain, t_out, w)
    v_design = q_room / (_cp(w) * (T_SUP_HEAT - T_HEAT)) / RHO_STD
    q_coil = q_room + RHO_STD * V_OA * _cp(w) * (T_HEAT - t_out)

    assert res.zone_design_flow_m3_s[0] == pytest.approx(v_design, rel=3e-3)
    assert _mean_w(res.hourly_coil_heating_j) == pytest.approx(q_coil, rel=3e-3)


@pytest.mark.parametrize("economizer", ["NoEconomizer", "DifferentialDryBulb"])
@pytest.mark.parametrize("t_out", [5.0, 18.0, 30.0])
def test_dry_bulb_economizer_matches_hand_calculation(
    economizer: str, t_out: float
) -> None:
    w, gain, supply = 0.004, 5000.0, 1.0
    _, res = _run(_single(gain, "unitary", economizer=economizer), t_out, w)

    q_room = gain - _rho(t_out, w) * V_INF * _cp(w) * (T_COOL - t_out)
    m_sup = q_room / (_cp(w) * (T_COOL - T_SUP_COOL))
    m_oa = RHO_STD * V_OA * m_sup / (RHO_STD * supply)
    if economizer == "DifferentialDryBulb" and t_out < T_COOL:
        m_oa = max(m_oa, m_sup * min((T_COOL - T_SUP_COOL) / (T_COOL - t_out), 1.0))
    q_coil = max(q_room - m_oa * _cp(w) * (T_COOL - t_out), 0.0)

    assert _mean_w(res.hourly_cooling_j) == pytest.approx(q_room, rel=3e-3)
    assert _mean_w(res.hourly_coil_cooling_j) == pytest.approx(q_coil, rel=5e-3, abs=2.0)
    assert _mean_w(res.hourly_coil_heating_j) == 0.0


def test_latent_load_of_humid_outdoor_air() -> None:
    t_out, w_out, gain, supply = 30.0, 0.016, 5000.0, 1.0
    _, res = _run(_single(gain, "unitary"), t_out, w_out)

    pws = 1479.0
    w_sat = 0.621945 * pws / (PB - pws)
    m_inf = _rho(t_out, w_out) * V_INF
    q_inf = m_inf * _cp(w_out) * (t_out - T_COOL)
    w_zone = w_out
    for _ in range(20):
        m_sup = (gain + q_inf) / (_cp(w_zone) * (T_COOL - T_SUP_COOL))
        w_zone = (m_inf * w_out + m_sup * w_sat) / (m_inf + m_sup)
    f_oa = V_OA / supply
    latent = m_sup * ((1.0 - f_oa) * w_zone + f_oa * w_out - w_sat) * HFG
    sensible = gain + q_inf + f_oa * m_sup * _cp(w_zone) * (t_out - T_COOL)

    assert _mean_w(res.hourly_coil_latent_j) == pytest.approx(latent, rel=1e-2)
    assert _mean_w(res.hourly_coil_cooling_j) == pytest.approx(sensible + latent, rel=1e-2)


def test_unavailable_system_neither_conditions_nor_ventilates() -> None:
    _, res = _run(_single(500.0, "unitary", availability="Zero"), -5.0)

    assert _mean_w(res.hourly_heating_j) == 0.0
    assert _mean_w(res.hourly_coil_heating_j) == 0.0


@pytest.mark.parametrize(
    ("oa", "expected"),
    [
        (("Flow/Person", "0.01", "0", "0"), 0.04),
        (("Flow/Area", "0", "0.0003", "0"), 0.03),
        (("Flow/Zone", "0", "0", "0.05"), 0.05),
        (("Sum", "0.01", "0.0003", "0.05"), 0.12),
        (("Maximum", "0.01", "0.0003", "0.05"), 0.05),
        (("Flow/Person", "", "0", "0"), 4 * 0.00944),
        (("DetailedSpecification", "", "", ""), 0.02),
    ],
)
def test_outdoor_air_methods(oa: tuple[str, str, str, str], expected: float) -> None:
    detailed = oa[0] == "DetailedSpecification"
    idf = _single(500.0, "unitary", oa=oa, dsoa="Spec" if detailed else "")
    if detailed:
        idf += "DesignSpecification:OutdoorAir,Spec,Flow/Zone,0,0,0.02;\n"
    adapted, _ = adapt_us_idf_for_gpusim(idf)
    item = _compile(adapted, _weather(-5.0, 0.004))

    assert item["zones"][0]["sys"]["v_oa"] == pytest.approx(expected)


def test_no_fresh_air_is_bit_identical_and_a_neighbour_does_not_change_it() -> None:
    weather = _weather(-5.0, 0.004)
    without = _single(500.0, "unitary", oa=("Flow/Person", "0", "0", "0"))
    adapted, _ = adapt_us_idf_for_gpusim(without)
    assert "OpenUBEM:ZoneOutdoorAir" not in adapted
    fresh, _ = adapt_us_idf_for_gpusim(_single(500.0, "unitary"))
    stripped = "\n\n".join(
        block
        for block in fresh.rstrip("\n").split("\n\n")
        if not block.startswith("OpenUBEM")
    )
    assert stripped + "\n" == adapted

    alone = pack_compiled_general_buildings(
        [_compile(adapted, weather)], np.zeros(1, dtype=np.int32)
    )
    mixed = pack_compiled_general_buildings(
        [_compile(adapted, weather, "a"), _compile(fresh, weather, "b")],
        np.zeros(2, dtype=np.int32),
    )
    assert alone.zone_sys is None
    res_alone = run_general_host(alone, [weather], max_workers=1)
    res_mixed = run_general_host(mixed, [weather], max_workers=1)

    np.testing.assert_array_equal(res_alone.hourly_heating_j[0], res_mixed.hourly_heating_j[0])
    np.testing.assert_array_equal(res_alone.hourly_coil_heating_j, res_alone.hourly_heating_j)
    np.testing.assert_allclose(
        res_mixed.hourly_coil_heating_j[0], res_alone.hourly_heating_j[0], rtol=1e-6
    )
    assert np.sum(res_mixed.hourly_coil_heating_j[1]) > np.sum(res_mixed.hourly_heating_j[1])


@pytest.mark.parametrize(
    "text",
    [
        _single(500.0, "unitary", economizer="FixedDryBulb"),
        _single(500.0, "unitary", economizer="DifferentialEnthalpy"),
    ],
)
def test_unsupported_economizer_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="unsupported economizer"):
        adapt_us_idf_for_gpusim(text)


def test_pws_constant_matches_the_engine() -> None:
    adapted, _ = adapt_us_idf_for_gpusim(_single(500.0, "unitary"))
    item = _compile(adapted, _weather(30.0, 0.016))

    assert item["zones"][0]["sys"]["pws"] == pytest.approx(1479.0, rel=2e-3)
    assert math.isclose(item["zones"][0]["sys"]["t_cool"], T_SUP_COOL)
