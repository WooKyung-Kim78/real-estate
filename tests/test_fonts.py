from __future__ import annotations

from realestate.lib.fonts import DEFAULT_FONT, FONT_OPTIONS, font_option
from realestate.lib.samples import sample_project
from realestate.lib.schema import parse_project


def test_default_font_and_options():
    assert DEFAULT_FONT == "binggrae"
    assert [f.weight for f in font_option("binggrae").files] == [400, 700]
    assert [o.id for o in FONT_OPTIONS] == ["binggrae", "system"]
    assert font_option(None).id == "binggrae"


def test_missing_video_font_gets_default_and_unknown_font_is_rejected():
    rest = sample_project().model_dump(mode="json")
    rest.pop("videoFont")
    project, _ = parse_project(rest)
    assert project is not None
    assert project.videoFont == "binggrae"
    system, _ = parse_project({**rest, "videoFont": "system"})
    assert system is not None
    assert system.videoFont == "system"
    unknown, errors = parse_project({**rest, "videoFont": "comic"})
    assert unknown is None
    assert "videoFont" in ",".join(errors)
