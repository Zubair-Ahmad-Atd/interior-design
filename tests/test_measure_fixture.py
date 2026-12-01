"""The 2D editor measures the gap between two items in JavaScript (web/lib/measure.mjs).
This test makes sure the numbers it is tested against really come from the checker's own Shapely distance.
Run `PYTHONPATH=src python3 scripts/make_measure_fixture.py` to rewrite the file after a catalog change."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from make_measure_fixture import build_cases  # noqa: E402


def test_fixture_matches_shapely_distances():
    saved = json.loads((ROOT / "web" / "lib" / "measure.fixture.json").read_text())
    assert saved == build_cases()


def test_fixture_covers_touching_and_diagonal_cases():
    cases = build_cases()["cases"]
    distances = [c["distance"] for c in cases]
    assert 0 in distances
    assert any(d > 0 for d in distances)
    assert len(cases) >= 100
