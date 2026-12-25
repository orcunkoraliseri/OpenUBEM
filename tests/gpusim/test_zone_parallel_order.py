"""Zone-parallel CUDA kernels, emulated on the processor in several zone orders.

The CuPy calls made by ``run_general_cuda`` are replaced by a shim that compiles
the CUDA source as C++20 and runs each thread of a block as a coroutine that
suspends at ``__syncthreads``. No graphics card is needed.

Zone orders must give bit-identical results. Against ``run_general_host`` the
zone kernels evaluate T^4 with another multiplication order (ulp differences),
so agreement is to accumulated float32 rounding: see the tolerances below.
"""

from __future__ import annotations

import ctypes
import dataclasses
import hashlib
import json
import re
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest

import scripts.gpusim.verify_m7c_s2b as m7c
from openubem.gpusim.backends import general_cuda, general_host
from openubem.gpusim import general_model, us_other_systems, us_systems, us_vav
from openubem.gpusim.general_model import compile_general_batch
from openubem.gpusim.weather import load_epw_weather
from tests.gpusim import us_other_templates

FORWARD, BACKWARD, SHUFFLED = 0, 1, 2
RUN_DAYS = [*range(0, 4), *range(190, 194)]
ANNUAL_RTOL = 2.0e-5
HOURLY_ATOL_OF_PEAK = 1.0e-4

_PRELUDE = r"""
#include <algorithm>
#include <coroutine>
#include <cstdlib>
#include <exception>
#include <math.h>
#include <random>
#include <vector>
#define __CUDACC__ 1
#define __device__
#define __global__
#define __shared__ static
struct dim3 { unsigned x; };
static dim3 blockIdx, blockDim, threadIdx;
static inline void atomicAdd(float *p, float v) { *p += v; }
static int barrier_any = 0, barrier_result = 0;
struct KernelThread {
    struct promise_type {
        KernelThread get_return_object() {
            return {std::coroutine_handle<promise_type>::from_promise(*this)};
        }
        std::suspend_always initial_suspend() { return {}; }
        std::suspend_always final_suspend() noexcept { return {}; }
        void return_void() {}
        void unhandled_exception() { std::terminate(); }
    };
    std::coroutine_handle<promise_type> handle;
};
struct Barrier {
    int predicate;
    bool await_ready() { return false; }
    void await_suspend(std::coroutine_handle<>) { barrier_any |= (predicate != 0); }
    int await_resume() { return barrier_result; }
};
#define __syncthreads() co_await Barrier{0}
#define __syncthreads_or(p) (co_await Barrier{(p)})
static std::vector<int> ordered(int n, int order, std::mt19937 &rng) {
    std::vector<int> ids(n);
    for (int i = 0; i < n; ++i) ids[i] = (order == 1) ? n - 1 - i : i;
    if (order == 2) std::shuffle(ids.begin(), ids.end(), rng);
    return ids;
}
"""

_PLAIN_LAUNCHER = r"""
extern "C" void L_{name}(int grid, int block, int order, void **a) {{
    std::mt19937 rng(7);
    blockDim.x = block;
    for (int id : ordered(grid * block, order, rng)) {{
        blockIdx.x = id / block;
        threadIdx.x = id % block;
        {name}({casts});
    }}
}}
"""

_BARRIER_LAUNCHER = r"""
extern "C" void L_{name}(int grid, int block, int order, void **a) {{
    std::mt19937 rng(7);
    blockDim.x = block;
    for (int b : ordered(grid, order, rng)) {{
        blockIdx.x = b;
        std::vector<std::coroutine_handle<>> threads;
        for (int t = 0; t < block; ++t) {{
            threadIdx.x = t;
            threads.push_back({name}({casts}).handle);
        }}
        int running = block;
        while (running > 0) {{
            barrier_any = 0;
            int finished = 0;
            for (int t : ordered(block, order, rng)) {{
                blockIdx.x = b;
                threadIdx.x = t;
                threads[t].resume();
                if (threads[t].done()) ++finished;
            }}
            if (finished != 0 && finished != block) std::abort();
            running -= finished;
            barrier_result = barrier_any;
        }}
        for (auto &h : threads) h.destroy();
    }}
}}
"""

_DTYPES = {"float": np.float32, "int": np.int32, "unsigned char": np.uint8}


class _Array(np.ndarray):
    def get(self):
        return np.asarray(self).copy()


def _wrap(a):
    return np.ascontiguousarray(a).view(_Array)


class _Module:
    def __init__(self, code: str, order: int, build_dir: Path, compiler: str):
        self.order = order
        self.params = {}
        launchers = []
        for m in re.finditer(r"__global__ void (\w+)\(", code):
            name = m.group(1)
            end = code.index("\n) {", m.end())
            stop = code.find("__global__ void", end)
            body = code[end: stop if stop >= 0 else len(code)]
            params = []
            for p in code[m.end():end].split(","):
                p = " ".join(p.split())
                if p:
                    ctype, ident = p.rsplit(" ", 1)
                    params.append((ctype.replace("const ", ""), ident.startswith("*")))
            self.params[name] = params
            casts = ", ".join(
                f"({c}*)a[{i}]" if is_ptr else f"*({c}*)a[{i}]" for i, (c, is_ptr) in enumerate(params)
            )
            barrier = "__syncthreads" in body
            if barrier:
                code = code.replace(f"__global__ void {name}(", f"__global__ KernelThread {name}(")
            launchers.append((_BARRIER_LAUNCHER if barrier else _PLAIN_LAUNCHER).format(name=name, casts=casts))
        source = _PRELUDE + code + "".join(launchers)
        digest = hashlib.sha256(source.encode()).hexdigest()[:16]
        lib = build_dir / f"emulated_{digest}.so"
        if not lib.is_file():
            cpp = build_dir / f"emulated_{digest}.cpp"
            cpp.write_text(source, encoding="utf-8")
            proc = subprocess.run(
                [compiler, "-O2", "-std=c++20", "-shared", "-fPIC", str(cpp), "-o", str(lib)],
                capture_output=True, text=True, check=False,
            )
            assert proc.returncode == 0, proc.stderr[-4000:]
        self.lib = ctypes.CDLL(str(lib))

    def get_function(self, name: str):
        params = self.params[name]
        launcher = getattr(self.lib, "L_" + name)

        def launch(grid, block, args):
            assert len(args) == len(params), (name, len(args), len(params))
            keep, ptrs = [], (ctypes.c_void_p * len(args))()
            for i, (arg, (ctype, is_ptr)) in enumerate(zip(args, params)):
                value = arg if is_ptr else np.array(arg)
                assert value.dtype == _DTYPES[ctype] and value.flags.c_contiguous, (name, i, ctype, value.dtype)
                keep.append(value)
                ptrs[i] = value.ctypes.data
            launcher(grid[0], block[0], self.order, ptrs)

        return launch


def _fake_cupy(order: int, build_dir: Path, compiler: str) -> types.ModuleType:
    cp = types.ModuleType("cupy")
    cp.float32, cp.float64, cp.int32, cp.uint8, cp.ndarray = np.float32, np.float64, np.int32, np.uint8, np.ndarray
    cp.RawModule = lambda code, options=(): _Module(code, order, build_dir, compiler)
    cp.asarray = lambda a, dtype=None: _wrap(np.array(a, dtype=dtype))
    cp.zeros = lambda shape, dtype=float: _wrap(np.zeros(shape, dtype=dtype))
    cp.ones = lambda shape, dtype=float: _wrap(np.ones(shape, dtype=dtype))
    cp.sum = lambda a: np.asarray(np.sum(a)).view(_Array)
    cp.stack = lambda a, axis=0: _wrap(np.stack(a, axis=axis))
    cp.ascontiguousarray = lambda a, dtype=None: _wrap(np.ascontiguousarray(a, dtype=dtype))
    cp.cuda = types.SimpleNamespace(Stream=types.SimpleNamespace(null=types.SimpleNamespace(synchronize=lambda: None)))
    return cp


@pytest.fixture(scope="module")
def compiler() -> str:
    try:
        return general_host._find_cpp_compiler()
    except RuntimeError as exc:
        pytest.skip(str(exc))


@pytest.fixture(scope="module")
def case(tmp_path_factory, compiler):
    tmp = tmp_path_factory.mktemp("zone_order")
    texts = {
        "3z_uncond": m7c._build_eu_3zone_apartment_idf(m7c.BOLOGNA_EPW, "3z_uncond"),
        "duplex": m7c._build_2storey_duplex_idf(m7c.BOLOGNA_EPW, "duplex"),
        "3z_cond": m7c._build_eu_3zone_apartment_idf(m7c.BOLOGNA_EPW, "3z_cond", with_uncond_core=False),
    }
    paths = []
    for name, text in texts.items():
        paths.append(tmp / f"{name}.idf")
        paths[-1].write_text(text, encoding="utf-8")
    weather = load_epw_weather(m7c.BOLOGNA_EPW, steps_per_hour=12)
    batch = compile_general_batch(
        paths, [weather] * 3, np.zeros(3, dtype=np.int32), list(texts), compute_shading=False
    )
    batch = dataclasses.replace(
        batch,
        zone_has_cooling=np.ones_like(batch.zone_has_cooling),
        zone_cool_sp_hr=np.full_like(batch.zone_cool_sp_hr, 24.0),
    )
    steps = np.concatenate([np.arange(d * 288, (d + 1) * 288) for d in RUN_DAYS])
    weather = dataclasses.replace(
        weather,
        **{
            f.name: getattr(weather, f.name)[steps]
            for f in dataclasses.fields(weather)
            if not f.name.startswith("warmup_") and isinstance(getattr(weather, f.name), np.ndarray)
        },
    )
    assert batch.steps_per_hour == weather.steps_per_hour
    assert int((batch.surf_partner_idx >= 0).sum()) > 0
    assert int(np.diff(batch.zone_offset).max()) > 2
    host = general_host.run_general_host(batch, [weather], record_zone_temp=True, max_workers=1)
    assert host.hourly_heating_j.sum() > 0 and host.hourly_cooling_j.sum() > 0
    return batch, weather, host, tmp


def _run_emulated(monkeypatch, order, case, compiler):
    batch, weather, _, build_dir = case
    fake = _fake_cupy(order, build_dir, compiler)
    assert fake.sum(fake.ones(3, dtype=fake.int32)).get().shape == ()
    monkeypatch.setitem(sys.modules, "cupy", fake)
    general_cuda._compile_general_cuda_module.cache_clear()
    try:
        return general_cuda.run_general_cuda(batch, [weather], zone_parallel=True, record_zone_temp=True)
    finally:
        general_cuda._compile_general_cuda_module.cache_clear()


@pytest.mark.parametrize("block_threads", [None, 2], ids=["shared_blocks", "striding_blocks"])
def test_zone_parallel_is_order_independent_and_matches_host(monkeypatch, case, compiler, block_threads):
    if block_threads is not None:
        monkeypatch.setattr(general_cuda, "_zone_block_threads", lambda *_: block_threads, raising=False)
    batch, _, host, _ = case
    runs = {o: _run_emulated(monkeypatch, o, case, compiler) for o in (FORWARD, BACKWARD, SHUFFLED)}

    exact = (
        "hourly_heating_j", "hourly_cooling_j", "zone_annual_kwh", "zone_annual_cool_kwh",
        "zone_mean_air_temp_c", "warmup_days",
    )
    for order in (BACKWARD, SHUFFLED):
        for key in exact:
            np.testing.assert_array_equal(
                getattr(runs[order], key), getattr(runs[FORWARD], key), err_msg=f"order {order}: {key}"
            )

    res = runs[FORWARD]
    np.testing.assert_array_equal(res.warmup_days, host.warmup_days)
    for key in ("hourly_heating_j", "hourly_cooling_j"):
        got, want = getattr(res, key), getattr(host, key)
        for b, bid in enumerate(batch.building_ids):
            peak = max(float(np.abs(want[b]).max()), 1.0)
            assert np.abs(got[b] - want[b]).max() <= HOURLY_ATOL_OF_PEAK * peak, f"{bid} {key} hourly"
            np.testing.assert_allclose(got[b].sum(), want[b].sum(), rtol=ANNUAL_RTOL, err_msg=f"{bid} {key}")
    np.testing.assert_allclose(res.zone_mean_air_temp_c, host.zone_mean_air_temp_c, rtol=0, atol=1.0e-3)


SYSTEM_KEYS = ("hourly_fan_j", "hourly_cooling_elec_j", "hourly_heating_elec_j", "hourly_heating_gas_j")


@pytest.fixture(scope="module")
def system_case(case):
    batch, weather, _, build_dir = case
    meta = json.loads((Path(__file__).parent / "fixtures" / "us_systems_cases.json").read_text())
    systems = [meta["way_1005410330"], meta["way_1004598203"]]
    infos = []
    zone_sys = np.zeros((batch.n_zones_total, general_model.SYS_STRIDE), dtype=np.float32)
    for z in range(batch.n_zones_total):
        if not batch.zone_has_hvac[z]:
            infos.append(None)
            continue
        m = systems[int(batch.zone_bldg_idx[z]) % 2]
        oa = 0.01
        info = {
            "type": general_model.SYS_SINGLE_ZONE, "v_oa": oa, "oa_hr": np.full(8760, oa),
            "fan_hr": np.ones(8760), "supply_max": None, "sf_heat": 1.0, "sf_cool": 1.0,
            "group": str(z),
            "single_zone": {"spec": us_systems.parse_system(m["system"]), "elevation": m["elevation"]},
        }
        infos.append(info)
        zone_sys[z, 0] = general_model.SYS_SINGLE_ZONE
        zone_sys[z, 4:6] = (12.8, 50.0)
        zone_sys[z, general_model.SYS_HDR : general_model.SYS_HDR + 8760] = info["oa_hr"]
        zone_sys[z, general_model.SYS_HDR + 8760 :] = info["fan_hr"]
    batch = dataclasses.replace(batch, zone_sys=zone_sys, zone_sys_info=infos, zone_sys_sized=False)
    host = general_host.run_general_host(batch, [weather], record_zone_temp=True, max_workers=1)
    assert all(getattr(host, key).sum() > 0 for key in ("hourly_fan_j", "hourly_cooling_elec_j"))
    assert host.hourly_heating_elec_j.sum() > 0 and host.hourly_heating_gas_j.sum() > 0
    return batch, weather, host, build_dir


def test_single_zone_system_is_order_independent_and_matches_host(monkeypatch, system_case, compiler):
    batch, _, host, _ = system_case
    runs = {o: _run_emulated(monkeypatch, o, system_case, compiler) for o in (FORWARD, BACKWARD, SHUFFLED)}
    keys = ("hourly_heating_j", "hourly_cooling_j", *SYSTEM_KEYS)
    for order in (BACKWARD, SHUFFLED):
        for key in (*keys, "zone_mean_air_temp_c", "zone_design_flow_m3_s"):
            np.testing.assert_array_equal(
                getattr(runs[order], key), getattr(runs[FORWARD], key), err_msg=f"order {order}: {key}"
            )
    res = runs[FORWARD]
    np.testing.assert_allclose(res.zone_design_flow_m3_s, host.zone_design_flow_m3_s, rtol=1.0e-4)
    for key in keys:
        got, want = getattr(res, key), getattr(host, key)
        for b, bid in enumerate(batch.building_ids):
            peak = max(float(np.abs(want[b]).max()), 1.0)
            worst = np.abs(got[b] - want[b]).max() / peak
            total = float(want[b].sum())
            print(f"card-vs-host {bid} {key} hourly {worst:.2e} annual {abs(got[b].sum() - total) / max(total, 1.0):.2e}")
            assert worst <= 1.0e-3, f"{bid} {key} hourly"
            np.testing.assert_allclose(got[b].sum(), total, rtol=1.0e-4, atol=3.6e4, err_msg=f"{bid} {key}")


@pytest.fixture(scope="module")
def water_case(case):
    batch, weather, _, build_dir = case
    water = np.zeros((batch.n_zones_total, 8760, 4), dtype=np.float32)
    water[:, :, 1] = 20.0 + np.arange(batch.n_zones_total, dtype=np.float32)[:, None]
    water[:, :, 0] = water[:, :, 1] * 60.0
    water[:, :, 2] = 0.05
    water[:, :, 3] = 0.001
    batch = dataclasses.replace(batch, zone_water=water)
    host = general_host.run_general_host(batch, [weather], record_zone_temp=True)
    return batch, weather, host, build_dir


def test_water_gain_is_order_independent_and_matches_host(monkeypatch, case, water_case, compiler):
    batch, _, host, _ = water_case
    runs = {o: _run_emulated(monkeypatch, o, water_case, compiler) for o in (FORWARD, BACKWARD, SHUFFLED)}
    keys = ("hourly_heating_j", "hourly_cooling_j", "zone_mean_air_temp_c")
    for order in (BACKWARD, SHUFFLED):
        for key in keys:
            np.testing.assert_array_equal(
                getattr(runs[order], key), getattr(runs[FORWARD], key), err_msg=f"order {order}: {key}"
            )
    res = runs[FORWARD]
    assert np.abs(host.zone_mean_air_temp_c - case[2].zone_mean_air_temp_c).max() > 0.1
    for key in keys[:2]:
        got, want = getattr(res, key), getattr(host, key)
        for b, bid in enumerate(batch.building_ids):
            peak = max(float(np.abs(want[b]).max()), 1.0)
            worst = np.abs(got[b] - want[b]).max() / peak
            total = float(want[b].sum())
            print(f"water card-vs-host {bid} {key} hourly {worst:.2e} annual {abs(got[b].sum() - total) / max(total, 1.0):.2e}")
            assert worst <= HOURLY_ATOL_OF_PEAK, f"{bid} {key} hourly"
            np.testing.assert_allclose(got[b].sum(), total, rtol=ANNUAL_RTOL, err_msg=f"{bid} {key}")
    np.testing.assert_allclose(res.zone_mean_air_temp_c, host.zone_mean_air_temp_c, rtol=0, atol=1.0e-3)


VAV_KEYS = (*SYSTEM_KEYS, "hourly_pump_j", "hourly_tower_j")


@pytest.fixture(scope="module", params=["way_382991738", "relation_5682408"], ids=["packaged_vav", "chilled_water_vav"])
def vav_case(case, request):
    batch, weather, _, build_dir = case
    meta = json.loads((Path(__file__).parent / "fixtures" / "us_vav_meta.json").read_text())
    spec = us_vav.parse_vav_system(meta[request.param]["idf_min"])
    template = spec.zones[0]
    zones = tuple(
        dataclasses.replace(template, name=f"z{z}")
        for z in range(batch.n_zones_total) if batch.zone_has_hvac[z]
    )
    infos = []
    zone_sys = np.zeros((batch.n_zones_total, general_model.SYS_STRIDE), dtype=np.float32)
    for z in range(batch.n_zones_total):
        if not batch.zone_has_hvac[z]:
            infos.append(None)
            continue
        b = int(batch.zone_bldg_idx[z])
        z_spec = next(s for s in zones if s.name == f"z{z}")
        own = tuple(s for s in zones if int(batch.zone_bldg_idx[int(s.name[1:])]) == b)
        info = {
            "type": general_model.SYS_VAV_PLANT, "v_oa": 0.02, "oa_hr": np.full(8760, 0.02),
            "fan_hr": np.full(8760, 2.0), "supply_max": None, "sf_heat": 1.0, "sf_cool": 1.0,
            "group": "sys",
            "vav": {"spec": dataclasses.replace(spec, zones=own), "zone": z_spec, "elevation": 50.0},
        }
        infos.append(info)
        zone_sys[z, 0] = general_model.SYS_VAV_PLANT
        zone_sys[z, 4:6] = (12.8, 50.0)
        zone_sys[z, general_model.SYS_HDR : general_model.SYS_HDR + 8760] = info["oa_hr"]
        zone_sys[z, general_model.SYS_HDR + 8760 :] = info["fan_hr"]
    batch = dataclasses.replace(batch, zone_sys=zone_sys, zone_sys_info=infos, zone_sys_sized=False)
    host = general_host.run_general_host(batch, [weather], record_zone_temp=True, max_workers=1)
    assert host.hourly_fan_j.sum() > 0 and host.hourly_cooling_elec_j.sum() > 0
    assert (host.hourly_heating_elec_j.sum() + host.hourly_heating_gas_j.sum()) > 0
    assert host.bldg_hvac_covered.all()
    return batch, weather, host, build_dir


@pytest.mark.parametrize("block_threads", [None, 2], ids=["shared_blocks", "striding_blocks"])
def test_vav_system_is_order_independent_and_matches_host(monkeypatch, vav_case, compiler, block_threads):
    if block_threads is not None:
        monkeypatch.setattr(general_cuda, "_zone_block_threads", lambda *_: block_threads, raising=False)
    batch, _, host, _ = vav_case
    runs = {o: _run_emulated(monkeypatch, o, vav_case, compiler) for o in (FORWARD, BACKWARD, SHUFFLED)}
    keys = ("hourly_heating_j", "hourly_cooling_j", *VAV_KEYS)
    for order in (BACKWARD, SHUFFLED):
        for key in (*keys, "zone_mean_air_temp_c", "zone_design_flow_m3_s"):
            np.testing.assert_array_equal(
                getattr(runs[order], key), getattr(runs[FORWARD], key), err_msg=f"order {order}: {key}"
            )
    res = runs[FORWARD]
    np.testing.assert_allclose(res.zone_design_flow_m3_s, host.zone_design_flow_m3_s, rtol=1.0e-4)
    for key in keys:
        got, want = getattr(res, key), getattr(host, key)
        for b, bid in enumerate(batch.building_ids):
            peak = max(float(np.abs(want[b]).max()), 1.0)
            worst = np.abs(got[b] - want[b]).max() / peak
            print(f"card-vs-host {bid} {key} hourly {worst:.2e}")
            assert worst <= 1.0e-3, f"{bid} {key} hourly"
            np.testing.assert_allclose(got[b].sum(), want[b].sum(), rtol=1.0e-4, atol=3.6e4, err_msg=f"{bid} {key}")


@pytest.fixture(scope="module", params=["wshp", "fancoil", "ptac"])
def unit_case(case, request):
    batch, weather, _, build_dir = case
    kind = request.param
    spec = us_other_templates.spec(kind)
    infos = []
    zone_sys = np.zeros((batch.n_zones_total, general_model.SYS_STRIDE), dtype=np.float32)
    for z in range(batch.n_zones_total):
        if not batch.zone_has_hvac[z]:
            infos.append(None)
            continue
        code = us_other_systems.KIND_CODES[kind]
        infos.append({
            "type": code, "v_oa": 0.02, "oa_hr": np.full(8760, 0.02), "fan_hr": np.full(8760, 2.0),
            "supply_max": None, "sf_heat": 1.0, "sf_cool": 1.0, "group": "sys", "t_cool": 14.0, "t_heat": 50.0,
            "unit": {"kind": kind, "spec": spec, "elevation": 50.0},
        })
        zone_sys[z, 0] = code
        zone_sys[z, general_model.SYS_HDR + 8760 :] = 2.0
    batch = dataclasses.replace(batch, zone_sys=zone_sys, zone_sys_info=infos, zone_sys_sized=False)
    host = general_host.run_general_host(batch, [weather], record_zone_temp=True, max_workers=1)
    assert host.hourly_fan_j.sum() > 0 and host.hourly_cooling_elec_j.sum() > 0
    assert (host.hourly_heating_elec_j.sum() + host.hourly_heating_gas_j.sum()) > 0
    assert (host.hourly_pump_j.sum() > 0) == (kind != "ptac")
    assert host.bldg_hvac_covered.all()
    assert 10.0 < host.zone_mean_air_temp_c.min() and host.zone_mean_air_temp_c.max() < 45.0
    return batch, weather, host, build_dir


@pytest.mark.parametrize("block_threads", [None, 2], ids=["shared_blocks", "striding_blocks"])
def test_zone_units_are_order_independent_and_match_host(monkeypatch, unit_case, compiler, block_threads):
    test_vav_system_is_order_independent_and_matches_host(monkeypatch, unit_case, compiler, block_threads)
