"""Tessellate CAD shapes. Needs the optional CAD extra, imported on use."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID

from ves.assembly import Assembly, Bounds, PartDefinition
from ves.mesh.job import JobPart, MeshJob, Tolerance


@dataclass(frozen=True)
class PartShape:
    """A build123d shape in its part frame.

    face_slots names one material slot per face, in shape.faces() order. It is required when the
    part has more than one slot. load_brep sets brep_sha256. Leave it unset for any other shape, and
    the report will list the part as not verified.
    """

    shape: Any
    face_slots: Sequence[str] | None = None
    brep_sha256: str | None = None


def _declared_breps(part: PartDefinition) -> set[str]:
    return {a.artifact_id for a in part.artifacts if a.role == "brep"}


def load_brep(
    part: PartDefinition, path: Path, face_slots: Sequence[str] | None = None
) -> PartShape:
    """Load a part's BREP file, but only if it is the artifact that the part declares."""
    from build123d import import_brep

    declared = _declared_breps(part)
    if not declared:
        raise ValueError(f"{part.slug} declares no BREP artifact")

    data = path.read_bytes()  # Read once, so the bytes checked are the bytes loaded.
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    if digest not in declared:
        raise ValueError(f"{path.name} does not match the BREP artifact of {part.slug}")
    return PartShape(import_brep(BytesIO(data)), face_slots, digest)


def exact_bounds(shape) -> Bounds:
    """Bounds of the CAD surfaces themselves, without stored triangles or shape tolerance."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    if box.IsVoid():
        raise ValueError("Shape has no bounds")
    low, high = box.CornerMin(), box.CornerMax()
    gap = box.GetGap()  # CornerMin and CornerMax include it.
    return Bounds(
        minimum_mm=(low.X() + gap, low.Y() + gap, low.Z() + gap),
        maximum_mm=(high.X() - gap, high.Y() - gap, high.Z() - gap),
    )


def _slot_indices(part: PartDefinition, source: PartShape, faces: int) -> list[int]:
    names = [slot.name for slot in part.material_slots]
    if source.face_slots is None:
        if len(names) > 1:
            raise ValueError(f"{part.slug} has several material slots and needs face_slots")
        return [0 if names else -1] * faces
    if len(source.face_slots) != faces:
        raise ValueError(f"{part.slug} has {faces} faces but {len(source.face_slots)} face_slots")
    unknown = set(source.face_slots) - set(names)
    if unknown:
        raise ValueError(f"{part.slug} has no material slot named {sorted(unknown)}")
    return [names.index(name) for name in source.face_slots]


def tessellate(part: PartDefinition, source: PartShape, tolerance: Tolerance) -> JobPart:
    from build123d.topology import Shape
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.StdPrs import StdPrs_ToolTriangulatedShape
    from OCP.TopAbs import TopAbs_Orientation
    from OCP.TopLoc import TopLoc_Location

    if source.brep_sha256 is not None and source.brep_sha256 not in _declared_breps(part):
        raise ValueError(f"The shape does not match the BREP artifact of {part.slug}")
    # A copy without its mesh: triangles cached at another tolerance are never reused, and the
    # caller's shape is not changed.
    shape = Shape.cast(BRepBuilderAPI_Copy(source.shape.wrapped, True, False).Shape())
    faces = shape.faces()
    if not faces:
        raise ValueError(f"{part.slug} has no faces")
    slots = _slot_indices(part, source, len(faces))
    BRepMesh_IncrementalMesh(
        shape.wrapped, tolerance.chordal_mm, False, tolerance.angular_rad, False
    )
    positions, normals, triangles, triangle_slots = [], [], [], []
    for face, slot in zip(faces, slots, strict=True):
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face.wrapped, location)
        if mesh is None:
            raise ValueError(f"{part.slug} has a face that could not be tessellated")
        StdPrs_ToolTriangulatedShape.ComputeNormals_s(face.wrapped, mesh)
        move = location.Transformation()
        if move.IsNegative():
            raise ValueError(f"{part.slug} has a mirrored face location")
        reverse = face.wrapped.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
        sign = -1.0 if reverse else 1.0
        base = len(positions) // 3
        points = []
        for index in range(1, mesh.NbNodes() + 1):
            point = mesh.Node(index).Transformed(move)
            normal = mesh.Normal(index).Transformed(move)
            points.append((round(point.X(), 6), round(point.Y(), 6), round(point.Z(), 6)))
            positions.extend(points[-1])
            normals.extend(round(sign * v, 7) for v in (normal.X(), normal.Y(), normal.Z()))
        for index in range(1, mesh.NbTriangles() + 1):
            a, b, c = (i - 1 for i in mesh.Triangle(index).Get())
            if len({points[a], points[b], points[c]}) < 3:
                continue  # Collapsed at a pole or seam, so it covers no area.
            if reverse:
                b, c = c, b
            triangles.extend((base + a, base + b, base + c))
            triangle_slots.append(slot)
    return JobPart(
        part_id=part.part_id,
        revision=part.revision,
        slug=part.slug,
        material_slots=part.material_slots,
        bounds=exact_bounds(source.shape),
        source_brep=source.brep_sha256,
        positions_mm=positions,
        normals=normals,
        triangles=triangles,
        triangle_slots=triangle_slots,
    )


def build_job(
    assembly: Assembly,
    shapes: Mapping[tuple[UUID, int], PartShape],
    tolerance: Tolerance | None = None,
) -> MeshJob:
    """Tessellate each part revision in use once. Instances of it share the mesh."""
    tolerance = tolerance or Tolerance()
    used = {(i.part_id, i.part_revision) for i in assembly.instances}
    parts = []
    for part in assembly.parts:
        key = (part.part_id, part.revision)
        if key not in used:
            continue
        if key not in shapes:
            raise ValueError(f"No CAD shape supplied for {part.slug} revision {part.revision}")
        parts.append(tessellate(part, shapes[key], tolerance))
    return MeshJob(
        tolerance=tolerance,
        materials=assembly.materials,
        parts=parts,
        instances=assembly.instances,
    )
