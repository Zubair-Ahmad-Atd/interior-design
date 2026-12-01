"""Furniture catalog and placed items (Phase 3). All sizes are in feet."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel
from shapely.affinity import rotate, translate
from shapely.geometry import Polygon, box


@dataclass(frozen=True)
class Furniture:
    label: str      # name shown in messages and the legend
    width: float    # size along x when rotation is 0
    depth: float    # size along y when rotation is 0


# Starting values: adjust them to your real furniture.
# Each size is the WHOLE footprint of the item, so a manager cabin already
# includes its chair area and the checker never measures desk-to-chair gaps.
CATALOG: dict[str, Furniture] = {
    "team_desk": Furniture("Team desk", 4.5, 2.5),
    "manager_cabin": Furniture("Manager cabin", 10, 8),
    "reception_desk": Furniture("Reception desk", 6, 2),
    "meeting_table": Furniture("Meeting table", 8, 4),
    "sofa": Furniture("Sofa", 6, 3),
}

ItemType = Literal["team_desk", "manager_cabin", "reception_desk", "meeting_table", "sofa"]


class PlacedItem(BaseModel):
    id: str                                  # unique name, e.g. "desk1"
    type: ItemType
    x: float                                 # centre of the item
    y: float
    rotation: Literal[0, 90, 180, 270] = 0   # degrees


def describe(item: PlacedItem) -> str:
    """How messages name an item: desk1 (Team desk)."""
    return f"{item.id} ({CATALOG[item.type].label})"


def footprint(item: PlacedItem) -> Polygon:
    """The floor area the item covers: box, then rotate, then move."""
    size = CATALOG[item.type]
    shape = box(-size.width / 2, -size.depth / 2, size.width / 2, size.depth / 2)
    shape = rotate(shape, item.rotation, origin=(0, 0))
    return translate(shape, item.x, item.y)


def catalog_listing() -> list[dict]:
    """Every item type with its size in feet. The form, the editor and the 3D view all read this."""
    return [
        {"type": kind, "label": f.label, "width_ft": f.width, "depth_ft": f.depth,
         "area_sqft": round(f.width * f.depth, 2)}
        for kind, f in CATALOG.items()
    ]
