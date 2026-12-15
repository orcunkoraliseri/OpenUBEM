"""Offline unit tests for openubem.scenarios.diff_check and ashp_retrofit."""
from __future__ import annotations

import pytest

from openubem.scenarios.ashp_retrofit import (
    AshpSpec,
    audit_ashp_spf,
    build_ashp_plant_config,
    check_low_flow_readiness,
    size_buffer_tank_liters,
)
from openubem.scenarios.diff_check import diff_idf_variants

_BASE_IDF = """
Version, 23.1;
Schedule:Compact,
  OfficeHeat,
  Temperature,
  Through: 12/31,
  For: AllDays,
  Until: 24:00, 20.0;
Lights,
  OfficeLights,
  Zone1,
  AlwaysOn,
  Watts/Area,
  ,
  10.0;
"""

_CLEAN_LIGHTS_VARIANT = """
Version, 23.1;
Schedule:Compact,
  OfficeHeat,
  Temperature,
  Through: 12/31,
  For: AllDays,
  Until: 24:00, 20.0;
Lights,
  OfficeLights,
  Zone1,
  AlwaysOn,
  Watts/Area,
  ,
  6.0;
"""

_DIRTY_SCHEDULE_VARIANT = """
Version, 23.1;
Schedule:Compact,
  OfficeHeat,
  Temperature,
  Through: 12/31,
  For: AllDays,
  Until: 24:00, 18.0;
Lights,
  OfficeLights,
  Zone1,
  AlwaysOn,
  Watts/Area,
  ,
  6.0;
"""


def test_idf_diff_check_catches_unintended_schedule_drift() -> None:
    """Verify diff_idf_variants passes approved edits and flags unapproved types."""
    clean = diff_idf_variants(_BASE_IDF, _CLEAN_LIGHTS_VARIANT, {"LIGHTS"})
    assert clean["passed"] is True
    assert clean["changed_object_types"] == ["LIGHTS"]
    assert clean["unexpected_changed_types"] == []

    dirty = diff_idf_variants(_BASE_IDF, _DIRTY_SCHEDULE_VARIANT, {"LIGHTS"})
    assert dirty["passed"] is False
    assert "SCHEDULE:COMPACT" in dirty["unexpected_changed_types"]


def test_ashp_spec_buffer_low_flow_and_spf_audit() -> None:
    """Verify ASHP plant configuration, buffer rule, low-flow check, and SPF audit."""
    spec = AshpSpec(n_stages=4, total_capacity_kw=400.0, buffer_liters_per_kw=20.0)
    cfg = build_ashp_plant_config(spec)
    assert cfg["stage_capacity_kw"] == 100.0
    assert cfg["buffer_tank_liters"] == 2000.0
    assert cfg["defrost_control"] == "TimedEmpirical"
    assert size_buffer_tank_liters(150.0, 20.0) == 3000.0

    with pytest.raises(ValueError, match="buffer_liters_per_kw"):
        AshpSpec(buffer_liters_per_kw=10.0)

    readiness = check_low_flow_readiness({55.0: 10.0, 50.0: 35.0, 45.0: 120.0}, 50.0)
    assert readiness["lowest_ready_supply_c"] == 50.0
    assert readiness["requires_emitter_upsizing"] is False

    ok = audit_ashp_spf(300000.0, 100000.0, peak_heat_kw=140.0, peak_elec_kw=55.0)
    assert ok["status"] == "PASS"
    assert ok["spf"] == 3.0

    suspect = audit_ashp_spf(450000.0, 100000.0, peak_heat_kw=140.0, peak_elec_kw=20.0)
    assert suspect["status"] == "SUSPECT"
    assert "spf_above_upper_bound_check_defrost_and_aux" in suspect["flags"]
    assert "winter_peak_elec_implausibly_low_for_cold_cop" in suspect["flags"]
