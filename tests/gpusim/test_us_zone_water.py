"""Heat and moisture that ``WaterUse:Equipment`` gives to its zone, as EnergyPlus defines it."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from openubem.gpusim.general_model import sizing_batch
from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim

from tests.gpusim.test_us_fresh_air import T_COOL, _single, _weather
from tests.gpusim.test_us_room_load import GAIN_W, _kwh, _solve

PEAK_M3_S = 2.0e-4
FLOW_FRACTION = 0.5
SENSIBLE = 0.2
MASS_KG_S = PEAK_M3_S * FLOW_FRACTION * 1000.0


def _water(sensible: float, latent: float, target: float = 60.0, peak: float = PEAK_M3_S) -> str:
    return (
        f"Schedule:Constant,HotWater,,60;\nSchedule:Constant,Tap,,{target};\n"
        f"Schedule:Constant,Flow,,{FLOW_FRACTION};\n"
        f"Schedule:Constant,Sens,,{sensible};\nSchedule:Constant,Lat,,{latent};\n"
        f"WaterUse:Equipment,Use,DHW,{peak},Flow,Tap,,,Z1,Sens,Lat;\n"
        "WaterUse:Connections,Conn,,,,,HotWater,,None,Plant,,Use;"
    )


def _run(extra: str, outdoor_w: float = 0.004):
    adapted, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary") + extra)
    return _solve(adapted, _weather(30.0, outdoor_w))


@pytest.mark.parametrize("target", [60.0, 45.0, 80.0])
def test_zone_water_terms_follow_energyplus(target: float) -> None:
    batch, _ = _run(_water(SENSIBLE, 0.05, target))
    rate = SENSIBLE * MASS_KG_S * 4180.0

    np.testing.assert_allclose(
        batch.zone_water[0, 100],
        [rate * min(target, 60.0), rate, 0.05, 0.05 * MASS_KG_S],
        rtol=1.0e-6,
    )


def test_water_use_without_zone_fractions_gives_nothing() -> None:
    adapted, _ = adapt_us_idf_for_gpusim(
        _single(GAIN_W, "unitary") + "WaterUse:Equipment,Use,DHW,2e-4;"
    )

    assert "OpenUBEM:ZoneWaterUse" not in adapted


def test_sensible_gain_uses_the_zone_temperature() -> None:
    plain_batch, plain = _run("")
    _, heated = _run(_water(SENSIBLE, 0.0))

    assert plain_batch.zone_water is None
    expected = SENSIBLE * MASS_KG_S * 4180.0 * (60.0 - T_COOL) * 8.76
    added = _kwh(heated.hourly_cooling_j) - _kwh(plain.hourly_cooling_j)
    assert added == pytest.approx(expected, rel=5.0e-3)


def test_sizing_keeps_the_water_gain() -> None:
    batch, _ = _run(_water(SENSIBLE, 0.05))

    assert sizing_batch(batch).zone_water is batch.zone_water


def test_moisture_reaches_the_cooling_coil() -> None:
    _, dry = _run(_water(SENSIBLE, 0.0), 0.012)
    _, wet = _run(_water(SENSIBLE, 0.05), 0.012)

    added = _kwh(wet.hourly_coil_latent_j) - _kwh(dry.hourly_coil_latent_j)
    supplied = 0.05 * MASS_KG_S * 2.5e6 * 8760 / 1000.0
    print("latent", _kwh(dry.hourly_coil_latent_j), added, supplied)
    assert 0.0 < added <= supplied * 1.02
