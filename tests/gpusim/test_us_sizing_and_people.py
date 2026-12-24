from __future__ import annotations

import numpy as np
import pytest

from openubem.gpusim.general_model import _sizing_day_shift, sizing_batch
from openubem.gpusim.subset import parse_expidf
from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim

from tests.gpusim.test_us_fresh_air import _single, _weather
from tests.gpusim.test_us_room_load import GAIN_W, _solve

DOW = {"sunday": 0, "monday": 1}
PEOPLE = (
    "Schedule:Constant,Occ,,1;\nSchedule:Constant,Act,,120;\n"
    "People,P,Z1,Occ,People,10,,,0.3,autocalculate,Act;"
)


def _batch(extra: str):
    adapted, _ = adapt_us_idf_for_gpusim(_single(GAIN_W, "unitary") + extra)
    return _solve(adapted, _weather(30.0, 0.004))


@pytest.mark.parametrize(
    "period, shift",
    [
        ("SizingPeriod:WeatherFileDays,A,1,1,12,31,Monday;", 1),
        ("SizingPeriod:WeatherFileDays,A,1,1,12,31,Sunday;", 0),
        ("SizingPeriod:WeatherFileDays,A,7,1,7,31,Monday;", 0),
    ],
)
def test_sizing_shift_comes_from_the_whole_year_period(period: str, shift: int) -> None:
    assert _sizing_day_shift(parse_expidf(period), 0, DOW) == shift


def test_sizing_pass_takes_the_same_weekday_of_the_run_calendar() -> None:
    batch, _ = _batch("")
    batch.zone_heat_sp_hr[0] = np.repeat(np.arange(365, dtype=np.float32), 24)
    batch.zone_sizing_day_shift = np.ones(1, dtype=np.int32)

    days = sizing_batch(batch).zone_heat_sp_hr[0, ::24]

    np.testing.assert_array_equal(days[:364], np.arange(1, 365))
    assert days[364] == 358


def test_autocalculated_people_are_kept_for_the_kernel() -> None:
    plain, without = _batch("")
    batch, result = _batch(PEOPLE)

    assert plain.zone_people is None
    np.testing.assert_allclose(batch.zone_people[0, 100], [3.0, 7.0, 120.0], rtol=1.0e-6)
    np.testing.assert_array_equal(batch.zone_gain_conv_hr, plain.zone_gain_conv_hr)
    added = result.hourly_cooling_j.sum() - without.hourly_cooling_j.sum()
    assert 0.0 < added / 3600.0 / 8760.0 < 10 * 120.0
