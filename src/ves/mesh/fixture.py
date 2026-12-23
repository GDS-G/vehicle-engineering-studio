"""Synthetic assembly for qualifying the bridge. It is not a vehicle and uses no references.

Every part is asymmetric and each nested instance turns about a different axis, so a swapped axis,
a mirrored mesh or a reversed transform order moves something by many millimetres.
"""

from __future__ import annotations

import math
from uuid import UUID, uuid5

from ves.assembly import (
    Assembly,
    Material,
    MaterialSlot,
    PartDefinition,
    PartInstance,
    Transform,
)

_NAMESPACE = UUID("6d1f5f0e-7a40-4a4e-9a55-0c7f3f2d9b11")
_LONG = "synthetic-hub-with-a-name-longer-than-the-sixty-three-bytes-blender-keeps"


def _id(name: str) -> UUID:
    return uuid5(_NAMESPACE, name)


def _turn(axis, degrees: float) -> tuple[float, float, float, float]:
    length, half = math.hypot(*axis), math.radians(degrees) / 2
    x, y, z = (v / length * math.sin(half) for v in axis)
    return x, y, z, math.cos(half)


def synthetic_assembly() -> Assembly:
    def part(name, slots):
        return PartDefinition(
            part_id=_id(name),
            revision=1,
            slug=name,
            family="synthetic",
            generator="ves.mesh.fixture",
            generator_version="1",
            geometry_kind="cad",
            unknown_reasons={"bounds": "Measured from CAD", "mass_kg": "Synthetic"},
            material_slots=slots,
            provenance="Synthetic bridge fixture",
        )

    def material(name, colour, **values):
        return Material(material_id=_id(name), slug=name, base_color_rgba=colour, **values)

    def slot(name, target=None):
        return MaterialSlot(name=name, material_id=_id(target) if target else None)

    def place(name, source, parent, translation, axis, degrees, **values):
        return PartInstance(
            instance_id=_id("instance-" + name),
            slug=name,
            part_id=_id(source),
            part_revision=1,
            parent_id=_id("instance-" + parent) if parent else None,
            transform=Transform(translation_mm=translation, rotation_xyzw=_turn(axis, degrees)),
            **values,
        )

    return Assembly(
        materials=[
            material("metal", (0.6, 0.62, 0.65, 1.0), metallic=1.0, roughness=0.3),
            material("rubber", (0.02, 0.02, 0.02, 1.0), roughness=0.9),
            material("glass", (0.7, 0.8, 0.9, 0.25), roughness=0.05, transmission=0.8),
            material("lamp", (0.8, 0.1, 0.1, 1.0), emissive_rgb=(1.0, 0.2, 0.0)),
        ],
        parts=[
            part("bracket", [slot("body", "metal"), slot("unassigned")]),
            part("arm", [slot("pane", "glass")]),
            part("hub", [slot("rim", "metal"), slot("tread", "rubber"), slot("lamp", "lamp")]),
        ],
        # Children come first, so the bridge cannot depend on list order.
        instances=[
            place(_LONG, "hub", "arm", (260, 15, 40), (1, 2, -1), 70, collision_role="dynamic"),
            place("arm", "arm", "bracket", (410, -120, 95), (0, 0, 1), 35),
            place("bracket", "bracket", None, (1200, -650, 310), (1, 1, 0), 25),
            place("spare-hub", "hub", "bracket", (30, 180, 60), (0, 1, 0), -90, visible=False),
        ],
    )


def synthetic_shapes() -> dict:
    from build123d import Align, Box, Cylinder, Pos, Sphere

    from ves.mesh.tessellate import PartShape

    corner = (Align.MIN, Align.MIN, Align.MIN)
    base = (Align.CENTER, Align.CENTER, Align.MIN)
    bracket = Box(400, 200, 40, align=corner) + Pos(0, 0, 40) * Box(60, 90, 160, align=corner)
    arm = (
        Pos(-20, -15, 0) * Box(300, 30, 50, align=corner)
        + Pos(260, 15, 25) * Sphere(22)
        - Pos(60, 0, -1) * Cylinder(9, 60, align=base)
    )
    hub = Cylinder(90, 55, align=base) + Pos(50, 20, 55) * Cylinder(14, 25, align=base)

    def names(shape, choose):
        return [choose(face) for face in shape.faces()]

    return {
        (_id("bracket"), 1): PartShape(
            bracket, names(bracket, lambda f: "unassigned" if f.center().Z > 199 else "body")
        ),
        (_id("arm"), 1): PartShape(arm),
        (_id("hub"), 1): PartShape(
            hub,
            names(
                hub,
                lambda f: (
                    "lamp"
                    if f.center().Z > 79
                    else "tread"
                    if f.area > 25_000 and f.geom_type.name == "CYLINDER"
                    else "rim"
                ),
            ),
        ),
    }
