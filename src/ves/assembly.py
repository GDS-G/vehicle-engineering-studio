"""Versioned part, socket, joint, material and assembly contracts (schema 1.1).

Authoring frame: right-handed X-forward, Y-left, Z-up, millimetres, kilograms, radians.
Transforms are rigid and parent-local. A transform maps child coordinates to the parent frame:
p_parent = R(rotation_xyzw) * p_child + translation_mm. Scale is never stored.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Finite = Annotated[float, Field(allow_inf_nan=False)]
Coordinate = Annotated[float, Field(ge=-1_000_000, le=1_000_000, allow_inf_nan=False)]
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:[-_.][a-z0-9]+)*$", max_length=96)]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
Reason = Annotated[str, Field(min_length=1, max_length=500)]
ParameterText = Annotated[StrictStr, Field(max_length=500)]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Vec3 = tuple[Coordinate, Coordinate, Coordinate]
Quaternion = tuple[Finite, Finite, Finite, Finite]
Revision = Annotated[int, Field(ge=1, strict=True)]


def _unique(values, label: str):
    seen = set()
    for value in values:
        if value in seen:
            raise ValueError(f"Duplicate {label}: {value}")
        seen.add(value)


class Transform(Contract):
    translation_mm: Vec3 = (0.0, 0.0, 0.0)
    rotation_xyzw: Quaternion = (0.0, 0.0, 0.0, 1.0)

    @model_validator(mode="after")
    def check_unit(self):
        if not math.isclose(math.hypot(*self.rotation_xyzw), 1.0, abs_tol=1e-6):
            raise ValueError("rotation_xyzw must be a unit quaternion")
        return self


class Material(Contract):
    """Metallic-roughness definition. Colours are linear, not sRGB."""

    material_id: UUID
    slug: Slug
    base_color_rgba: tuple[Unit, Unit, Unit, Unit]
    metallic: Unit = 0.0
    roughness: Unit = 0.5
    transmission: Unit = 0.0
    emissive_rgb: tuple[Unit, Unit, Unit] = (0.0, 0.0, 0.0)


class MaterialSlot(Contract):
    name: Slug
    material_id: UUID | None = None


class Socket(Contract):
    """Part-local mounting datum. A mated pair is coincident with identical orientation."""

    socket_id: UUID
    name: Slug
    role: Slug
    interface_type: Slug
    mates_with: Annotated[list[Slug], Field(min_length=1, max_length=16)]
    transform: Transform
    position_tolerance_mm: Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]
    angle_tolerance_rad: Annotated[float, Field(gt=0, le=math.pi, allow_inf_nan=False)]


class SourceArtifact(Contract):
    role: Literal["step", "brep", "mesh_source", "runtime_mesh", "reference", "report"]
    artifact_id: Digest


class Bounds(Contract):
    minimum_mm: Vec3
    maximum_mm: Vec3

    @model_validator(mode="after")
    def check_order(self):
        if any(a > b for a, b in zip(self.minimum_mm, self.maximum_mm, strict=True)):
            raise ValueError("Bounds minimum cannot exceed maximum")
        return self


class PartDefinition(Contract):
    part_id: UUID
    revision: Revision
    slug: Slug
    family: Slug
    generator: Slug
    generator_version: Annotated[str, Field(min_length=1, max_length=64)]
    parameters: Annotated[
        dict[Slug, StrictBool | StrictInt | Finite | ParameterText | None], Field(max_length=256)
    ] = Field(default_factory=dict)
    geometry_kind: Literal["cad", "mesh_native"]
    artifacts: Annotated[list[SourceArtifact], Field(max_length=32)] = Field(default_factory=list)
    bounds: Bounds | None = None
    mass_kg: Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)] | None = None
    unknown_reasons: dict[str, Reason] = Field(default_factory=dict)
    material_slots: Annotated[list[MaterialSlot], Field(max_length=64)] = Field(
        default_factory=list
    )
    sockets: Annotated[list[Socket], Field(max_length=256)] = Field(default_factory=list)
    provenance: Text

    @model_validator(mode="after")
    def check_part(self):
        _unique((s.socket_id for s in self.sockets), "socket ID")
        _unique((s.name for s in self.sockets), "socket name")
        _unique((s.name for s in self.material_slots), "material slot")
        missing = [name for name in ("bounds", "mass_kg") if getattr(self, name) is None]
        missing += [f"parameters.{k}" for k, v in self.parameters.items() if v is None]
        for name in missing:
            if not self.unknown_reasons.get(name):
                raise ValueError(f"{name} needs an explicit unknown reason")
        stale = set(self.unknown_reasons) - set(missing)
        if stale:
            raise ValueError(f"Unknown reason given for a known or absent field: {sorted(stale)}")
        return self


class PartInstance(Contract):
    """transform is the rest pose in the parent instance frame, or the vehicle frame at root."""

    instance_id: UUID
    slug: Slug
    part_id: UUID
    part_revision: Revision
    parent_id: UUID | None = None
    transform: Transform
    visible: StrictBool = True
    collision_role: Literal["none", "static", "dynamic", "trigger"] = "none"


class Joint(Contract):
    """Motion of child relative to its parent. Units: rad for revolute, mm for prismatic."""

    joint_id: UUID
    slug: Slug
    kind: Literal["fixed", "revolute", "prismatic"]
    child_instance_id: UUID
    origin_mm: Vec3 = (0.0, 0.0, 0.0)
    axis: tuple[Finite, Finite, Finite] | None = None
    minimum: Finite | None = None
    maximum: Finite | None = None
    rest: Finite | None = None
    drive_channel: Slug | None = None

    @model_validator(mode="after")
    def check_motion(self):
        motion = (self.axis, self.minimum, self.maximum, self.rest)
        if self.kind == "fixed":
            if any(v is not None for v in (*motion, self.drive_channel)):
                raise ValueError("A fixed joint has no axis, limits or drive channel")
            return self
        if any(v is None for v in motion):
            raise ValueError(f"A {self.kind} joint needs axis, minimum, maximum and rest")
        if not math.isclose(math.hypot(*self.axis), 1.0, abs_tol=1e-6):
            raise ValueError("Joint axis must be a unit vector")
        if not self.minimum <= self.rest <= self.maximum or self.minimum == self.maximum:
            raise ValueError("Joint limits must satisfy minimum <= rest <= maximum with travel")
        return self


class SocketRef(Contract):
    instance_id: UUID
    socket_id: UUID


class Mate(Contract):
    mate_id: UUID
    a: SocketRef
    b: SocketRef


class Assembly(Contract):
    materials: Annotated[list[Material], Field(max_length=1024)] = Field(default_factory=list)
    parts: Annotated[list[PartDefinition], Field(max_length=4096)] = Field(default_factory=list)
    instances: Annotated[list[PartInstance], Field(max_length=4096)] = Field(default_factory=list)
    joints: Annotated[list[Joint], Field(max_length=4096)] = Field(default_factory=list)
    mates: Annotated[list[Mate], Field(max_length=8192)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_references(self):
        _unique((m.material_id for m in self.materials), "material ID")
        _unique((m.slug for m in self.materials), "material slug")
        _unique(((p.part_id, p.revision) for p in self.parts), "part revision")
        _unique((i.instance_id for i in self.instances), "instance ID")
        _unique((i.slug for i in self.instances), "instance slug")
        _unique((j.joint_id for j in self.joints), "joint ID")
        _unique((j.slug for j in self.joints), "joint slug")
        _unique((j.child_instance_id for j in self.joints), "joint for instance")
        _unique((m.mate_id for m in self.mates), "mate ID")
        materials = {m.material_id for m in self.materials}
        parts = {(p.part_id, p.revision): p for p in self.parts}
        instances = {i.instance_id: i for i in self.instances}
        for part in self.parts:
            for slot in part.material_slots:
                if slot.material_id is not None and slot.material_id not in materials:
                    raise ValueError(f"{part.slug} slot {slot.name} uses an unknown material")
        for item in self.instances:
            if (item.part_id, item.part_revision) not in parts:
                raise ValueError(f"{item.slug} uses an unknown part revision")
            if item.parent_id is not None and item.parent_id not in instances:
                raise ValueError(f"{item.slug} has an unknown parent")
        settled: set[UUID] = set()
        for item in self.instances:
            path, current = set(), item.instance_id
            while current is not None and current not in settled:
                if current in path:
                    raise ValueError(f"Transform tree contains a cycle at {item.slug}")
                path.add(current)
                current = instances[current].parent_id
            settled |= path
        for joint in self.joints:
            child = instances.get(joint.child_instance_id)
            if child is None:
                raise ValueError(f"{joint.slug} moves an unknown instance")
            if child.parent_id is None:
                raise ValueError(f"{joint.slug} child needs a parent instance")
        used = set()
        for mate in self.mates:
            sockets = []
            for ref in (mate.a, mate.b):
                item = instances.get(ref.instance_id)
                if item is None:
                    raise ValueError("Mate uses an unknown instance")
                part = parts[item.part_id, item.part_revision]
                socket = next((s for s in part.sockets if s.socket_id == ref.socket_id), None)
                if socket is None:
                    raise ValueError(f"Mate uses a socket that {item.slug} does not have")
                if (ref.instance_id, ref.socket_id) in used:
                    raise ValueError(f"Socket {socket.name} on {item.slug} is already mated")
                used.add((ref.instance_id, ref.socket_id))
                sockets.append(socket)
            if mate.a.instance_id == mate.b.instance_id:
                raise ValueError("An instance cannot mate with itself")
            a, b = sockets
            if a.interface_type != b.interface_type:
                raise ValueError(f"Sockets {a.name} and {b.name} have different interfaces")
            if b.role not in a.mates_with or a.role not in b.mates_with:
                raise ValueError(f"Sockets {a.name} and {b.name} have incompatible roles")
        return self


class InstanceRef(Contract):
    instance_id: UUID


class JointRef(Contract):
    joint_id: UUID


class MateRef(Contract):
    mate_id: UUID


class Finding(Contract):
    """part_revision is set when subject_ids names a part and only that revision is concerned."""

    rule: Slug
    severity: Literal["error", "warning"]
    subject_ids: list[UUID]
    part_revision: Revision | None = None
    message: str
    measured: float | None = None
    allowed: float | None = None
    units: Literal["mm", "rad"] | None = None


class Pose(Contract):
    """A computed transform. Only stored input is held to the Coordinate range."""

    translation_mm: tuple[Finite, Finite, Finite]
    rotation_xyzw: Quaternion


def rotate(q: Quaternion, v: Vec3) -> tuple[float, float, float]:
    x, y, z, w = q
    # Dividing by the squared norm stops an almost-unit quaternion from scaling the result.
    s = 2 / (x * x + y * y + z * z + w * w)
    # t = s * cross(q.xyz, v); v' = v + w * t + cross(q.xyz, t)
    tx, ty, tz = s * (y * v[2] - z * v[1]), s * (z * v[0] - x * v[2]), s * (x * v[1] - y * v[0])
    return (
        v[0] + w * tx + y * tz - z * ty,
        v[1] + w * ty + z * tx - x * tz,
        v[2] + w * tz + x * ty - y * tx,
    )


def multiply(a: Quaternion, b: Quaternion) -> tuple[float, float, float, float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def compose(outer: Transform | Pose, inner: Transform | Pose) -> Pose:
    """Return the transform that applies inner first, then outer."""
    moved = rotate(outer.rotation_xyzw, inner.translation_mm)
    q = multiply(outer.rotation_xyzw, inner.rotation_xyzw)
    norm = math.hypot(*q)  # Stops unit drift building up through deep hierarchies.
    return Pose(
        translation_mm=tuple(a + b for a, b in zip(outer.translation_mm, moved, strict=True)),
        rotation_xyzw=tuple(c / norm for c in q),
    )


def world_transforms(assembly: Assembly) -> dict[UUID, Transform | Pose]:
    """Rest-pose transform of every instance in the vehicle frame."""
    instances = {i.instance_id: i for i in assembly.instances}
    world: dict[UUID, Transform | Pose] = {}
    for item in assembly.instances:
        chain, current = [], item
        while current is not None and current.instance_id not in world:
            chain.append(current)
            current = instances.get(current.parent_id)
        for node in reversed(chain):
            parent = world.get(node.parent_id)
            world[node.instance_id] = compose(parent, node.transform) if parent else node.transform
    return world


def inspect_assembly(assembly: Assembly) -> list[Finding]:
    """Rest-pose socket fit. Does not check solids, clearance or motion sweeps."""
    world = world_transforms(assembly)
    parts = {(p.part_id, p.revision): p for p in assembly.parts}
    instances = {i.instance_id: i for i in assembly.instances}
    findings = []
    mated = set()
    for mate in assembly.mates:
        placed, sockets = [], []
        for ref in (mate.a, mate.b):
            item = instances[ref.instance_id]
            part = parts[item.part_id, item.part_revision]
            socket = next(s for s in part.sockets if s.socket_id == ref.socket_id)
            placed.append(compose(world[ref.instance_id], socket.transform))
            sockets.append(socket)
            mated.add((ref.instance_id, ref.socket_id))
        a, b = placed
        names = f"{sockets[0].name} / {sockets[1].name}"
        subjects = [mate.mate_id, mate.a.instance_id, mate.b.instance_id]
        distance = math.dist(a.translation_mm, b.translation_mm)
        allowed = min(s.position_tolerance_mm for s in sockets)
        if distance > allowed:
            findings.append(
                Finding(
                    rule="socket-position",
                    severity="error",
                    subject_ids=subjects,
                    message=f"{names} are apart at rest",
                    measured=distance,
                    allowed=allowed,
                    units="mm",
                )
            )
        qa, qb = a.rotation_xyzw, b.rotation_xyzw
        # atan2 stays accurate near zero, where acos of the dot product loses precision.
        relative = multiply((-qa[0], -qa[1], -qa[2], qa[3]), qb)
        angle = 2 * math.atan2(math.hypot(*relative[:3]), abs(relative[3]))
        allowed = min(s.angle_tolerance_rad for s in sockets)
        if angle > allowed:
            findings.append(
                Finding(
                    rule="socket-angle",
                    severity="error",
                    subject_ids=subjects,
                    message=f"{names} are misaligned at rest",
                    measured=angle,
                    allowed=allowed,
                    units="rad",
                )
            )
    for item in assembly.instances:
        for socket in parts[item.part_id, item.part_revision].sockets:
            if (item.instance_id, socket.socket_id) not in mated:
                findings.append(
                    Finding(
                        rule="socket-open",
                        severity="warning",
                        subject_ids=[item.instance_id, socket.socket_id],
                        message=f"{socket.name} on {item.slug} is not mated",
                    )
                )
    return findings
