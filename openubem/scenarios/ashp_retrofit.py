"""Opt-in air-to-water heat pump (ASHP) sizing, low-flow check, and SPF audit."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AshpSpec:
    """Configuration for staged parallel air-to-water heat pump retrofits.

    Attributes:
        n_stages: Number of parallel HeatPump:PlantLoop:EIR:Heating units.
        total_capacity_kw: Total design heating capacity across all stages in kW.
        defrost_control: EnergyPlus defrost mode ('TimedEmpirical' or 'OnDemand').
        max_defrost_drybulb_c: Maximum outdoor dry-bulb temperature for defrost.
        min_source_inlet_c: Compressor low-ambient lockout temperature in deg C.
        supply_temp_cold_c: Weather-compensated loop supply at cold outdoor temp.
        supply_temp_mild_c: Weather-compensated loop supply at mild outdoor temp.
        outdoor_cold_c: Cold outdoor reset anchor in degrees Celsius.
        outdoor_mild_c: Mild outdoor reset anchor in degrees Celsius.
        buffer_liters_per_kw: Buffer tank sizing rule (recommended 15 to 25 L/kW).
    """

    n_stages: int = 4
    total_capacity_kw: float = 200.0
    defrost_control: str = "TimedEmpirical"
    max_defrost_drybulb_c: float = 6.0
    min_source_inlet_c: float = -18.0
    supply_temp_cold_c: float = 55.0
    supply_temp_mild_c: float = 35.0
    outdoor_cold_c: float = -5.0
    outdoor_mild_c: float = 15.0
    buffer_liters_per_kw: float = 20.0

    def __post_init__(self) -> None:
        if self.n_stages < 1:
            raise ValueError(f"n_stages must be >= 1; got {self.n_stages}")
        if self.total_capacity_kw <= 0.0:
            raise ValueError("total_capacity_kw must be > 0")
        if self.defrost_control not in {"TimedEmpirical", "OnDemand", "Timed"}:
            raise ValueError(
                "defrost_control must be non-blank ('TimedEmpirical', "
                f"'OnDemand', or 'Timed'); got {self.defrost_control!r}"
            )
        if not (15.0 <= self.buffer_liters_per_kw <= 25.0):
            raise ValueError(
                "buffer_liters_per_kw must lie in [15, 25] L/kW; "
                f"got {self.buffer_liters_per_kw}"
            )


def size_buffer_tank_liters(
    stage_capacity_kw: float,
    liters_per_kw: float = 20.0,
) -> float:
    """Compute rule-based hydronic buffer tank volume from per-stage kW capacity.

    Args:
        stage_capacity_kw: Thermal capacity of one ASHP stage in kW.
        liters_per_kw: Specific buffer volume between 15 and 25 L/kW.

    Returns:
        Recommended buffer tank volume in liters.
    """
    if stage_capacity_kw <= 0.0:
        raise ValueError("stage_capacity_kw must be > 0")
    if not (15.0 <= liters_per_kw <= 25.0):
        raise ValueError("liters_per_kw must be between 15 and 25")
    return float(stage_capacity_kw) * float(liters_per_kw)


def build_ashp_plant_config(spec: AshpSpec) -> dict[str, Any]:
    """Generate a validated EnergyPlus staged ASHP configuration payload.

    Args:
        spec: AshpSpec sizing and control parameters.

    Returns:
        Dictionary describing staged capacities, load fractions, defrost fields,
        outdoor reset schedule, and buffer tank sizing.
    """
    stage_kw = spec.total_capacity_kw / float(spec.n_stages)
    stage_w = stage_kw * 1000.0
    load_ranges_w = [
        (round(i * stage_w, 2), round((i + 1) * stage_w, 2))
        for i in range(spec.n_stages)
    ]
    buffer_liters = size_buffer_tank_liters(stage_kw, spec.buffer_liters_per_kw)

    return {
        "object_type": "HeatPump:PlantLoop:EIR:Heating",
        "condenser_type": "AirSource",
        "n_stages": spec.n_stages,
        "stage_capacity_kw": round(stage_kw, 3),
        "load_ranges_w": load_ranges_w,
        "defrost_control": spec.defrost_control,
        "max_defrost_drybulb_c": spec.max_defrost_drybulb_c,
        "min_source_inlet_c": spec.min_source_inlet_c,
        "outdoor_air_reset": {
            "setpoint_at_outdoor_low_c": spec.supply_temp_cold_c,
            "outdoor_low_c": spec.outdoor_cold_c,
            "setpoint_at_outdoor_high_c": spec.supply_temp_mild_c,
            "outdoor_high_c": spec.outdoor_mild_c,
        },
        "buffer_tank_liters": round(buffer_liters, 1),
    }


def check_low_flow_readiness(
    cold_hours_by_supply_c: dict[float, float],
    max_acceptable_cold_hours: float = 50.0,
) -> dict[str, Any]:
    """Evaluate existing emitter readiness across stepped flow temperatures.

    Args:
        cold_hours_by_supply_c: Mapping from supply temperature in deg C (e.g.
            55.0, 50.0, 45.0) to occupied winter cold hours below target.
        max_acceptable_cold_hours: Threshold for declaring a supply level ready.

    Returns:
        Summary listing ready temperatures, lowest viable supply temperature, and
        whether emitter upsizing is required before heat pump conversion.
    """
    if not cold_hours_by_supply_c:
        raise ValueError("cold_hours_by_supply_c must not be empty")

    ordered = sorted(cold_hours_by_supply_c.items(), key=lambda kv: kv[0], reverse=True)
    ready = [t for t, hrs in ordered if float(hrs) <= max_acceptable_cold_hours]
    lowest_ready = min(ready) if ready else None

    return {
        "evaluated_supply_temps_c": [float(t) for t, _ in ordered],
        "ready_supply_temps_c": [float(t) for t in ready],
        "lowest_ready_supply_c": lowest_ready,
        "requires_emitter_upsizing": lowest_ready is None,
    }


def audit_ashp_spf(
    annual_heat_kwh: float,
    annual_elec_kwh: float,
    peak_heat_kw: float,
    peak_elec_kw: float,
    min_spf: float = 2.0,
    max_spf: float = 4.0,
) -> dict[str, Any]:
    """Audit ASHP Seasonal Performance Factor and peak power plausibility.

    Args:
        annual_heat_kwh: Annual delivered thermal heating energy in kWh.
        annual_elec_kwh: Annual ASHP + auxiliary pump electricity in kWh.
        peak_heat_kw: Peak design thermal output in kW.
        peak_elec_kw: Peak electrical demand in kW.
        min_spf: Lower plausible UK/EU ASHP SPF threshold.
        max_spf: Upper plausible SPF threshold (above flags missing defrost/aux).

    Returns:
        Audit dictionary with computed spf, status ('PASS' or 'SUSPECT'), and
        diagnostic reason flags.
    """
    if annual_elec_kwh <= 0.0 or annual_heat_kwh < 0.0:
        raise ValueError("annual_elec_kwh must be > 0 and annual_heat_kwh >= 0")

    spf = float(annual_heat_kwh) / float(annual_elec_kwh)
    flags: list[str] = []
    if spf > max_spf:
        flags.append("spf_above_upper_bound_check_defrost_and_aux")
    if spf < min_spf:
        flags.append("spf_below_lower_bound_check_lockout_or_backup")
    if peak_heat_kw > 0.0 and peak_elec_kw < (peak_heat_kw / 3.5):
        flags.append("winter_peak_elec_implausibly_low_for_cold_cop")

    return {
        "spf": round(spf, 4),
        "status": "PASS" if not flags else "SUSPECT",
        "flags": flags,
    }
