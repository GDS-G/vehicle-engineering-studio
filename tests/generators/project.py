"""An invented studio project: a specification and outlines in the project frame."""

import json
from pathlib import Path
from uuid import UUID, uuid5

from ves.contracts import VehicleSpec
from ves.generators.curves import corners
from ves.outline import Outline

SPACE = UUID("8f0c1c5a-6f0e-4d38-9c0b-0f8f3d1b7a11")
FIXTURE = Path(__file__).parents[2] / "fixtures/generators/invented-traced-sedan.json"


def specification(**changes) -> VehicleSpec:
    """A copy with other values. Tyre sizes can be set before the contract has them."""
    data = {
        "vehicle_id": str(uuid5(SPACE, "vehicle")),
        "name": "Invented car",
        "length_mm": 4780,
        "width_mm": 1810,
        "height_mm": 1440,
        "wheelbase_mm": 2790,
        "front_overhang_mm": 930,
        "rear_overhang_mm": 1060,
        "track_mm": 1580,
        "construction": "unibody",
        "body_type": "three_box",
        "unknown_reasons": {"rim_diameter_in": "Not chosen"},
        "provenance": "Invented for tests",
    } | changes
    known = {k: v for k, v in data.items() if k in VehicleSpec.model_fields}
    spec = VehicleSpec.model_validate(known)
    return spec.model_copy(update={k: v for k, v in data.items() if k not in known})


def project_outlines(blueprint: dict | None = None) -> list[Outline]:
    data = blueprint or json.loads(FIXTURE.read_text("utf-8"))
    ahead, found = data["dimensions"]["wheelbase"]["value"] / 2, []
    for name, line in data["outlines"].items():
        points = [tuple(p) for p in line["points"]]
        if line["closed"] and points[0] == points[-1]:
            points.pop()
        if line["view"] in ("side", "plan"):
            points = [(a + ahead, b) for a, b in points]
        found.append(
            Outline(
                outline_id=uuid5(SPACE, name),
                slug=name,
                view=line["view"],
                use=line["use"],
                closed=line["closed"],
                x=None if line.get("x") is None else line["x"] + ahead,
                points=points,
                corners=corners(points, line["closed"]),
                provenance="Invented for tests",
            )
        )
    return found
