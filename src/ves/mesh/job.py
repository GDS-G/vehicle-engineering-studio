"""Intermediate mesh job, the only file the Blender worker reads.

Everything in a job stays in the VES authoring frame: X forward, Y left, Z up, millimetres and
parent-local rigid transforms. The worker converts units and the glTF exporter converts axes.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from ves.assembly import (
    Bounds,
    Contract,
    Digest,
    Finite,
    Material,
    MaterialSlot,
    PartInstance,
    Revision,
    Slug,
)

SCHEMA = "ves.mesh-job.v1"
Index = Annotated[int, Field(ge=0, strict=True)]


class Tolerance(Contract):
    """Requested tessellation limits: absolute chordal distance and angle between facets."""

    chordal_mm: Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)] = 0.5
    angular_rad: Annotated[float, Field(gt=0, le=math.pi / 2, allow_inf_nan=False)] = 0.2


class JobPart(Contract):
    """Flat arrays: three values per vertex and per triangle, one slot index per triangle.

    bounds comes from the exact CAD surfaces, not from the mesh. A slot index of -1 means the part
    has no material slots. source_brep is the digest of the part's declared BREP artifact, or null
    when the shape was not loaded from it.
    """

    part_id: UUID
    revision: Revision
    slug: Slug
    material_slots: list[MaterialSlot]
    bounds: Bounds
    source_brep: Digest | None = None
    positions_mm: list[Finite]
    normals: list[Finite]
    triangles: list[Index]
    triangle_slots: list[Annotated[int, Field(ge=-1, strict=True)]]

    @model_validator(mode="after")
    def check_mesh(self):
        if not self.triangles or len(self.positions_mm) % 3 or len(self.triangles) % 3:
            raise ValueError(f"{self.slug} mesh is empty or has incomplete rows")
        if len(self.normals) != len(self.positions_mm):
            raise ValueError(f"{self.slug} needs one normal per vertex")
        n = self.normals
        lengths = (math.hypot(*n[i : i + 3]) for i in range(0, len(n), 3))
        if any(abs(length - 1) > 1e-4 for length in lengths):
            raise ValueError(f"{self.slug} normals must be unit vectors")
        if len(self.triangle_slots) * 3 != len(self.triangles):
            raise ValueError(f"{self.slug} needs one slot index per triangle")
        if max(self.triangles) >= len(self.positions_mm) // 3:
            raise ValueError(f"{self.slug} has a triangle index out of range")
        used = set(self.triangle_slots)
        allowed = set(range(len(self.material_slots))) or {-1}
        if not used <= allowed:
            raise ValueError(f"{self.slug} has a slot index out of range")
        return self


class MeshJob(Contract):
    schema_version: Literal["ves.mesh-job.v1"] = SCHEMA
    units: Literal["mm"] = "mm"
    frame: Literal["right-handed X-forward Y-left Z-up"] = "right-handed X-forward Y-left Z-up"
    tolerance: Tolerance
    materials: list[Material]
    parts: list[JobPart]
    instances: Annotated[list[PartInstance], Field(min_length=1)]

    @model_validator(mode="after")
    def check_references(self):
        parts = {(p.part_id, p.revision) for p in self.parts}
        materials = {m.material_id for m in self.materials}
        nodes = {i.instance_id for i in self.instances}
        if len(parts) != len(self.parts) or len(nodes) != len(self.instances):
            raise ValueError("Duplicate part revision or instance ID")
        for part in self.parts:
            for slot in part.material_slots:
                if slot.material_id is not None and slot.material_id not in materials:
                    raise ValueError(f"{part.slug} slot {slot.name} uses an unknown material")
        for item in self.instances:
            if (item.part_id, item.part_revision) not in parts:
                raise ValueError(f"{item.slug} has no mesh")
            if item.parent_id is not None and item.parent_id not in nodes:
                raise ValueError(f"{item.slug} has an unknown parent")
        return self


def write_job(job: MeshJob, path: Path) -> str:
    """Write the job once and return its SHA-256. The GLB carries this digest."""
    data = (job.model_dump_json() + "\n").encode()
    with path.open("xb") as stream:
        stream.write(data)
    return hashlib.sha256(data).hexdigest()
