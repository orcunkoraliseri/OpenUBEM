"""Offline tests for openubem.comfort (PMV/PPD, TM52, winter discomfort, VTT, SQL)."""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path

import numpy as np
import pytest
import torch
from eppy.modeleditor import IDDAlreadySetError
from geomeppy import IDF as GeomIDF

from openubem import config
from openubem.comfort import (
    VTT_SCREENING_DISCLAIMER,
    compute_corner_surface_state,
    compute_tm52_tmax,
    evaluate_building_comfort,
    evaluate_tm52,
    evaluate_winter_discomfort,
    fanger_pmv_ppd,
    vtt_grade,
    vtt_mould_index,
    vtt_mould_index_batch,
)
from openubem.idf.outputs import HYGROTHERMAL_OUTPUTS, write_outputs

try:
    GeomIDF.setiddname(str(config.ENERGYPLUS_IDD_PATH))
except IDDAlreadySetError:
    pass

_GOLDEN_R1_SQL = (
    Path(__file__).resolve().parent / "fixtures" / "golden_sql" / "r1_single_zone.sql"
)
_BLANK_IDF = (
    Path(__file__).resolve().parent.parent
    / "openubem"
    / "idf"
    / "templates"
    / "residential_base.idf"
)


def _create_synthetic_sql(
    db_path: Path,
    *,
    include_rh: bool = True,
    empty: bool = False,
) -> Path:
    """Create a minimal EnergyPlus-compatible SQLite file for comfort testing."""
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE Zones ("
        "ZoneIndex INTEGER, ZoneName TEXT, FloorArea REAL, Multiplier REAL)"
    )
    conn.execute(
        "CREATE TABLE Time ("
        "TimeIndex INTEGER, Month INTEGER, Day INTEGER, Hour INTEGER, "
        "WarmupFlag INTEGER)"
    )
    conn.execute(
        "CREATE TABLE ReportDataDictionary ("
        "ReportDataDictionaryIndex INTEGER, Name TEXT, KeyValue TEXT, "
        "ReportingFrequency TEXT, Units TEXT)"
    )
    conn.execute(
        "CREATE TABLE ReportData ("
        "ReportDataDictionaryIndex INTEGER, TimeIndex INTEGER, Value REAL)"
    )
    conn.execute("INSERT INTO Zones VALUES (1, 'ZONE_1', 100.0, 1.0)")
    if empty:
        conn.commit()
        conn.close()
        return db_path

    var_rows = [
        (1, "Zone Mean Air Temperature", "ZONE_1", "Hourly", "C"),
        (2, "Zone Operative Temperature", "ZONE_1", "Hourly", "C"),
        (3, "Zone People Occupant Count", "ZONE_1", "Hourly", ""),
        (4, "Site Outdoor Air Drybulb Temperature", "Environment", "Hourly", "C"),
    ]
    if include_rh:
        var_rows.append((5, "Zone Air Relative Humidity", "ZONE_1", "Hourly", "%"))
        var_rows.append(
            (6, "Surface Inside Face Temperature", "WALL_1", "Hourly", "C")
        )
    conn.executemany(
        "INSERT INTO ReportDataDictionary VALUES (?, ?, ?, ?, ?)", var_rows
    )

    time_rows = []
    data_rows = []
    t_idx = 1
    for month, days_n in [(1, 10), (7, 10)]:
        for day in range(1, days_n + 1):
            for hour in range(1, 25):
                time_rows.append((t_idx, month, day, hour, 0))
                is_occ = 9 <= hour <= 17
                t_out = 2.0 if month == 1 else 26.0
                t_air = 17.0 if (month == 1 and is_occ) else (
                    32.0 if (month == 7 and is_occ) else 20.0
                )
                t_op = t_air
                occ = 4.0 if is_occ else 0.0
                data_rows.extend([
                    (1, t_idx, t_air),
                    (2, t_idx, t_op),
                    (3, t_idx, occ),
                    (4, t_idx, t_out),
                ])
                if include_rh:
                    data_rows.append((5, t_idx, 88.0 if month == 1 else 55.0))
                    data_rows.append((6, t_idx, 12.0 if month == 1 else 25.0))
                t_idx += 1

    conn.executemany("INSERT INTO Time VALUES (?, ?, ?, ?, ?)", time_rows)
    conn.executemany("INSERT INTO ReportData VALUES (?, ?, ?)", data_rows)
    conn.commit()
    conn.close()
    return db_path


def test_fanger_pmv_ppd_iso7730_and_torch_parity() -> None:
    """Verify Fanger PMV/PPD physics and CPU NumPy vs PyTorch parity."""
    ta = np.array([22.0, 26.0, 16.0], dtype=np.float64)
    tr = np.array([22.0, 27.0, 15.5], dtype=np.float64)
    rh = np.array([50.0, 60.0, 70.0], dtype=np.float64)

    pmv_np, ppd_np = fanger_pmv_ppd(
        ta, tr, rh, met_w_m2=69.8, clo=0.5, vel_m_s=0.10, device="cpu"
    )
    assert -0.85 < pmv_np[0] < -0.75
    assert pmv_np[1] > 0.3
    assert pmv_np[2] < -1.5
    assert np.all((ppd_np >= 5.0) & (ppd_np <= 100.0))

    pmv_warm_clo, _ = fanger_pmv_ppd(
        22.0, 22.0, 50.0, met_w_m2=69.8, clo=1.0, vel_m_s=0.10, device="cpu"
    )
    assert abs(float(pmv_warm_clo)) < 0.15

    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        pmv_mps, ppd_mps = fanger_pmv_ppd(
            ta, tr, rh, met_w_m2=69.8, clo=0.5, vel_m_s=0.10, device="mps"
        )
        assert np.max(np.abs(pmv_np - pmv_mps)) < 1e-4
        assert np.max(np.abs(ppd_np - ppd_mps)) < 1e-2


def test_tm52_overheating_pass_and_fail() -> None:
    """Verify TM52 adaptive limit and pass/fail criteria logic."""
    n_days = 30
    months = np.repeat(7, n_days * 24)
    days = np.repeat(np.arange(1, n_days + 1), 24)
    hours = np.tile(np.arange(1, 25), n_days)
    t_out = np.full(n_days * 24, 20.0)
    occ = (hours >= 9) & (hours <= 17)

    tmax = compute_tm52_tmax(months, days, t_out, category=2)
    assert np.allclose(tmax, 0.33 * 20.0 + 21.8, atol=1e-6)

    cool_op = np.full_like(t_out, 24.0)
    res_pass = evaluate_tm52(cool_op, t_out, months, days, occ, category=2)
    assert res_pass["failed"] is False
    assert res_pass["criteria_failed"] == 0

    hot_op = np.where(occ, tmax + 5.0, 22.0)
    res_fail = evaluate_tm52(hot_op, t_out, months, days, occ, category=2)
    assert res_fail["criterion_1_fail"] is True
    assert res_fail["criterion_2_fail"] is True
    assert res_fail["criterion_3_fail"] is True
    assert res_fail["failed"] is True
    assert res_fail["tm52_deg_hrs"] > 0.0


def test_winter_discomfort_metrics() -> None:
    """Verify EN 16798-1 winter cold hours and degree-hour sums."""
    months = np.array([1, 1, 1, 7], dtype=np.int32)
    occ = np.array([True, True, False, True], dtype=bool)
    t_op = np.array([17.0, 18.5, 12.0, 15.0], dtype=np.float64)
    res = evaluate_winter_discomfort(t_op, occ, months=months)
    assert res["occupied_winter_hours"] == 2.0
    assert res["hours_below_cat3"] == 1.0
    assert res["hours_below_office_cat3"] == 2.0
    assert res["hours_below_cat2"] == 2.0
    assert math.isclose(res["cold_deg_hrs_cat3"], 1.0, rel_tol=1e-6)
    assert math.isclose(res["cold_deg_hrs_office"], 2.5, rel_tol=1e-6)


def test_vtt_mould_growth_decay_and_grades() -> None:
    """Verify VTT mould growth under damp cold conditions and dry decay."""
    n_h = 24 * 60
    t_cold_damp = np.full(n_h, 15.0)
    rh_damp = np.full(n_h, 96.0)
    m_warn = vtt_mould_index(t_cold_damp, rh_damp, sensitivity="sensitive")
    assert 1.0 <= m_warn < 2.0
    assert vtt_grade(m_warn) == "WARNING"

    m_fail = vtt_mould_index(
        np.full(24 * 180, 15.0), np.full(24 * 180, 96.0), sensitivity="sensitive"
    )
    assert m_fail >= 2.0
    assert vtt_grade(m_fail) == "FAIL"

    t_dry = np.full(n_h, 20.0)
    rh_dry = np.full(n_h, 50.0)
    m_low = vtt_mould_index(t_dry, rh_dry, sensitivity="medium_resistant")
    assert m_low == 0.0
    assert vtt_grade(m_low) == "PASS"

    t_2d = np.column_stack([t_cold_damp, t_dry])
    rh_2d = np.column_stack([rh_damp, rh_dry])
    batch = vtt_mould_index_batch(t_2d, rh_2d, sensitivity="sensitive", device="cpu")
    assert math.isclose(batch[0], m_warn, abs_tol=1e-3)
    assert batch[1] == 0.0

    t_c, rh_c = compute_corner_surface_state(
        t_air_c=np.full((4, 2), 20.0),
        rh_pct=np.full((4, 2), 55.0),
        t_surf_in_c=np.full((4, 2), 18.0),
        t_out_c=np.full(4, 2.0),
        has_ext_wall=np.array([True, False]),
    )
    assert np.all(t_c[:, 0] < t_c[:, 1])
    assert np.all(rh_c[:, 0] > rh_c[:, 1])


def test_sql_reader_golden_and_synthetic(tmp_path: Path) -> None:
    """Verify SQL comfort evaluation on golden SQL and synthetic RH SQL."""
    res_golden = evaluate_building_comfort(_GOLDEN_R1_SQL)
    assert res_golden["n_hours"] == 8760
    assert res_golden["rh_provenance"] == "rh_assumed_50pct"
    assert res_golden["vtt_provenance"] == "rh_absent"
    assert math.isnan(res_golden["vtt_mould_index_max"])
    assert res_golden["vtt_mould_grade"] == "UNAVAILABLE"
    assert res_golden["vtt_disclaimer"] == VTT_SCREENING_DISCLAIMER

    syn_sql = _create_synthetic_sql(tmp_path / "syn.sql", include_rh=True)
    res_syn = evaluate_building_comfort(syn_sql, sensitivity="sensitive")
    assert res_syn["rh_provenance"] == "observed_zone_rh"
    assert res_syn["vtt_provenance"] == "observed_surface_temp"
    assert res_syn["tm52_fail_area_pct"] == 100.0
    assert res_syn["winter_unmet_hrs_cat3_mean"] > 0.0
    assert np.isfinite(res_syn["vtt_mould_index_max"])

    empty_sql = _create_synthetic_sql(tmp_path / "empty.sql", empty=True)
    with pytest.raises(ValueError, match="No Hourly or Zone Timestep"):
        evaluate_building_comfort(empty_sql)


def test_outputs_include_hygrothermal_opt_in_parity() -> None:
    """Verify write_outputs default stays unchanged and opt-in emits RH/surface."""
    idf_default = GeomIDF(str(_BLANK_IDF))
    write_outputs(idf_default)
    vars_default = [o.Variable_Name for o in idf_default.idfobjects["OUTPUT:VARIABLE"]]

    idf_explicit_false = GeomIDF(str(_BLANK_IDF))
    write_outputs(idf_explicit_false, include_hygrothermal=False)
    vars_false = [
        o.Variable_Name for o in idf_explicit_false.idfobjects["OUTPUT:VARIABLE"]
    ]
    assert vars_default == vars_false

    idf_hygro = GeomIDF(str(_BLANK_IDF))
    write_outputs(idf_hygro, include_hygrothermal=True)
    vars_hygro = [o.Variable_Name for o in idf_hygro.idfobjects["OUTPUT:VARIABLE"]]
    for name, _ in HYGROTHERMAL_OUTPUTS:
        assert name not in vars_default
        assert name in vars_hygro
