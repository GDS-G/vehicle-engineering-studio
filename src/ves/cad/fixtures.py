"""Synthetic test recipes. Every dimension is invented for kernel tests.

These are not Kaito Lumi data, not measured parts and not approved references.
Run `python -m ves.cad.fixtures fixtures/cad` to rewrite the committed recipe files.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from ves.cad.recipe import Recipe

NOTE = "SYNTHETIC TEST VALUES. Invented for CAD kernel tests; not vehicle data or a reference."
H = math.sqrt(0.5)
Z_TO_Y = {"rotation_xyzw": (-H, 0.0, 0.0, H)}  # Local +Z becomes part +Y.
X_TO_Y_Z_TO_X = {"rotation_xyzw": (0.5, 0.5, 0.5, 0.5)}  # Local XYZ become part YZX.


def _id(name: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"ves:synthetic-cad:{name}"))


def _socket(part: str, name: str, role: str, mates_with: str, interface: str, **transform) -> dict:
    return {
        "socket_id": _id(f"{part}:{name}"),
        "name": name,
        "role": role,
        "interface_type": interface,
        "mates_with": [mates_with],
        "transform": transform,
        "position_tolerance_mm": 0.1,
        "angle_tolerance_rad": 0.01,
    }


def _recipe(slug: str, family: str, parameters: dict, steps: list, sockets: list) -> Recipe:
    return Recipe.model_validate(
        {
            "purpose": "synthetic_test",
            "part_id": _id(slug),
            "slug": slug,
            "family": family,
            "provenance": NOTE,
            "parameters": parameters,
            "steps": steps,
            "sockets": sockets,
        }
    )


def synthetic_box(length: float = 10.0, width: float = 20.0, height: float = 30.0) -> Recipe:
    profile = {"kind": "rectangle", "width": length, "height": width}
    return _recipe(
        "synthetic-box",
        "test-block",
        {"length_mm": length, "width_mm": width, "height_mm": height},
        [{"op": "extrude", "id": "box", "profile": profile, "distance": height}],
        [
            _socket(
                "synthetic-box", "top", "block-top", "block-base", "synthetic-face",
                translation_mm=(0.0, 0.0, height),
            )
        ],
    )  # fmt: skip


RIM = {
    "width_mm": 230.0,
    "flange_radius_mm": 246.0,
    "flange_width_mm": 8.0,
    "seat_radius_mm": 228.0,
    "drop_radius_mm": 205.0,
    "wall_mm": 6.0,
    "hub_radius_mm": 75.0,
    "hub_inboard_y_mm": 40.0,
    "hub_outboard_y_mm": 80.0,
    "bore_radius_mm": 33.0,
    "bore_chamfer_mm": 2.0,
    "bolt_count": 5,
    "bolt_circle_radius_mm": 56.0,
    "bolt_hole_radius_mm": 7.0,
    "spoke_count": 5,
    "spoke_start_x_mm": 60.0,
    "spoke_end_x_mm": 225.0,
}
SPOKE_ROOT = {"width": 44.0, "height": 30.0, "center": (0.0, 60.0)}  # Tangential, axial.
SPOKE_TIP = {"width": 36.0, "height": 20.0, "center": (0.0, 65.0)}


def barrel_points() -> list[tuple[float, float]]:
    """Closed (radius, axial Y) wall section with two flanges, bead seats and a drop center."""
    r = RIM
    half, lip = r["width_mm"] / 2, r["width_mm"] / 2 - r["flange_width_mm"]
    flange, seat, drop, wall = (
        r["flange_radius_mm"], r["seat_radius_mm"], r["drop_radius_mm"], r["wall_mm"],
    )  # fmt: skip
    outer = [
        (flange, -half), (flange, -lip), (seat, -lip), (seat, -60.0), (drop, -40.0),
        (drop, 10.0), (seat, 30.0), (seat, lip), (flange, lip), (flange, half),
    ]  # fmt: skip
    inner = [
        (seat - wall, half), (seat - wall, 32.0), (drop - wall, 12.0),
        (drop - wall, -42.0), (seat - wall, -62.0), (seat - wall, -half),
    ]  # fmt: skip
    return outer + inner


def synthetic_rim() -> Recipe:
    """Wheel axis on part Y through the origin. Outboard is +Y, as on a left-hand wheel."""
    r = RIM
    axis = {"direction": (0.0, 1.0, 0.0)}
    low, high = r["hub_inboard_y_mm"], r["hub_outboard_y_mm"]
    through = {"translation_mm": (0.0, low - 10, 0.0), **Z_TO_Y}
    bore, chamfer = r["bore_radius_mm"], r["bore_chamfer_mm"]
    # Local X maps to part Z and local Y to part Y on each spoke section, facing part -X.
    facing = {"rotation_xyzw": (0.0, -H, 0.0, H)}
    steps = [
        {
            "op": "revolve", "id": "barrel", "axis": axis,
            "profile": {"kind": "polygon", "points": barrel_points()},
        },
        {
            "op": "extrude", "id": "hub", "distance": high - low,
            "profile": {"kind": "circle", "radius": r["hub_radius_mm"]},
            "placement": {"translation_mm": (0.0, low, 0.0), **Z_TO_Y},
        },
        {
            "op": "loft", "id": "spoke", "ruled": True,
            "sections": [
                {
                    "profile": {"kind": "rectangle", **section},
                    "placement": {"translation_mm": (r[f"spoke_{end}_x_mm"], 0.0, 0.0), **facing},
                }
                for end, section in (("start", SPOKE_ROOT), ("end", SPOKE_TIP))
            ],
        },
        {
            "op": "polar_array", "id": "spokes", "target": "spoke", "axis": axis,
            "count": r["spoke_count"],
        },
        {"op": "union", "id": "body", "target": "hub", "tools": ["spokes", "barrel"]},
        {
            "op": "extrude", "id": "bore", "distance": high - low + 20, "placement": through,
            "profile": {"kind": "circle", "radius": bore},
        },
        {
            "op": "extrude", "id": "bolt-hole", "distance": high - low + 20,
            "profile": {
                "kind": "circle", "radius": r["bolt_hole_radius_mm"],
                "center": (r["bolt_circle_radius_mm"], 0.0),
            },
            "placement": through,
        },
        {
            "op": "polar_array", "id": "bolt-holes", "target": "bolt-hole", "axis": axis,
            "count": r["bolt_count"],
        },
        {"op": "cut", "id": "drilled", "target": "body", "tools": ["bore", "bolt-holes"]},
        {
            "op": "chamfer", "id": "rim", "target": "drilled", "size": chamfer,
            "edges": {
                "minimum_mm": (-bore, high, -bore), "maximum_mm": (bore, high, bore),
                "curve": "circle", "expected_count": 1,
            },
        },
    ]  # fmt: skip
    parameters = dict(RIM)
    for end, section in (("root", SPOKE_ROOT), ("tip", SPOKE_TIP)):
        parameters[f"spoke_{end}_width_mm"] = section["width"]
        parameters[f"spoke_{end}_depth_mm"] = section["height"]
        parameters[f"spoke_{end}_center_y_mm"] = section["center"][1]
    sockets = [
        _socket(
            "synthetic-rim", "hub-face", "rim-hub-face", "hub-rim-face", "synthetic-5x112",
            translation_mm=(0.0, low, 0.0),
        ),
        _socket("synthetic-rim", "tire-seat", "rim-tire-seat", "tire-bead", "synthetic-bead"),
    ]  # fmt: skip
    return _recipe("synthetic-rim", "test-rim", parameters, steps, sockets)


LOFT_SECTIONS = [  # x, center y, center z, y radius, z radius
    (0.0, 0.0, 40.0, 60.0, 25.0),
    (150.0, 20.0, 70.0, 90.0, 45.0),
    (300.0, 0.0, 50.0, 50.0, 30.0),
]


def synthetic_loft() -> Recipe:
    """Smooth loft through three offset ellipses, so both its spine and its skin curve."""
    steps = [
        {
            "op": "loft",
            "id": "pod",
            "sections": [
                {
                    "profile": {"kind": "ellipse", "x_radius": a, "y_radius": b, "center": (y, z)},
                    "placement": {"translation_mm": (x, 0.0, 0.0), **X_TO_Y_Z_TO_X},
                }
                for x, y, z, a, b in LOFT_SECTIONS
            ],
        }
    ]
    names = ("x-mm", "center-y-mm", "center-z-mm", "y-radius-mm", "z-radius-mm")
    parameters = {
        f"section-{index}-{name}": value
        for index, row in enumerate(LOFT_SECTIONS)
        for name, value in zip(names, row, strict=True)
    }
    sockets = [
        _socket("synthetic-loft", "base", "pod-base", "pod-mount", "synthetic-face"),
    ]
    return _recipe("synthetic-loft", "test-loft", parameters, steps, sockets)


FIXTURES = {"box": synthetic_box, "rim": synthetic_rim, "loft": synthetic_loft}


def fixture_text(name: str) -> str:
    return json.dumps(FIXTURES[name]().model_dump(mode="json"), indent=2) + "\n"


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for key in FIXTURES:
        (folder / f"{key}.json").write_text(fixture_text(key), encoding="utf-8", newline="\n")
