from typing import get_args

import pytest
from pydantic import ValidationError

from interior_agent.catalog import CATALOG, ItemType, PlacedItem, describe, footprint


def test_every_catalog_entry_is_a_valid_item_type():
    assert set(CATALOG) == set(get_args(ItemType))


@pytest.mark.parametrize("kind, width, depth", [
    ("team_desk", 4.5, 2.5),
    ("manager_cabin", 10, 8),
    ("reception_desk", 6, 2),
    ("meeting_table", 8, 4),
    ("sofa", 6, 3),
])
def test_catalog_sizes(kind, width, depth):
    assert CATALOG[kind].width == width
    assert CATALOG[kind].depth == depth


def test_footprint_is_centred_on_x_y():
    item = PlacedItem(id="desk1", type="team_desk", x=10, y=20)
    minx, miny, maxx, maxy = footprint(item).bounds
    assert (minx, miny, maxx, maxy) == pytest.approx((7.75, 18.75, 12.25, 21.25))


def test_footprint_area_matches_catalog():
    item = PlacedItem(id="s1", type="sofa", x=0, y=0)
    assert footprint(item).area == pytest.approx(18)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_rotation_swaps_width_and_depth_at_90_and_270(rotation):
    item = PlacedItem(id="s1", type="sofa", x=5, y=5, rotation=rotation)
    minx, miny, maxx, maxy = footprint(item).bounds
    width, depth = maxx - minx, maxy - miny
    expected = (6, 3) if rotation in (0, 180) else (3, 6)
    assert (width, depth) == pytest.approx(expected)
    assert footprint(item).centroid.x == pytest.approx(5)
    assert footprint(item).centroid.y == pytest.approx(5)


def test_rotation_must_be_a_right_angle():
    with pytest.raises(ValidationError):
        PlacedItem(id="s1", type="sofa", x=0, y=0, rotation=45)


def test_unknown_type_is_rejected():
    with pytest.raises(ValidationError):
        PlacedItem(id="x1", type="piano", x=0, y=0)


def test_describe_names_id_and_type():
    assert describe(PlacedItem(id="desk1", type="team_desk", x=0, y=0)) == "desk1 (Team desk)"


# ---------- Phase 1: the listing every screen reads ----------

def test_listing_has_every_item_type_with_its_size_in_feet():
    from interior_agent.catalog import catalog_listing
    listing = catalog_listing()
    assert [row["type"] for row in listing] == list(CATALOG)
    sofa = next(row for row in listing if row["type"] == "sofa")
    assert sofa == {"type": "sofa", "label": "Sofa", "width_ft": 6, "depth_ft": 3, "area_sqft": 18}


def test_every_item_the_requirements_can_ask_for_is_in_the_catalog():
    from interior_agent.requirements import Requirements, required_counts
    assert set(required_counts(Requirements())) <= set(CATALOG)


def test_form_rows_match_the_requirements_fields_exactly():
    from interior_agent.requirements import Requirements, requirement_fields
    rows = requirement_fields()
    assert [r["key"] for r in rows] == list(Requirements.model_fields)
    assert all(r["item"] in CATALOG for r in rows)
    assert {r["kind"] for r in rows} == {"count", "toggle"}


def test_requirements_reject_negative_and_silly_numbers():
    from interior_agent.requirements import MAX_COUNT, Requirements
    with pytest.raises(ValidationError):
        Requirements(staff=-1)
    with pytest.raises(ValidationError):
        Requirements(meeting_seats=MAX_COUNT + 1)
    assert Requirements(staff=MAX_COUNT).staff == MAX_COUNT
