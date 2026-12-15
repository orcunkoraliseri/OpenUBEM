"""Offline unit tests for clean-room occupancy, DL surrogate, and RLVR modules."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
import torch

from openubem.semantic.european_schedules import BASE_GAIN_W_M2, HOURS_PER_YEAR
from scripts.occupancy_ai import (
    diary_to_openubem_schedule as d2o,
    household_codecs as hc,
    privacy_audit as pa,
    rlvr_rewards as rr,
    surrogate_models as sm,
)


def test_codecs_roundtrip_all_five() -> None:
    """Verify exact round-trip encode/decode across all five household codecs."""
    for codec in hc.CODECS:
        if codec == "IndepMember-144":
            hh = hc.make_synthetic_household(k_members=1, day="Wkday", seed=5)
        elif codec == "SyncBlock-24-ATUS":
            hh = hc.make_synthetic_household(
                k_members=2, day="Sat", seed=9, include_copres=True
            )
        else:
            hh = hc.make_synthetic_household(k_members=2, day="Sun", seed=12)
        serialized = hc.encode(hh, codec)
        decoded = hc.decode(serialized, codec)
        assert hc.households_equal(hh, decoded, codec), codec


def test_codecs_batch_and_malformed_rejection() -> None:
    """Verify batch parsing parity and safe rejection of invalid completions."""
    hh = hc.make_synthetic_household(k_members=2, day="Wkday", seed=19)
    valid_comp = hc.completion_of(hh, "SyncBlock-24")
    bad_comp = "[B1 04:00-08:00] M1: SLP*10 | M2: SLP*24 <END_HH>"
    batch = hc.parse_completions_batch(
        [valid_comp, bad_comp, valid_comp, "garbage"],
        k_members=2,
        codec="SyncBlock-24",
    )
    assert [res.ok for res in batch] == [True, False, True, False]
    assert batch[0].valid_cells == 12
    assert batch[1].valid_cells == 1


def test_atus_copres_alignment_rejected() -> None:
    """Verify SyncBlock-24-ATUS rejects mismatched CO_P alignment."""
    hh = hc.make_synthetic_household(
        k_members=2, day="Wkday", seed=21, include_copres=True
    )
    hh["copres"] = np.full(hc.N_SLOTS, hc.C2I["WITH_R_AWAY"], dtype=np.int8)
    comp = hc.completion_of(hh, "SyncBlock-24-ATUS")
    res = hc.parse_completion(comp, 2, "SyncBlock-24-ATUS")
    assert not res.ok
    assert res.reason == "CO_P alignment"


def test_diary_to_openubem_rotation_and_conservation() -> None:
    """Verify +24 slot clock roll, setback logic, and gain conservation."""
    states = np.full((1, hc.N_SLOTS), hc.S2I["WORK_EDU"], dtype=np.int8)
    states[0, 0:6] = hc.SLP
    sched_sb = d2o.diary_to_8760(states, regime="setback18")
    sched_c20 = d2o.diary_to_8760(states, regime="const20")

    assert sched_sb["presence_24"].shape == (24,)
    assert sched_sb["presence"].shape == (HOURS_PER_YEAR,)
    assert sched_sb["presence_24"][4] == pytest.approx(1.0)
    assert sched_sb["presence_24"][0] == pytest.approx(0.0)
    assert sched_sb["setpoint_24"][4] == pytest.approx(d2o.SETBACK_OCC_C)
    assert sched_sb["setpoint_24"][0] == pytest.approx(d2o.SETBACK_EMPTY_C)
    assert np.all(sched_c20["setpoint_24"] == d2o.SETBACK_OCC_C)

    bundle = d2o.build_openubem_internal_gain_schedule(
        states, sensitivity_f=0.50, regime="setback18"
    )
    assert bundle["phi_int_w_m2"].shape == (HOURS_PER_YEAR,)
    assert bundle["mean_phi_int_w_m2"] == pytest.approx(
        BASE_GAIN_W_M2, rel=1e-8
    )


def test_export_openubem_schedule_bundle(tmp_path: Path) -> None:
    """Verify atomic CSV and SHA-256 manifest export into a temp folder."""
    hh = hc.make_synthetic_household(k_members=2, day="Wkday", seed=31)
    manifest = d2o.export_openubem_schedule_bundle(
        hh["states"],
        out_dir=tmp_path,
        household_id="hh_test",
        regime="setback18",
        sensitivity_f=0.30,
    )
    manifest_file = Path(manifest["manifest_path"])
    assert manifest_file.exists()
    loaded = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert loaded["provenance"] == "standard_default"
    assert loaded["source"] == "synthetic_diary"
    for info in loaded["files"].values():
        assert Path(info["path"]).exists()
        assert len(info["sha256"]) == 64


def test_surrogate_architectures_and_tcn_causality() -> None:
    """Verify surrogate output shapes, ensemble LCB, and TCN causality."""
    torch.manual_seed(0)
    x = torch.randn(2, sm.WINDOW_HOURS, 6)
    st = torch.randn(2, 4)

    models = [
        sm.build_surrogate_model("tcn", 6, 4, width=16, n_layers=4),
        sm.build_surrogate_model("resnet1d", 6, 4, width=16, n_layers=2),
        sm.build_surrogate_model("transformer", 6, 4, width=16, n_layers=2),
    ]
    ensemble = sm.SurrogateEnsemble(models)
    out = ensemble.predict_with_uncertainty(x, st, lambda_u=0.5)
    assert out["members"].shape == (2, 3, sm.OUTPUT_HOURS, sm.N_TARGETS)
    assert out["mean"].shape == (2, sm.OUTPUT_HOURS, sm.N_TARGETS)
    assert torch.all(out["std"] >= 0.0)
    assert torch.all(out["lcb"] <= out["mean"] + 1e-6)

    with pytest.raises(ValueError):
        sm.build_surrogate_model("unknown", 6, 4)

    tcn = models[0]
    tcn.eval()
    x_future_mod = x.clone()
    x_future_mod[:, 180:, :] += 10.0
    with torch.no_grad():
        y_a = tcn(x, st)[:, :12, :]
        y_b = tcn(x_future_mod, st)[:, :12, :]
    assert torch.allclose(y_a, y_b, atol=1e-6)


def test_rlvr_features_zcdp_gate_and_advantages() -> None:
    """Verify RLVR 4D features, zCDP math, OOD gate, PAR, and advantage floor."""
    rho = rr.rho_for_eps_delta(0.5, 1e-5)
    assert rr.eps_from_zcdp(rho, 1e-5) == pytest.approx(0.5, abs=1e-9)
    assert rr.gaussian_sigma_for_zcdp(rho, 1.0) > 0.0

    ref_states = [
        hc.make_synthetic_household(k_members=2, day="Wkday", seed=10 + i)[
            "states"
        ]
        for i in range(40)
    ]
    gate = rr.JointSupportGate.fit(ref_states, ["weekday"] * 40, knn_k=5)
    cell = rr.build_stratum_cell(ref_states)

    typical = hc.make_synthetic_household(k_members=2, day="Wkday", seed=99)[
        "states"
    ]
    ood = np.full((2, hc.N_SLOTS), hc.S2I["WORK_EDU"], dtype=np.int8)
    gate_res = gate.check([typical, ood], ["weekday", "weekday"])
    assert bool(gate_res["gate_pass"][0])
    assert bool(gate_res["boundary_hit"][1])

    r_par = rr.compute_r_phys(
        np.array([[10.0, 12.0], [100.0, 120.0]]),
        e_ref_m=50.0,
        sigma_e=5.0,
        lambda_u=0.5,
        tau=2.5,
    )
    assert np.all(np.abs(r_par) < 2.5)

    valid_list = [
        hc.make_synthetic_household(k_members=2, day="Wkday", seed=200 + i)[
            "states"
        ]
        for i in range(6)
    ]
    texts = [
        hc.completion_of({"K": 2, "states": s, "copres": None}, "SyncBlock-24")
        for s in valid_list + [ood]
    ] + ["INVALID_TEXT"]
    parsed = [hc.parse_completion(t, 2, "SyncBlock-24") for t in texts]
    assert rr.dense_format_score(texts[0], 2, parsed[0]) == pytest.approx(1.0)
    assert rr.dense_format_score(texts[-1], 2, parsed[-1]) < 0.5

    gp = np.array([True] * 6 + [False, False])
    rng = np.random.RandomState(7)
    adv = rr.compute_group_advantages(
        parsed,
        cell,
        rng,
        r_phys_raw=np.linspace(-1.0, 1.0, 8),
        gate_pass=gp,
        raw_texts=texts,
        k=2,
        tau_bound=2.5,
    )
    pass_min_beh = float(adv["A_beh"][:6].min())
    fail_max_beh = float(adv["A_beh"][6:].max())
    pass_min_phys = float(adv["A_phys"][:6].min())
    fail_max_phys = float(adv["A_phys"][6:].max())
    assert fail_max_beh < pass_min_beh
    assert fail_max_phys < pass_min_phys


def test_privacy_audit_metrics_and_toy_ngram() -> None:
    """Verify Clopper-Pearson, LiRA, copy counters, and ToyNGram audit."""
    assert pa.cp_upper_one_sided(3, 100, conf=0.95) == pytest.approx(
        pa.cp_upper_reference(3, 100, conf=0.95), abs=1e-9
    )
    tpr, k_hit, n_m = pa.tpr_at_fpr([5.0, 4.0, 0.1], [0.2, 0.3, 0.5, 0.6], 0.25)
    assert n_m == 3
    assert k_hit == 2
    assert tpr == pytest.approx(2.0 / 3.0)

    keep_m, keep_nm, n_drop = pa.drop_overlapping_prompts(
        ["p1", "p2", "p3"], ["p2", "p4"]
    )
    assert n_drop == 1
    assert keep_m.tolist() == [True, False, True]
    assert keep_nm.tolist() == [False, True]

    shadow_in = pa.shadow_membership(4, n_shadows=8, frac=0.5, first_seed=1)
    shadow_loss = np.where(shadow_in, 0.5, 2.0)
    target_loss = np.array([0.4, 2.1, 0.3, 2.2])
    lira = pa.lira_offline_scores(target_loss, shadow_loss, shadow_in)
    assert lira[0] > lira[1]
    assert lira[2] > lira[3]

    rng = np.random.RandomState(42)
    members = rng.randint(0, 8, size=(24, 36))
    nonmembers = rng.randint(0, 8, size=(24, 36))
    ref_corpus = rng.randint(0, 8, size=(96, 36))
    ft = pa.ToyNGram(order=4, alpha=0.005, v_size=8).fit(members)
    ref = pa.ToyNGram(order=4, alpha=1.0, v_size=8).fit(ref_corpus)
    m_sc = pa.lora_leak_score(
        [ft.token_logp(s) for s in members],
        [ref.token_logp(s) for s in members],
    )
    nm_sc = pa.lora_leak_score(
        [ft.token_logp(s) for s in nonmembers],
        [ref.token_logp(s) for s in nonmembers],
    )
    assert pa.roc_auc(m_sc, nm_sc) > 0.90

    excess, f_syn, f_test = pa.copy_excess(
        [members[0].reshape(1, -1), nonmembers[0].reshape(1, -1)],
        [m.reshape(1, -1) for m in members],
        [nm.reshape(1, -1) for nm in nonmembers],
    )
    assert f_syn == pytest.approx(0.5)
    assert f_test == pytest.approx(0.0)
    assert excess == pytest.approx(0.5)
    assert (
        pa.near_copy_count(
            [members[0].reshape(1, -1)],
            ["s0"],
            [members[0].reshape(1, -1)],
            ["s0"],
            thr=0.85,
        )
        == 1
    )


def test_atus_partner_masking_and_k_validation() -> None:
    """Verify ATUS decode masks partner row as -1 and rejects k_members != 2."""
    hh = hc.make_synthetic_household(
        k_members=2, day="Wkday", seed=17, include_copres=True
    )
    serialized = hc.encode(hh, "SyncBlock-24-ATUS")
    decoded = hc.decode(serialized, "SyncBlock-24-ATUS")
    assert np.array_equal(decoded["states"][0], hh["states"][0])
    assert np.all(decoded["states"][1] == -1)
    assert np.array_equal(decoded["copres"], hh["copres"])

    comp = hc.completion_of(hh, "SyncBlock-24-ATUS")
    bad_k = hc.parse_completion(comp, 3, "SyncBlock-24-ATUS")
    assert not bad_k.ok
    assert bad_k.reason == "ATUS requires k_members=2"


def test_occ_backend_fails_closed_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify explicit rust/shadow OCC_BACKEND raises when occ_rs is absent."""
    for mod in (hc, rr, pa):
        monkeypatch.setattr(mod, "_OCC_RS", None)
        monkeypatch.setenv("OCC_BACKEND", "auto")
        assert mod._occ_backend() == "python"
        for mode in ("rust", "shadow"):
            monkeypatch.setenv("OCC_BACKEND", mode)
            with pytest.raises(RuntimeError, match="occ_rs"):
                mod._occ_backend()


def test_diary_rejects_invalid_state_indices() -> None:
    """Verify diary_to_8760 rejects negative (-1) or out-of-range states."""
    bad_neg = np.full((2, hc.N_SLOTS), -1, dtype=np.int8)
    with pytest.raises(ValueError, match="State indices"):
        d2o.diary_to_8760(bad_neg)

    bad_hi = np.full((1, hc.N_SLOTS), 8, dtype=np.int8)
    with pytest.raises(ValueError, match="State indices"):
        d2o.diary_to_8760(bad_hi)


def test_surrogate_seq_len_guards_and_eval_restore() -> None:
    """Verify surrogate sequence-length guards and training-mode restore."""
    tcn = sm.build_surrogate_model("tcn", 6, 4, width=16, n_layers=2)
    resnet = sm.build_surrogate_model("resnet1d", 6, 4, width=16, n_layers=2)
    trf = sm.build_surrogate_model("transformer", 6, 4, width=16, n_layers=2)
    st = torch.randn(2, 4)

    for model in (tcn, resnet, trf):
        with pytest.raises(ValueError):
            model(torch.randn(2, 12, 6), st)
    with pytest.raises(ValueError):
        trf(torch.randn(2, sm.WINDOW_HOURS + 1, 6), st)

    tcn.train()
    trf.eval()
    ensemble = sm.SurrogateEnsemble([tcn, trf])
    ensemble.predict_with_uncertainty(torch.randn(2, 48, 6), st)
    assert tcn.training is True
    assert trf.training is False


def test_rlvr_s_q_atus_r_valid_zcdp_and_loo_optimality() -> None:
    """Verify s_q_atus, r_valid_vec, zCDP/input guards, and LOO advantage ranking."""
    cop = np.full((2, hc.N_SLOTS), hc.C2I["WITH_R_HOME"], dtype=np.int8)
    cop[1, :12] = hc.C2I["SEPARATE_WAKING"]
    sq_a = rr.s_q_atus(cop)
    assert sq_a.shape == (2, 2)
    assert sq_a[0, 0] == pytest.approx(24.0)
    assert sq_a[1, 1] == pytest.approx(2.0)

    rv = rr.r_valid_vec([True, False], [12, 6], [12, 12])
    assert rv[0] == pytest.approx(1.0)
    assert 0.0 < rv[1] < 0.2

    for bad_rho in (0.0, -0.5, float("nan")):
        with pytest.raises(ValueError):
            rr.gaussian_sigma_for_zcdp(bad_rho, 1.0)
    with pytest.raises(ValueError):
        rr.gaussian_sigma_for_zcdp(0.5, -1.0)
    for bad_delta in (0.0, 1.0, -0.1):
        with pytest.raises(ValueError):
            rr.eps_from_zcdp(0.5, bad_delta)
        with pytest.raises(ValueError):
            rr.rho_for_eps_delta(0.5, bad_delta)
    with pytest.raises(ValueError):
        rr.rho_for_eps_delta(-0.1, 1e-5)

    ref_states = [
        hc.make_synthetic_household(k_members=2, day="Wkday", seed=300 + i)[
            "states"
        ]
        for i in range(16)
    ]
    cell = rr.build_stratum_cell(ref_states)
    with pytest.raises(ValueError):
        rr.r_energy_vec(np.stack(ref_states[:2]), cell, np.random.RandomState(1), 0)
    with pytest.raises(ValueError):
        rr.r_linear_mmd_vec(np.full((2, 2, hc.N_SLOTS), -1, dtype=np.int8), cell)

    rng = np.random.RandomState(11)
    good = [ref_states[i] for i in range(4)]
    ood = [np.full((2, hc.N_SLOTS), hc.S2I["WORK_EDU"], dtype=np.int8)] * 4
    comb = np.stack(good + ood)
    beh = rr.r_energy_vec(comb, cell, rng) + 2.0 * rr.r_linear_mmd_vec(comb, cell)
    adv_beh = beh - beh.mean()
    assert float(adv_beh[:4].mean()) > float(adv_beh[4:].mean())

    parsed_small = [
        hc.ParseResult(ok=True, valid_cells=12, total_cells=12, states=s)
        for s in good[:2]
    ]
    with pytest.raises(ValueError, match="raw_texts"):
        rr.compute_group_advantages(
            parsed_small, cell, rng, np.zeros(2), raw_texts=["only_one"]
        )
    adv_small = rr.compute_group_advantages(
        parsed_small, cell, rng, np.array([1.0, -1.0])
    )
    assert np.allclose(adv_small["A_beh"], 0.0)
    assert np.allclose(adv_small["A_phys"], 0.0)


def test_joint_support_gate_edge_cases_and_n_trans() -> None:
    """Verify single-sample error, exact K strata, and n_trans gate contract."""
    one = [hc.make_synthetic_household(k_members=2, day="Wkday", seed=1)["states"]]
    with pytest.raises(ValueError, match="at least 2"):
        rr.JointSupportGate.fit(one, ["weekday"])

    ref_states = [
        hc.make_synthetic_household(k_members=2, day="Wkday", seed=50 + i)[
            "states"
        ]
        for i in range(12)
    ]
    gate = rr.JointSupportGate.fit(ref_states, ["weekday"] * 12, knn_k=3)

    unseen_k = hc.make_synthetic_household(k_members=6, day="Wkday", seed=9)["states"]
    res_unseen = gate.check([unseen_k, ref_states[0]], ["weekday", "weekend"])
    assert not bool(res_unseen["gate_pass"][0])
    assert not bool(res_unseen["gate_pass"][1])

    high_nt = ref_states[0].copy()
    high_nt[:, 0:48:2] = hc.S2I["ACT_PC"]
    high_nt[:, 1:48:2] = hc.S2I["DOM"]
    res_diag = gate.check([high_nt], ["weekday"], enforce_n_trans=False)
    assert not bool(res_diag["n_trans_pass"][0])
    res_strict = gate.check([high_nt], ["weekday"], enforce_n_trans=True)
    assert not bool(res_strict["gate_pass"][0])


def test_privacy_diba_and_edge_validation() -> None:
    """Verify diba_features, adaptive diba_auc, and privacy validation guards."""
    feat_m = pa.diba_features(
        [1.0, 0.8],
        [0.1, 0.2],
        [np.array([-0.2, -0.3]), np.array([-0.1, -0.2])],
        [np.array([-1.2, -1.3]), np.array([-1.0, -1.1])],
        ["alpha beta", "gamma delta"],
    )
    assert feat_m.shape == (5,)
    assert np.all(np.isfinite(feat_m))

    rng = np.random.RandomState(5)
    x_small = np.vstack(
        [rng.normal(2.0, 0.2, (4, 5)), rng.normal(-2.0, 0.2, (4, 5))]
    )
    y_small = np.array([1, 1, 1, 1, 0, 0, 0, 0])
    mean_small, _ = pa.diba_auc(x_small, y_small, seeds=(11, 12))
    assert 0.5 <= mean_small <= 1.0

    x_med = np.vstack(
        [rng.normal(1.5, 0.3, (12, 5)), rng.normal(-1.5, 0.3, (12, 5))]
    )
    y_med = np.array([1] * 12 + [0] * 12)
    mean_med, aucs_med = pa.diba_auc(x_med, y_med, seeds=(21, 22))
    assert len(aucs_med) == 2
    assert mean_med > 0.8

    with pytest.raises(ValueError, match="at least 4"):
        pa.diba_auc(x_small[:6], y_small[1:7])

    assert pa.cp_upper_one_sided(0, 0) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        pa.cp_upper_one_sided(-1, 10)
    with pytest.raises(ValueError):
        pa.cp_upper_one_sided(1, 10, conf=1.5)

    tpr_tie, k_tie, _ = pa.tpr_at_fpr([0.5, 0.9], [0.1, 0.5], fpr=0.0)
    assert k_tie == 1
    assert tpr_tie == pytest.approx(0.5)
    for bad_args in (([], [0.1], 0.5), ([0.1], [], 0.5), ([0.1], [0.2], 1.5)):
        with pytest.raises(ValueError):
            pa.tpr_at_fpr(*bad_args)

    with pytest.raises(ValueError):
        pa.lora_leak_score([np.array([0.0])], [])
    with pytest.raises(ValueError):
        pa.near_copy_count([], ["s0"], [], [])
    ngram = pa.ToyNGram(order=2, alpha=0.1, v_size=4)
    with pytest.raises(ValueError):
        ngram.fit([[-1, 0, 1]])
    with pytest.raises(ValueError):
        ngram.token_logp([0, 4])


def test_demo_clis_clean_stdout_and_stderr() -> None:
    """Verify all 5 --demo CLIs exit cleanly with empty stderr."""
    repo_root = Path(__file__).resolve().parents[1]
    scripts = [
        "household_codecs.py",
        "diary_to_openubem_schedule.py",
        "surrogate_models.py",
        "rlvr_rewards.py",
        "privacy_audit.py",
    ]
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for name in scripts:
        script_path = repo_root / "scripts" / "occupancy_ai" / name
        proc = subprocess.run(
            [sys.executable, str(script_path), "--demo"],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert proc.returncode == 0, f"{name} failed: {proc.stderr}"
        assert "[OK]" in proc.stdout, f"{name} missing [OK]: {proc.stdout}"
        assert proc.stderr.strip() == "", f"{name} emitted stderr: {proc.stderr}"
