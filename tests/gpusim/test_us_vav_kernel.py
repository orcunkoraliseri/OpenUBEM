import ctypes
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from openubem.gpusim import general_model as G
from openubem.gpusim import us_vav as V
from openubem.gpusim.us_adapter import adapt_us_idf_for_gpusim

KERNEL = Path(G.__file__).parent / "backends" / "kernel"
META = json.loads((Path(__file__).parent / "fixtures" / "us_vav_meta.json").read_text())
STEMS = ("way_382991738", "relation_5682350", "relation_5682408")
PB = 99000.0
REL_TOL = 2.0e-3

_WRAPPER = r"""
#include <math.h>
#define GPUSIM_FN static inline
#define GPUSIM_GLOBAL
#define GPUSIM_GLOBAL_CONST const
#define GPUSIM_FMAX(a, b) ((a) > (b) ? (a) : (b))
#define GPUSIM_FMIN(a, b) ((a) < (b) ? (a) : (b))
#define GPUSIM_FABS(a) fabsf(a)
#include "us_single_zone.h"
#include "us_vav.h"

extern "C" void system_step(const float *p, const float *x, float *out) {
    UsVavOut o;
    us_vav_system_step(p, x[0], x[1], x[2], x[3], x[4], x[5], 0.0f, x[6], x[7], x[8], x[9], x[10], x[11], &o);
    const float v[12] = {o.t_sup, o.w_sup, o.t_cond, o.fan_w, o.cool_w, o.heat_elec_w, o.gas_w,
                         o.pump_w, o.tower_w, o.coil_heat_w, o.coil_cool_w, o.coil_lat_w};
    for (int i = 0; i < 12; ++i) out[i] = v[i];
}

extern "C" void econ_mix(const float *p, const float *x, float *out) {
    us_vav_econ_mix(x[0], x[1], x[2], x[3], x[4], x[5], p[0] > 0.5f, out, out + 1);
}

extern "C" void zone_step(const float *s, const float *x, float *out) {
    us_vav_zone_step(s, x[0], x[1], x[2], x[3], x[4], x[5], x[6], 1, out, out + 1, out + 2, out + 3);
}
"""


@pytest.fixture(scope="module")
def kernel(tmp_path_factory):
    compiler = shutil.which("clang++") or shutil.which("g++")
    if compiler is None:
        pytest.skip("no C++ compiler")
    tmp = tmp_path_factory.mktemp("us_vav")
    (tmp / "w.cpp").write_text(_WRAPPER)
    lib = tmp / "libusvav.so"
    subprocess.run(
        [compiler, "-O2", "-std=c++17", "-shared", "-fPIC", f"-I{KERNEL}", "-o", str(lib), str(tmp / "w.cpp")],
        check=True,
    )
    return ctypes.CDLL(str(lib))


def _call(fn, params, inputs, n_out):
    p = np.asarray(params, dtype=np.float32)
    x = np.asarray(inputs, dtype=np.float32)
    out = np.zeros(n_out, dtype=np.float32)
    fn(p.ctypes.data_as(ctypes.c_void_p), x.ctypes.data_as(ctypes.c_void_p), out.ctypes.data_as(ctypes.c_void_p))
    return out.astype(np.float64)


def _sized(stem):
    spec = V.parse_vav_system(META[stem]["idf_min"])
    n = len(spec.zones)
    cool = [[4000.0 + 200.0 * i, 23.9, 0.0085, 32.0, 0.0110] for i in range(n)]
    heat = [[3000.0 + 100.0 * i, 20.0, 0.0030, -5.0, 0.0020] for i in range(n)]
    return spec, V.size_from_zone_peaks(spec, cool, heat, [0.03] * n, PB)


def _python_system(spec, sizes, m_sys, t_ret, w_ret, t_set, m_oa_des, rh_hw, t_oa, w_oa, wb, t_cond_prev):
    rho = V.psy_rho_air_fn_pb_tdb_w(PB, 20.0, 0.0)
    m_max = sum(sizes.zone_max_flow_m3_s) * rho
    t_cc_sp = t_set - V.vav_fan_temp_rise_c(m_sys, m_max, w_ret, PB, spec.fan)
    _, _, t_mix, w_mix = V.outdoor_air_and_mixed_air_step(
        m_sys, m_max, m_oa_des, t_ret, w_ret, t_oa, w_oa, t_cc_sp,
        spec.oa_control_type.upper() == "PROPORTIONALMINIMUM",
        spec.economizer_type.upper() == "DIFFERENTIALDRYBULB",
    )
    elec = chiller_w = tower_w = chw_w = cnd_w = 0.0
    t_cond = t_cond_prev
    if spec.dx_coil is not None:
        t_cc, w_cc, q_tot, q_sens, elec, _ = V.dx_two_speed_coil_step(
            m_sys, t_mix, w_mix, t_oa, t_cc_sp, PB, spec.dx_coil, sizes
        )
    else:
        t_cc, w_cc, q_tot, q_sens = V.chw_cooling_coil_step(
            m_sys, t_mix, w_mix, t_cc_sp, spec.chiller.chw_exit_temp_c,
            sizes.chw_coil_cap_w, sizes.chw_ua_w_k, sizes.chw_ma_des_kg_s, PB,
        )
        on = q_tot > 1.0
        _, chw_w, chw_heat = V.pump_constant_speed_step(
            on, sizes.chw_flow_m3_s, sizes.chw_pump_power_w, spec.chiller.chw_pump_motor_eff
        )
        _, cnd_w, _ = V.pump_constant_speed_step(
            on, sizes.cond_flow_m3_s, sizes.cond_pump_power_w, spec.chiller.cond_pump_motor_eff
        )
        _, chiller_w, q_cond, _ = V.chiller_eir_step(
            q_tot + chw_heat if on else 0.0, spec.chiller.chw_exit_temp_c,
            t_cond_prev if on else spec.chiller.cond_exit_temp_c, spec.chiller, sizes.chiller_cap_w,
        )
        t_cond, tower_w = V.cooling_tower_two_speed_step(
            q_cond, sizes.cond_flow_m3_s * V.TOWER_RHO_STD, spec.chiller.cond_exit_temp_c,
            t_oa, wb, PB, sizes,
        )
    t_hc, q_hc = V.central_heating_coil_step(
        m_sys, t_cc, w_cc, spec.central_heat_setpoint_c, sizes.central_heat_cap_w
    )
    fan_w, _, t_sup = V.vav_fan_step(m_sys, m_max, t_hc, w_cc, PB, spec.fan)
    hw_load = rh_hw
    heat_elec = 0.0
    if spec.system_type == "PackagedVAV" and spec.central_heating_type.upper() != "HOTWATER":
        heat_elec += q_hc
    else:
        hw_load += q_hc
    gas = hw_w = 0.0
    if spec.boiler is not None:
        _, hw_w, hw_heat = V.pump_constant_speed_step(
            hw_load > 1.0, sizes.hw_flow_m3_s, sizes.hw_pump_power_w, spec.boiler.pump_motor_eff
        )
        _, gas, _, _ = V.boiler_step(
            max(0.0, hw_load - hw_heat), spec.boiler, sizes.boiler_cap_w,
            sizes.hw_flow_m3_s, spec.boiler.loop_exit_temp_c,
        )
    return [
        t_sup, w_cc, t_cond, fan_w, chiller_w if spec.chiller else elec, heat_elec, gas,
        chw_w + cnd_w + hw_w, tower_w, q_hc, q_tot, max(q_tot - q_sens, 0.0),
    ], m_max


@pytest.mark.parametrize("stem", STEMS)
def test_system_step_matches_python_scalar_functions(kernel, stem):
    spec, sizes = _sized(stem)
    params = V.vav_params(spec, sizes)
    rho = V.psy_rho_air_fn_pb_tdb_w(PB, 20.0, 0.0)
    m_max = sum(sizes.zone_max_flow_m3_s) * rho
    rng = np.random.default_rng(26)
    got, want = [], []
    for _ in range(300):
        m_sys = float(rng.uniform(0.3, 1.0)) * m_max
        t_oa = float(rng.uniform(-10.0, 36.0))
        wb = t_oa - float(rng.uniform(0.5, 6.0))
        x = [
            m_sys, float(rng.uniform(20.0, 26.0)), float(rng.uniform(0.004, 0.011)),
            float(rng.uniform(12.8, 18.0)), 0.15 * m_max, float(rng.uniform(0.0, 20000.0)),
            t_oa, V.psy_w_fn_tdb_twb_pb(t_oa, wb, PB), wb, float(rng.uniform(22.0, 30.0)),
        ]
        ref, _ = _python_system(spec, sizes, *x)
        inputs = [x[0], m_max, x[1], x[2], x[3], x[4], x[5], x[6], x[7], x[8], PB, x[9]]
        got.append(_call(kernel.system_step, params, inputs, 12))
        want.append(ref)
    got, want = np.asarray(got), np.asarray(want)
    np.testing.assert_allclose(got[:, 0], want[:, 0], atol=0.05)
    for k in range(3, 12):
        total = np.abs(want[:, k]).sum()
        assert np.abs(got[:, k] - want[:, k]).sum() <= REL_TOL * total + 1.0e-6, k


def test_zone_step_matches_python_terminal(kernel):
    rng = np.random.default_rng(7)
    rho = V.psy_rho_air_fn_pb_tdb_w(PB, 20.0, 0.0)
    for i in range(400):
        reverse = i % 2
        header = np.zeros(32, dtype=np.float32)
        header[2], header[3], header[5], header[6], header[8] = 0.4, 0.3, 50.0, -1.0, reverse
        t_sup, w_sup = float(rng.uniform(12.8, 18.0)), float(rng.uniform(0.005, 0.009))
        coeff, rhs = float(rng.uniform(100.0, 600.0)), None
        rhs = coeff * float(rng.uniform(12.0, 32.0))
        heat_sp, cool_sp = 21.0, 24.0
        zt, m, q_rh, q_c = _call(
            kernel.zone_step, header, [t_sup, w_sup, rho, coeff, rhs, heat_sp, cool_sp], 4
        )
        q_h = coeff * heat_sp - rhs
        q_cool = min(coeff * cool_sp - rhs, 0.0)
        m_max = 0.4 * rho
        m_ref, _, q_ref = V.zone_air_flow_step(
            q_cool, max(q_h, 0.0), cool_sp if q_cool < 0.0 else heat_sp, t_sup, w_sup, m_max, 0.3 * m_max,
            reverse_t_max_c=50.0 if reverse and q_h > 0.0 else None,
        )
        if q_h > 0.0:
            cp = V.psy_cp_air_fn_w(w_sup)
            q_ref = max(q_h - m_ref * cp * (t_sup - heat_sp), 0.0)
            q_ref = min(q_ref, max(0.0, m_ref * cp * (50.0 - t_sup)))
        else:
            q_ref = 0.0
        assert m == pytest.approx(m_ref, rel=1.0e-4)
        assert q_rh == pytest.approx(q_ref, rel=1.0e-3, abs=0.5)
        cp = V.psy_cp_air_fn_w(w_sup)
        assert zt == pytest.approx((rhs + m * cp * t_sup + q_rh) / (coeff + m * cp), abs=1.0e-3)
        assert q_c == pytest.approx(q_cool, abs=0.5)


def test_sizing_uses_zone_peak_states():
    spec, sizes = _sized("relation_5682408")
    assert sizes.sys_max_flow_m3_s == pytest.approx(sum(sizes.zone_max_flow_m3_s))
    assert sizes.chiller_cap_w > 0.0 and sizes.boiler_cap_w > 0.0 and sizes.tower_high_ua_w_k > 0.0


_VAV_IDF = """
Zone,Z1,0,0,0,0,1,1,3,300,100;
HVACTemplate:Thermostat,T,H,,C;
HVACTemplate:Zone:VAV,Z1,SYS,T,autosize,,,Constant,0.3,,,Flow/Person,0.0094,0,0,Electric,,Reverse;
HVACTemplate:System:PackagedVAV,SYS,,autosize,autosize,DrawThrough,0.7,1000,0.9,1,TwoSpeedDX,,,12.8,autosize,autosize,3,Electric,,autosize,10,,,,,autosize,ProportionalMinimum;
"""


def test_adapter_emits_vav_template_only_for_covered_systems():
    text, _ = adapt_us_idf_for_gpusim(_VAV_IDF)
    assert text.count("OpenUBEM:VavTemplate") == 3
    assert "OpenUBEM:ZoneOutdoorAir" in text
    other, _ = adapt_us_idf_for_gpusim(_VAV_IDF.replace("TwoSpeedDX", "None"))
    assert "OpenUBEM:VavTemplate" not in other


def _stepped_economizer(x_min, t_ret, w_ret, t_oa, w_oa, t_sp):
    """Economizer of EnergyPlus 23.1 in float64: linear pre-check, then regula falsi to 1e-4 K."""

    def mix_t(x):
        h = lambda t, w: 1.00484e3 * t + w * (2.50094e6 + 1.85895e3 * t)
        w = x * w_oa + (1.0 - x) * w_ret
        enthalpy = x * h(t_oa, w_oa) + (1.0 - x) * h(t_ret, w_ret)
        return (enthalpy - 2.50094e6 * w) / (1.00484e3 + 1.85895e3 * w)

    x = x_min
    if t_oa < t_ret:
        x = min(max((t_ret - t_sp) / (t_ret - t_oa), x_min), 1.0)
    if x_min < x < 1.0:
        a, b = x_min, 1.0
        ya, yb = t_sp - mix_t(a), t_sp - mix_t(b)
        if ya * yb <= 0.0:
            for _ in range(500):
                c = (ya * b - yb * a) / (ya - yb)
                yc = t_sp - mix_t(c)
                if abs(yc) < 1.0e-4:
                    break
                if (ya < 0.0) == (yc < 0.0):
                    a, ya = c, yc
                else:
                    b, yb = c, yc
            x = c
    return x, mix_t(x) - t_sp


def test_economizer_residual_matches_stepped_solver(kernel):
    rng = np.random.default_rng(26)
    on = np.array([1.0], dtype=np.float32)
    seen = {"moist_leak": 0, "dry_cold_side": 0, "min_oa": 0, "full_oa": 0}
    for _ in range(4000):
        x_min = float(np.float32(rng.uniform(0.05, 0.6)))
        t_ret, t_oa, t_sp = (float(np.float32(v)) for v in (rng.uniform(20, 27), rng.uniform(-20, 28), rng.uniform(11, 18)))
        w_ret, w_oa = (float(np.float32(v)) for v in (rng.uniform(0.002, 0.012), rng.uniform(0.0005, 0.016)))
        x64, dt64 = _stepped_economizer(x_min, t_ret, w_ret, t_oa, w_oa, t_sp)
        x, dt = V.economizer_enthalpy_mix(x_min, t_ret, w_ret, t_oa, w_oa, t_sp, True)
        assert x == pytest.approx(x64, abs=1.0e-9)
        assert dt == pytest.approx(dt64, abs=1.0e-9)
        x32, dt32 = _call(kernel.econ_mix, on, [x_min, t_ret, w_ret, t_oa, w_oa, t_sp], 2)
        assert x32 == pytest.approx(x64, abs=2.0e-5)
        assert dt32 == pytest.approx(dt64, abs=4.0e-6 if abs(dt64) > 1.0e-3 else 2.0e-7, rel=2.0e-3)
        seen["moist_leak"] += x_min < x64 < 1.0 and dt64 > 1.0e-6
        seen["dry_cold_side"] += x_min < x64 < 1.0 and dt64 < -1.0e-7
        seen["min_oa"] += x64 == x_min
        seen["full_oa"] += x64 == 1.0
    assert min(seen.values()) > 20, seen


@pytest.mark.parametrize("stem", STEMS)
def test_coil_tolerance_switch(kernel, stem):
    spec, sizes = _sized(stem)
    on, off = V.vav_params(spec, sizes), V.vav_params(spec, sizes, False)
    assert off[154] == 0.0 and on[:154] == off[:154]
    if spec.dx_coil is not None:
        assert on == off
        return
    assert on[154] == pytest.approx(min(0.001, 0.001 / (2100.0 * sizes.chw_flow_m3_s)))
    m_max = sum(sizes.zone_max_flow_m3_s) * V.psy_rho_air_fn_pb_tdb_w(PB, 20.0, 0.0)
    tight = [*on[:154], 1.7e-6]
    leaks = 0
    for t_oa in np.arange(-10.0, 10.0, 0.5):
        x = [0.6 * m_max, m_max, 23.0, 0.009, 14.0, 0.15 * m_max, 0.0, t_oa, 0.002, 3.0, PB, 29.4]
        out_on = _call(kernel.system_step, tight, x, 12)
        out_off = _call(kernel.system_step, off, x, 12)
        assert out_off[10] == 0.0 and out_off[4] == 0.0 and out_off[7] == 0.0
        assert 0.0 <= out_on[10] < 0.02 * sizes.chw_coil_cap_w
        if out_on[10] > 0.0:
            leaks += 1
            assert out_on[4] > 0.0 and out_on[7] > 0.0
    assert leaks > 5
