import json
from pathlib import Path

import numpy as np
from PIL import Image

from realestate.cli import make_music, make_samples
from realestate.lib.schema import parse_project

ROOT = Path(__file__).resolve().parent.parent


def test_make_music_reproduces_committed_wavs(tmp_path: Path) -> None:
    assert make_music.main(["--out", str(tmp_path)]) == 0
    for name in ("bright-morning.wav", "calm-evening.wav"):
        assert (tmp_path / name).read_bytes() == (ROOT / "public" / "music" / name).read_bytes()


def test_make_samples_reproduces_committed_samples(tmp_path: Path) -> None:
    assert make_samples.main(["--out", str(tmp_path)]) == 0
    for name in ("asking.csv", "molit-apt-rent.csv", "molit-apt-sale-few.csv", "molit-apt-sale.csv"):
        assert (tmp_path / "samples" / name).read_bytes() == (ROOT / "samples" / name).read_bytes()
    for n in range(1, 7):
        made = np.array(Image.open(tmp_path / "sample-media" / f"room-{n}.png"))
        committed = np.array(Image.open(ROOT / "public" / "sample-media" / f"room-{n}.png"))
        assert made.shape == committed.shape
        assert (made == committed).all()


def test_make_samples_projects_are_valid_test_data(tmp_path: Path) -> None:
    make_samples.main(["--out", str(tmp_path)])
    for name, listing_id, reported in (
        ("project-with-compare.json", "sample-sale-001", 10),
        ("project-insufficient-compare.json", "sample-sale-002", 6),
    ):
        project, errors = parse_project(json.loads((tmp_path / "samples" / name).read_text(encoding="utf-8")))
        assert errors == []
        assert project is not None
        assert project.listing.isTestData is True
        assert project.listing.listingId == listing_id
        assert len(project.comparison.reportedRows) == reported
