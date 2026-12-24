import json

from openubem.gpusim.us_adapter import expose_us_roofs
from scripts.gpusim.us_gpusim_runner import (
    BuildingRecord,
    _read_us_idf,
    _write_roof_report,
    build_parser,
)


def _surface(name, kind, boundary, sun, wind, extra=""):
    target = "Other" if boundary == "Surface" else ""
    return (
        f"BuildingSurface:Detailed,\n    {name},  !- Name\n    {kind},\n    C,\n"
        f"    Z,\n{extra}    {boundary},\n    {target},\n    {sun},  !- Sun\n"
        f"    {wind},  !- Wind\n    autocalculate,\n    3,\n"
        "    0,0,3, 1,0,3, 1,1,3;\n\n"
    )


RAW = (
    "Version,23.1;\n\n"
    + _surface("R1", "Roof", "Outdoors", "NoSun", "NoWind")
    + _surface("R2", "Ceiling", "Outdoors", "nosun", "NOWIND", extra="    ,\n")
    + _surface("R3", "Roof", "Outdoors", "SunExposed", "NoWind")
    + _surface("C1", "Ceiling", "Surface", "NoSun", "NoWind")
    + _surface("W1", "Wall", "Outdoors", "NoSun", "NoWind")
    + _surface("F1", "Floor", "Ground", "NoSun", "NoWind")
)

EXPECTED = (
    "Version,23.1;\n\n"
    + _surface("R1", "Roof", "Outdoors", "SunExposed", "WindExposed")
    + _surface("R2", "Ceiling", "Outdoors", "SunExposed", "WindExposed", extra="    ,\n")
    + _surface("R3", "Roof", "Outdoors", "SunExposed", "WindExposed")
    + _surface("C1", "Ceiling", "Surface", "NoSun", "NoWind")
    + _surface("W1", "Wall", "Outdoors", "NoSun", "NoWind")
    + _surface("F1", "Floor", "Ground", "NoSun", "NoWind")
)


def test_only_outdoor_roofs_change():
    assert expose_us_roofs(RAW) == (EXPECTED, 3)


def test_second_application_is_a_no_op():
    assert expose_us_roofs(EXPECTED) == (EXPECTED, 0)


def test_flag_off_keeps_the_raw_text():
    payload = RAW.encode("utf-8")
    assert _read_us_idf(payload, False) == (RAW, 0)
    assert _read_us_idf(payload, True) == (EXPECTED, 3)


def test_flag_is_on_by_default_for_every_command():
    parser = build_parser()
    for command in ("hourly-pilot", "retrofit-scenarios", "check-inputs", "check-physics"):
        assert parser.parse_args([command]).expose_roofs is True
        assert parser.parse_args([command, "--no-expose-roofs"]).expose_roofs is False


def test_report_records_flag_and_count(tmp_path):
    record = BuildingRecord("c", "x", "1", "1", "a", 1.0, "w", "", "s", "h", "f", 3)
    _write_roof_report(tmp_path, [record], True)
    report = json.loads((tmp_path / "roof_exposure.json").read_text())
    assert report["expose_roofs"] is True
    assert report["roofs_changed"] == 3
