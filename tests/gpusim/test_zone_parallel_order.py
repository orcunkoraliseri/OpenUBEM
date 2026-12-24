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
import re
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest

import scripts.gpusim.verify_m7c_s2b as m7c
from openubem.gpusim.backends import general_cuda, general_host
from openubem.gpusim.general_model import compile_general_batch
from openubem.gpusim.weather import load_epw_weather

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
    cp.sum = lambda a: _wrap(np.asarray(np.sum(a)))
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
    monkeypatch.setitem(sys.modules, "cupy", _fake_cupy(order, build_dir, compiler))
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
