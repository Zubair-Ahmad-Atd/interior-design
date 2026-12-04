"""Writes web/lib/measure.fixture.json: pairs of items and the Shapely distance between their footprints,
computed with the same footprint() the checker uses. The JavaScript test reads this file."""
import json
import random
from pathlib import Path

from interior_agent.catalog import CATALOG, PlacedItem, footprint, catalog_listing

OUT = Path(__file__).resolve().parent.parent / "web" / "lib" / "measure.fixture.json"


def build_cases() -> dict:
    rng = random.Random(4)
    types = list(CATALOG)
    cases = []

    def add(a: PlacedItem, b: PlacedItem) -> None:
        cases.append({
            "a": a.model_dump(), "b": b.model_dump(),
            "distance": round(footprint(a).distance(footprint(b)), 6) + 0,
        })

    # touching, side by side and corner to corner
    add(PlacedItem(id="a", type="team_desk", x=5, y=5, rotation=0), PlacedItem(id="b", type="team_desk", x=9.5, y=5, rotation=0))
    add(PlacedItem(id="a", type="team_desk", x=5, y=5, rotation=0), PlacedItem(id="b", type="team_desk", x=9.5, y=7.5, rotation=0))
    # same item twice (overlapping gives 0)
    add(PlacedItem(id="a", type="sofa", x=5, y=5, rotation=90), PlacedItem(id="b", type="sofa", x=5, y=5, rotation=90))
    for _ in range(120):
        a = PlacedItem(id="a", type=rng.choice(types), x=rng.randrange(0, 40) / 2, y=rng.randrange(0, 40) / 2,
                       rotation=rng.choice([0, 90, 180, 270]))
        b = PlacedItem(id="b", type=rng.choice(types), x=rng.randrange(0, 40) / 2, y=rng.randrange(0, 40) / 2,
                       rotation=rng.choice([0, 90, 180, 270]))
        add(a, b)
    return {"catalog": catalog_listing(), "cases": cases}


if __name__ == "__main__":
    OUT.write_text(json.dumps(build_cases(), indent=1) + "\n")
    print("wrote", OUT)
