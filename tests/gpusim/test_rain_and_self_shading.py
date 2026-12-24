"""Wet outside surfaces in rain and self-shading of a building, without a graphics card."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

import scripts.gpusim.verify_m7c_s2b as m7c
from openubem.gpusim.backends import general_host
from openubem.gpusim.general_model import compile_general_batch
from openubem.gpusim.shading import compute_building_shadows, triangulate_planar_polygon
from openubem.gpusim.weather import _wet_bulb, load_epw_weather
from tests.gpusim.test_zone_parallel_order import (
    ANNUAL_RTOL,
    FORWARD,
    HOURLY_ATOL_OF_PEAK,
    RUN_DAYS,
    _run_emulated,
    compiler,  # noqa: F401
)

R_WALL = 100.0
T_SET = 20.0
OFF = dict(self_shading=False, horizon_shading=False, rain_wetting=False)


def _box(zone, x0, x1, y0, y1, h):
    """Walls, roof and adiabatic floor of one block, counterclockwise seen from outside."""
    faces = {
        "S": ("Wall", [(x0, y0, h), (x0, y0, 0), (x1, y0, 0), (x1, y0, h)]),
        "E": ("Wall", [(x1, y0, h), (x1, y0, 0), (x1, y1, 0), (x1, y1, h)]),
        "N": ("Wall", [(x1, y1, h), (x1, y1, 0), (x0, y1, 0), (x0, y1, h)]),
        "W": ("Wall", [(x0, y1, h), (x0, y1, 0), (x0, y0, 0), (x0, y0, h)]),
        "ROOF": ("Roof", [(x0, y0, h), (x1, y0, h), (x1, y1, h), (x0, y1, h)]),
        "FLOOR": ("Floor", [(x0, y1, 0), (x1, y1, 0), (x1, y0, 0), (x0, y0, 0)]),
    }
    out = [f"Zone,{zone},0,0,0,0,1,1,{h},{(x1 - x0) * (y1 - y0) * h},{(x1 - x0) * (y1 - y0)};"]
    for key, (kind, verts) in faces.items():
        outside = "Adiabatic,,NoSun,NoWind" if kind == "Floor" else "Outdoors,,SunExposed,WindExposed"
        points = ",".join(f"{c}" for v in verts for c in v)
        out.append(f"BuildingSurface:Detailed,{zone}_{key},{kind},C,{zone},,{outside},,4,{points};")
    out.append(
        f"HVACTemplate:Zone:IdealLoadsAirSystem,{zone},TH,,50,13,0.0156,0.0077,NoLimit,,,NoLimit,,;"
    )
    return "\n".join(out)


def _idf(*blocks, solar="FullExterior", rain="Yes", window=False, r_wall=R_WALL):
    head = f"""Timestep,12;
Building,T,0,City,0.04,0.4,{solar},25,6;
HeatBalanceAlgorithm,ConductionTransferFunction;
RunPeriod,R,1,1,,12,31,,Sunday,No,No,No,{rain},No;
Material:NoMass,M,Rough,{r_wall},0.9,0.7,0.7;
Construction,C,M;
WindowMaterial:SimpleGlazingSystem,G,2.0,0.6;
Construction,CW,G;
Schedule:Constant,SPH,,{T_SET};
Schedule:Constant,SPC,,60;
HVACTemplate:Thermostat,TH,SPH,,SPC,;
"""
    text = head + "\n".join(_box(*b) for b in blocks)
    if window:
        name, x0, x1, y0, _, _ = blocks[0]
        pts = f"{x0 + 1},{y0},2,{x0 + 1},{y0},1,{x1 - 1},{y0},1,{x1 - 1},{y0},2"
        text += f"\nFenestrationSurface:Detailed,W,Window,CW,{name}_S,,,,1,4,{pts};"
    return text


L_SHAPE = (("MAIN", 0.0, 10.0, 0.0, 8.0, 3.0), ("WING", 10.0, 14.0, -6.0, 8.0, 9.0))


@pytest.fixture(scope="module")
def bologna():
    return load_epw_weather(m7c.BOLOGNA_EPW, steps_per_hour=12)


def _compile(tmp_path, text, weather, **kw):
    path = tmp_path / "b.idf"
    path.write_text(text, encoding="utf-8")
    return compile_general_batch([path], [weather], np.zeros(1, dtype=np.int32), ["b"], **kw)


def _heat(batch, weather):
    return general_host.run_general_host(batch, [weather], max_workers=1)


def _still_weather(weather, rain):
    """Constant 5 C, no sun, no wind, sky at the air temperature the surfaces see."""
    changes = {}
    for f in dataclasses.fields(weather):
        value = getattr(weather, f.name)
        if not isinstance(value, np.ndarray):
            continue
        name = f.name.removeprefix("warmup_")
        constant = {"dry_bulb": 5.0, "hum_rat": 0.0015, "dni": 0.0, "dhi": 0.0, "wind_speed": 0.0,
                    "perez_f1": 0.0, "perez_f2": 0.0, "is_rain": float(rain)}.get(name)
        if constant is not None:
            changes[f.name] = np.full_like(value, constant)
    out = dataclasses.replace(weather, **changes)
    wet_bulb = np.full_like(out.wet_bulb, 1.0)
    sky = wet_bulb if rain else out.dry_bulb.copy()
    return dataclasses.replace(
        out,
        wet_bulb=wet_bulb,
        warmup_wet_bulb=np.full_like(out.warmup_wet_bulb, 1.0),
        sky_temp=sky,
        warmup_sky_temp=sky[: len(out.warmup_sky_temp)].copy(),
    )


def test_rain_flag_and_wet_bulb_by_hand(tmp_path):
    lines = m7c.BOLOGNA_EPW.read_text(errors="replace").splitlines()
    rows = [line.split(",") for line in lines[8:]]
    for row in rows:
        row[26], row[27], row[33] = "9", "999999999", "0"
    rows[9][26], rows[9][27] = "0", "'919999999'"
    rows[29][26], rows[29][27], rows[29][33] = "0", "919999999", "0.5"
    rows[49][33] = "1.6"
    path = tmp_path / "rain.epw"
    path.write_text("\n".join(lines[:8] + [",".join(r) for r in rows]) + "\n")
    weather = load_epw_weather(path, steps_per_hour=12)
    wet = np.flatnonzero(weather.is_rain)
    code_without_amount = [*range(9 * 12 + 4, 9 * 12 + 12), *range(10 * 12, 10 * 12 + 7)]
    amount_1_6 = [*range(49 * 12 + 5, 49 * 12 + 12), *range(50 * 12, 50 * 12 + 6)]
    assert wet.tolist() == code_without_amount + amount_1_6

    pressure = np.array([101325.0, 101325.0])
    saturation_20c = 0.014758
    got = _wet_bulb(np.array([20.0, 20.0]), np.array([0.007263, saturation_20c]), pressure)
    assert got[0] == pytest.approx(13.8, abs=0.1)
    assert got[1] == pytest.approx(20.0, abs=0.02)


def test_wet_hour_heating_by_hand(tmp_path, bologna):
    """R = 100 dwarfs every film: heating = area x (20 - outside surface temperature) / R."""
    text = _idf(("Z", 0.0, 10.0, 0.0, 8.0, 3.0))
    area = 2 * (10 * 3 + 8 * 3) + 10 * 8
    heat = {}
    for rain in (False, True):
        weather = _still_weather(bologna, rain)
        batch = _compile(tmp_path, text, weather)
        heat[rain] = float(_heat(batch, weather).annual_heating_kwh[0])
    for rain, t_out in ((False, 5.0), (True, 1.0)):
        assert heat[rain] == pytest.approx(area * (T_SET - t_out) / R_WALL * 8.76, rel=0.02)
    assert heat[True] / heat[False] == pytest.approx((T_SET - 1.0) / (T_SET - 5.0), rel=0.006)


def test_rain_reaches_windows_and_follows_the_idf(tmp_path, bologna):
    zone = ("Z", 0.0, 10.0, 0.0, 8.0, 3.0)
    weather = _still_weather(bologna, True)
    wet = _compile(tmp_path, _idf(zone, window=True), weather)
    assert set(wet.surf_wind_exposed.tolist()) == {0, 2}
    no_flag = _compile(tmp_path, _idf(zone, window=True, rain="No"), weather)
    assert set(no_flag.surf_wind_exposed.tolist()) == {0, 1}
    opaque = _compile(tmp_path, _idf(zone), weather)
    q_wet = float(_heat(wet, weather).annual_heating_kwh[0])
    q_dry = float(_heat(no_flag, weather).annual_heating_kwh[0])
    q_opaque = float(_heat(opaque, weather).annual_heating_kwh[0])
    air_only = (T_SET - 1.0) / (T_SET - 5.0)
    assert (q_wet - q_opaque) / (q_dry - q_opaque) > 1.1 * air_only


def test_wing_shades_wall_by_hand():
    """Sun in the south-east: the wing hides x >= 10 - L of a 10 m south wall (|dy| = dx)."""
    length = 20.0 / 3.0
    wall = np.array([(0, 0, 3), (0, 0, 0), (10, 0, 0), (10, 0, 3)], dtype=float)
    wing = np.array([(10, 0, 30), (10, -length, 30), (10, -length, 0), (10, 0, 0)], dtype=float)
    sun = np.tile(np.array([0.6, -0.6, np.sqrt(1.0 - 0.72)]), (8760, 1))
    normal = np.array([[0.0, -1.0, 0.0]])
    west = np.array([-1.0, 0.0, 0.0])

    def shadows(shade=(), building=(), normals=()):
        return compute_building_shadows(
            [wall], normal, np.array([True]), shade, sun, building_verts=building,
            building_normals=normals, periodic_days=365, device="cpu",
        )

    assert shadows(building=[wing], normals=[west])[0][12, 0] == pytest.approx(1.0 / 3.0, abs=1.0e-6)
    assert shadows(building=[wing], normals=[-west])[0][12, 0] == 1.0
    assert shadows(shade=[wing])[0][12, 0] == pytest.approx(1.0 / 3.0, abs=1.0e-6)

    tall = np.array([(10, 0, 1e5), (10, -1e4, 1e5), (10, -1e4, 0), (10, 0, 0)], dtype=float)
    _, dome, horizon = shadows(building=[tall], normals=[west])
    east = sum(np.cos(np.radians(a)) for a in (15, 30, 45, 60, 75))
    want = 1.0 - east / (2.0 * east + 1.0)
    assert horizon[0] == pytest.approx(want, abs=1.0e-6)
    assert dome[0] == pytest.approx(want, abs=1.0e-6)


def test_upward_roof_casts_no_shadow():
    """A building surface casts only into the hemisphere it faces; a shading surface into both."""
    floor = np.array([(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)], dtype=float)
    above = floor + np.array([0.0, 0.0, 3.0])
    up = np.array([0.0, 0.0, 1.0])
    noon = np.tile(up, (8760, 1))

    def sunlit(**kw):
        return compute_building_shadows(
            [floor], up[None], np.array([True]), kw.pop("shade", ()), noon,
            periodic_days=365, device="cpu", **kw,
        )[0][12, 0]

    assert sunlit(building_verts=[above], building_normals=[up]) == 1.0
    assert sunlit(building_verts=[above], building_normals=[-up]) == 0.0
    assert sunlit(shade=[above]) == 0.0


def test_concave_roof_is_not_filled_in():
    l_roof = np.array(
        [(0, 0, 0), (4, 0, 0), (4, 1, 0), (1, 1, 0), (1, 4, 0), (0, 4, 0)], dtype=float
    )
    area = sum(
        0.5 * np.linalg.norm(np.cross(t[1] - t[0], t[2] - t[0]))
        for t in triangulate_planar_polygon(l_roof)
    )
    assert area == pytest.approx(7.0)


def test_l_building_shades_itself(tmp_path, bologna):
    text = _idf(*L_SHAPE)
    on = _compile(tmp_path, text, bologna)
    off = _compile(tmp_path, text, bologna, **OFF)
    assert off.has_shading == 0 and np.all(off.surf_dif_sky_shdg == 1.0)
    assert on.has_shading == 1
    south = 0
    assert on.surf_dif_sky_shdg[south] < 0.95 and on.surf_dif_hor_shdg[south] < 0.95
    assert on.surf_sunlit_u8[south].min() == 0
    assert on.surf_vf_sky_ir[south] == pytest.approx(
        off.surf_vf_sky_ir[south] * on.surf_dif_sky_shdg[south], rel=1.0e-6
    )
    minimal = _compile(tmp_path, _idf(*L_SHAPE, solar="MinimalShadowing"), bologna)
    assert minimal.has_shading == 0 and np.all(minimal.surf_dif_sky_shdg == 1.0)


def test_rust_and_python_shadows_agree(tmp_path, bologna, monkeypatch):
    pytest.importorskip("_openubem_rust")
    text = _idf(*L_SHAPE)
    fast = _compile(tmp_path, text, bologna)
    monkeypatch.setenv("OPENUBEM_RUST_BACKEND", "off")
    slow = _compile(tmp_path, text, bologna)
    np.testing.assert_allclose(fast.surf_sunlit_u8.astype(int), slow.surf_sunlit_u8.astype(int), atol=1)
    for key in ("surf_dif_sky_shdg", "surf_dif_hor_shdg"):
        np.testing.assert_allclose(getattr(fast, key), getattr(slow, key), atol=1.0e-6)


def test_box_is_unchanged_by_self_shading(tmp_path, bologna):
    text = _idf(("Z", 0.0, 10.0, 0.0, 8.0, 3.0), window=True)
    on = _compile(tmp_path, text, bologna, rain_wetting=False)
    off = _compile(tmp_path, text, bologna, **OFF)
    for f in dataclasses.fields(on):
        a, b = getattr(on, f.name), getattr(off, f.name)
        if isinstance(a, np.ndarray):
            np.testing.assert_array_equal(a, b, err_msg=f.name)
    assert on.has_shading == off.has_shading == 0


def test_options_off_ignore_rain(tmp_path, bologna):
    batch = _compile(tmp_path, _idf(*L_SHAPE, window=True), bologna, **OFF)
    dry = dataclasses.replace(
        bologna,
        is_rain=np.zeros_like(bologna.is_rain),
        warmup_is_rain=np.zeros_like(bologna.warmup_is_rain),
    )
    assert bologna.is_rain.sum() > 0
    np.testing.assert_array_equal(
        _heat(batch, bologna).hourly_heating_j, _heat(batch, dry).hourly_heating_j
    )


def test_card_path_matches_processor_with_both_on(tmp_path, bologna, monkeypatch, compiler):  # noqa: F811
    batch = _compile(tmp_path, _idf(*L_SHAPE, window=True, r_wall=2.0), bologna)
    assert batch.has_shading == 1 and 2 in batch.surf_wind_exposed
    batch = dataclasses.replace(
        batch,
        zone_has_cooling=np.ones_like(batch.zone_has_cooling),
        zone_cool_sp_hr=np.full_like(batch.zone_cool_sp_hr, 24.0),
    )
    steps = np.concatenate([np.arange(d * 288, (d + 1) * 288) for d in RUN_DAYS])
    weather = dataclasses.replace(
        bologna,
        **{
            f.name: getattr(bologna, f.name)[steps]
            for f in dataclasses.fields(bologna)
            if not f.name.startswith("warmup_") and isinstance(getattr(bologna, f.name), np.ndarray)
        },
    )
    every_third_hour = (np.arange(len(steps)) // 12) % 3 == 0
    weather = dataclasses.replace(weather, is_rain=every_third_hour.astype(np.float64))
    host = general_host.run_general_host(batch, [weather], record_zone_temp=True, max_workers=1)
    card = _run_emulated(monkeypatch, FORWARD, (batch, weather, host, tmp_path), compiler)
    for key in ("hourly_heating_j", "hourly_cooling_j"):
        got, want = getattr(card, key), getattr(host, key)
        peak = float(np.abs(want).max())
        assert peak > 0.0
        assert np.abs(got - want).max() <= HOURLY_ATOL_OF_PEAK * peak, key
    np.testing.assert_allclose(
        card.hourly_heating_j.sum(), host.hourly_heating_j.sum(), rtol=ANNUAL_RTOL
    )
    np.testing.assert_allclose(card.zone_mean_air_temp_c, host.zone_mean_air_temp_c, rtol=0, atol=1.0e-3)
