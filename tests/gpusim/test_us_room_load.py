"""Room loads of the U.S. files: the parts EnergyPlus has and the engine must follow."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np
import pytest

from openubem.gpusim.backends.general_cuda import run_general_cuda
from openubem.gpusim.backends.general_host import run_general_host
from openubem.gpusim.general_model import (
    _compile_one_general_building,
    pack_compiled_general_buildings,
)
from openubem.gpusim.physics.glazing import energyplus_glazing
from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim
from openubem.gpusim.weather import WeatherSeries

from tests.gpusim.test_us_fresh_air import T_COOL, _single, _weather

GAIN_W = 2000.0
HEATER = (
    "Schedule:Constant,Hot,,60;\n"
    "WaterHeater:Mixed,Tank,0.4,Hot,0,,Cycle,1000,,,,Electricity,1,,0,Electricity,0,0,,0,"
    "Zone,,Z1,,5,1,5,1;"
)


def _solve(adapted: str, weather: WeatherSeries, **kwargs):
    compiled = _compile_one_general_building(
        adapted, "box", [Path(".")], weather, compute_shading=False
    )
    batch = pack_compiled_general_buildings([compiled], np.zeros(1, dtype=np.int32))
    return batch, run_general_host(batch, [weather], max_workers=1, **kwargs)


def _kwh(hourly_j: np.ndarray) -> float:
    return float(np.sum(hourly_j)) / 3.6e6


def test_water_heater_tank_losses_heat_the_zone() -> None:
    weather = _weather(30.0, 0.004)
    plain, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary"))
    heated, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary") + HEATER)
    assert "OpenUBEM:ZoneSkinLoss" in heated

    base = _kwh(_solve(plain, weather)[1].hourly_cooling_j)
    with_tank = _kwh(_solve(heated, weather)[1].hourly_cooling_j)

    assert with_tank - base == pytest.approx(5.0 * (60.0 - T_COOL) * 8.76, rel=2.0e-3)


@pytest.mark.parametrize("fresh_air", [True, False])
def test_unitary_without_cooling_coil_floats(fresh_air: bool) -> None:
    oa = ("Flow/Person", "0.01", "0", "0") if fresh_air else ("Flow/Person", "0", "0", "0")
    text = _single(GAIN_W, "unitary", oa=oa)
    lines = text.splitlines()
    i = next(k for k, line in enumerate(lines) if line.startswith("HVACTemplate:System:Unitary,"))
    fields = lines[i].rstrip(";").split(",")
    fields[10] = "None"
    lines[i] = ",".join(fields) + ";"
    adapted, _ = adapt_us_idf_for_gpusim("\n".join(lines))
    assert "OpenUBEM:ZoneNoCooling" in adapted

    hot = _weather(30.0, 0.004)
    _, res = _solve(adapted, hot, record_zone_temp=True)
    assert _kwh(res.hourly_cooling_j) == 0.0
    if res.zone_coil_cooling_kwh is not None:
        assert float(res.zone_coil_cooling_kwh.sum()) == 0.0
    assert float(np.min(res.zone_mean_air_temp_c[0])) > T_COOL + 1.0

    cold = _weather(-20.0, 0.001)
    assert _kwh(_solve(adapted, cold)[1].hourly_heating_j) > 0.0


@pytest.mark.parametrize("run", [run_general_host, run_general_cuda])
def test_weather_with_other_steps_per_hour_is_rejected(run) -> None:
    weather = _weather(10.0, 0.004)
    adapted, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary"))
    batch, _ = _solve(adapted, weather)
    weather = dataclasses.replace(weather, steps_per_hour=4)

    with pytest.raises(ValueError, match="steps per hour"):
        run(batch, [weather])


def _window_box(solar_method: bool, shgc: float = 0.25) -> str:
    text = (
        "Version,23.1;\nTimestep,6;\nBuilding,Box,0,City,0.04,0.4,FullExterior,25,6;\n"
        "RunPeriod,Run,1,1,,12,31,,Sunday,No,No,No,Yes,Yes;\n"
        "GlobalGeometryRules,UpperLeftCorner,Counterclockwise,Relative;\n"
        "Material:NoMass,Panel,MediumRough,2.0,0.9,0.7,0.7;\nConstruction,Cons,Panel;\n"
        f"WindowMaterial:SimpleGlazingSystem,Glass,3.816,{shgc},0.6;\nConstruction,Win,Glass;\n"
        "Schedule:Constant,One,,1;\nZone,Z1,0,0,0,0,1,1,3,300,100;\n"
        "BuildingSurface:Detailed,W,Wall,Cons,Z1,,Outdoors,,SunExposed,WindExposed,autocalculate,4,"
        "0,0,3,0,0,0,10,0,0,10,0,3;\n"
        "FenestrationSurface:Detailed,G,Window,Win,W,,autocalculate,,1,4,"
        "2,0,2,2,0,1,8,0,1,8,0,2;\n"
        "ZoneInfiltration:DesignFlowRate,I,Z1,One,Flow/ExteriorWallArea,,,0.001,,1,0,0,0;\n"
    )
    return text + ("OpenUBEM:SolarMethod,EnergyPlus;\n" if solar_method else "")


def test_infiltration_per_wall_area_uses_the_gross_area() -> None:
    compiled = _compile_one_general_building(
        _window_box(False), "w", [Path(".")], _weather(10.0, 0.004), compute_shading=False
    )
    assert compiled["zones"][0]["vent_flow_hr"][0] == pytest.approx(0.001 * 30.0)


def test_glazing_curves_only_with_solar_method() -> None:
    weather = _weather(10.0, 0.004)
    batches = [
        pack_compiled_general_buildings(
            [_compile_one_general_building(_window_box(flag), "w", [Path(".")], weather, compute_shading=False)],
            np.zeros(1, dtype=np.int32),
        )
        for flag in (False, True)
    ]
    plain, marked = (b.surf_win_curve.reshape(-1, 12) for b in batches)
    window = int(np.argmax(batches[0].surf_scon > 0))
    np.testing.assert_allclose(plain[window, :6], [3.5621, -6.3941, 6.2454, -2.4134, 0, 0], rtol=1e-6)

    diff_t, diff_a, coefficients = energyplus_glazing(3.816, 0.25)
    np.testing.assert_allclose(marked[window], coefficients, rtol=1e-6)
    assert sum(coefficients[:6]) == pytest.approx(1.0, abs=0.01)
    t_norm = batches[1].surf_t_norm[window]
    assert batches[1].surf_tau_diff[window] == pytest.approx(diff_t * t_norm, rel=1e-6)
    with pytest.raises(ValueError, match="No EnergyPlus angular data"):
        energyplus_glazing(5.7, 0.6)
