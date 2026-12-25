import io
import json
import lzma
import pathlib

import numpy as np
import pytest

from openubem.gpusim import us_systems as U

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
PASS_PCT = 0.02
PASS_EUI = 0.3
PASS_R = 0.99


def _load_fixtures():
    meta = json.loads((FIXTURES / "us_systems_cases.json").read_text())
    raw = lzma.decompress((FIXTURES / "us_systems_cases.npz.xz").read_bytes())
    npz = np.load(io.BytesIO(raw))
    data = {}
    for stem, m in meta.items():
        si = np.asarray(m["scales_in"], dtype=np.float64)[:, None]
        sr = np.asarray(m["scales_ref"], dtype=np.float64)[:, None]
        inp = np.cumsum(npz[f"{stem}_in"].astype(np.int64), axis=1) / si
        ref = np.cumsum(npz[f"{stem}_ref"].astype(np.int64), axis=1) / sr
        data[stem] = (inp, ref)
    return meta, data


def _metrics(ref_step, mod_step, sph, area):
    rh = ref_step.reshape(8760, sph).mean(axis=1)
    mh = mod_step.reshape(8760, sph).mean(axis=1)
    ep_kwh = float(rh.sum()) / 1000.0
    mod_kwh = float(mh.sum()) / 1000.0
    rel = abs(mod_kwh / ep_kwh - 1.0) if ep_kwh > 0.0 else 0.0
    eui_diff = abs(mod_kwh - ep_kwh) / area
    cor = (
        float(np.corrcoef(rh, mh)[0, 1])
        if rh.std() > 0.0 and mh.std() > 0.0
        else 1.0
    )
    return ep_kwh, mod_kwh, rel, eui_diff, cor


@pytest.fixture(scope="module")
def loaded():
    return _load_fixtures()


def test_fixtures_under_one_mb():
    total = sum(p.stat().st_size for p in FIXTURES.glob("us_systems_cases.*"))
    assert total < 1_000_000


def test_sizing_within_one_percent(loaded):
    meta, _ = loaded
    for stem, m in meta.items():
        spec = U.parse_system(m["system"])
        sized = U.size(spec, m["design"], m["elevation"])
        for key, ep_val in m["sizes"].items():
            assert abs(sized[key] / ep_val - 1.0) < 0.01, f"{stem} {key}: {sized[key]} vs {ep_val}"
        design_no_cflow = dict(m["design"])
        design_no_cflow.pop("cool_flow", None)
        sized_avg = U.size(spec, design_no_cflow, m["elevation"])
        assert abs(sized_avg["flow"] / m["sizes"]["flow"] - 1.0) < 0.01, stem


def test_end_uses_and_correlation(loaded):
    meta, data = loaded
    strict_unitary = ("way_472961253", "way_1004598203", "way_427942809")
    for stem, m in meta.items():
        spec = U.parse_system(m["system"])
        sized = U.size(spec, m["design"], m["elevation"])
        inp, ref = data[stem]
        res = U.simulate(sized, *inp)
        sph = m["sph"]
        area = m["area"]
        series = {
            "fan": (ref[0], np.asarray(res["fan"])),
            "cool": (ref[1], np.asarray(res["cooling"])),
            "heat_elec": (ref[2], np.asarray(res["heating_elec"]) + np.asarray(res["defrost"])),
            "gas": (ref[3], np.asarray(res["gas"])),
            "defrost": (ref[4], np.asarray(res["defrost"])),
        }
        for name, (a, b) in series.items():
            ep_kwh, mod_kwh, rel, eui_diff, cor = _metrics(a, b, sph, area)
            if ep_kwh == 0.0 and mod_kwh == 0.0:
                continue
            if stem in strict_unitary:
                assert rel <= PASS_PCT or eui_diff <= PASS_EUI, (stem, name, rel, eui_diff)
                assert cor > PASS_R, (stem, name, cor)
            elif name in ("cool", "defrost"):
                assert rel <= PASS_PCT or eui_diff <= PASS_EUI, (stem, name, rel, eui_diff)
                assert cor > PASS_R, (stem, name, cor)
            elif stem == "way_1014146331" and name == "gas":
                assert rel <= PASS_PCT, (stem, name, rel)
                assert cor > PASS_R, (stem, name, cor)
            elif stem == "way_1014146331" and name == "fan":
                assert rel <= PASS_PCT, (stem, name, rel)
                assert cor > 0.97, (stem, name, cor)
            elif name == "fan":
                assert rel <= 0.035, (stem, name, rel)
                assert cor > 0.97, (stem, name, cor)
            elif name == "heat_elec":
                assert rel <= 0.03 or eui_diff <= PASS_EUI, (stem, name, rel, eui_diff)
                assert cor > PASS_R, (stem, name, cor)
            elif name == "gas":
                assert eui_diff <= 1.1, (stem, name, ep_kwh, mod_kwh, eui_diff)


def test_none_cooling_coil_and_parser_guards(loaded):
    meta, _ = loaded
    wh = meta["way_472961253"]
    spec = U.parse_system(wh["system"])
    assert not spec["cooling"]
    assert not spec["economizer"]
    sized = U.size(spec, wh["design"], wh["elevation"])
    assert sized["cool_cap"] == 0.0
    row, _ = U.run_step(sized, 28.0, 0.01, 5000.0, 0.0, 35.0, 0.01, 101325.0, 0.0)
    assert row[0] == 0.0 and row[1] == 0.0 and row[5] == 0.0
    bad_hp = list(meta["way_1005410330"]["system"])
    bad_hp[26] = "Resistive"
    with pytest.raises(ValueError):
        U.parse_system(bad_hp)
    bad_u = list(meta["way_1004598203"]["system"])
    bad_u[16] = "Electric"
    with pytest.raises(ValueError):
        U.parse_system(bad_u)


def test_heat_pump_cutoff_and_defrost_equations(loaded):
    meta, _ = loaded
    m = meta["way_1005410330"]
    spec = U.parse_system(m["system"])
    sized = U.size(spec, m["design"], m["elevation"])
    row_cut, _ = U.run_step(sized, 21.0, 0.005, 0.0, 8000.0, -8.0, 0.001, 97390.0, 0.0)
    assert row_cut[2] == 0.0 and row_cut[3] == 0.0 and row_cut[8] == 1.0 and row_cut[4] > 0.0
    p = 97390.0
    t_out = 0.0
    w_out = 0.0035
    cap, pwr, pow_mult, q_def, defr = U.heating_coil(
        sized["heat_cap"], sized["flow"], sized["heat_cop"], sized["defrost_fraction"],
        20.0, 0.004, sized["mass"], t_out, w_out, p
    )
    assert defr
    dw = max(1.0e-6, w_out - U.wsat(0.82 * t_out - 8.589, p))
    assert abs(pow_mult - U.clip(0.90 - 36.45 * dw, 0.0, 1.0)) < 1.0e-12
    expected_qdef = 0.01 * sized["defrost_fraction"] * (7.222 - t_out) * (sized["heat_cap"] / 1.01667)
    assert abs(q_def - expected_qdef) < 1.0e-9
    row_d, _ = U.run_step(sized, 21.0, 0.004, 0.0, 10000.0, t_out, w_out, p, 0.0)
    expected_def = (sized["heat_cap"] / 1.01667) * sized["defrost_fraction"] * row_d[8]
    assert abs(row_d[3] - expected_def) < 1.0e-6
    assert row_d[2] > 0.0 and cap > 0.0 and pwr > 0.0
