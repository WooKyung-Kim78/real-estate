import json
from pathlib import Path

import pytest

from realestate.lib.hash import hash_of, stable_stringify
from realestate.lib.schema import Project, parse_project

ROOT = Path(__file__).resolve().parent.parent


# 값은 기존 TypeScript 구현(src/lib/hash.ts)의 출력과 같아야 한다
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1.0, "1"),
        (84.97, "84.97"),
        (1e21, "1e+21"),
        (1e-7, "1e-7"),
        (0.000001, "0.000001"),
        (123456789012345680000.0, "123456789012345680000"),
        (-0.0, "0"),
        (0.1 + 0.2, "0.30000000000000004"),
        (1.5e300, "1.5e+300"),
        (100, "100"),
        ({"b": 1, "a": [1, None, '한글\x07"x'], "c": None, "d": {"z": True}}, '{"a":[1,null,"한글\\u0007\\"x"],"b":1,"d":{"z":true}}'),
    ],
)
def test_stable_stringify_matches_js(value, expected):
    assert stable_stringify(value) == expected


def test_hash_of_matches_js():
    assert hash_of({"a": 1, "b": "한글", "c": [1.5, 2]}) == "e8cf77b049fb61b0"


@pytest.mark.parametrize("path", sorted((ROOT / "samples").glob("project-*.json")))
def test_sample_projects_parse(path: Path):
    project, errors = parse_project(json.loads(path.read_text(encoding="utf-8")))
    assert errors == []
    assert isinstance(project, Project)
    # 저장했다가 다시 읽어도 같은 내용이다
    again, errs = parse_project(project.to_json_dict())
    assert errs == [] and again == project


def test_music_null_survives_roundtrip():
    base = {"listing": {"listingId": "a", "dealType": "SALE"}, "office": {}, "audio": {"music": {"id": None}}}
    project, errors = parse_project(base)
    assert errors == [] and project is not None
    assert project.audio.music.id is None
    again, _ = parse_project(project.to_json_dict())
    assert again is not None and again.audio.music.id is None


def test_parse_errors_have_paths():
    project, errors = parse_project({"listing": {"listingId": "a", "dealType": "BAD"}, "office": {}})
    assert project is None
    assert any(e.startswith("listing.dealType") for e in errors)
