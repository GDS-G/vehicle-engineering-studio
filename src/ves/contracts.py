"""Public v1 contracts. Unknown physical dimensions remain explicit planning unknowns."""

from __future__ import annotations

import json
import math
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field, model_validator

from ves.assembly import (
    Assembly,
    Contract,
    Digest,
    Finding,
    InstanceRef,
    Joint,
    JointRef,
    Mate,
    MateRef,
    Material,
    PartDefinition,
    PartInstance,
    Slug,
    _unique,
)
from ves.graph import GenerationGraph, GraphNode, GraphStatus, NodeRef
from ves.outline import Outline

# Newest supported version. Requests that omit a version still mean 1.0, so old retries replay.
SCHEMA_VERSION = "1.3"
SchemaVersion = Literal["1.0", "1.1", "1.2", "1.3"]
# Fits the largest valid part, even indented and ASCII-escaped. REST and the CLI share it.
MAX_REQUEST_BYTES = 4 * 1024 * 1024
# Each revision stores every outline.
MAX_OUTLINES = 128
MAX_OUTLINE_POINTS = 32_000
PositiveMM = Annotated[float, Field(gt=0, le=100_000, allow_inf_nan=False)]
Label = Annotated[str, Field(min_length=1, max_length=160)]


class CreateProject(Contract):
    name: Label
    creation_key: Annotated[str, Field(min_length=1, max_length=128)]


class VehicleSpec(Contract):
    vehicle_id: UUID
    vehicle_class: Literal["passenger_car"] = "passenger_car"
    name: Label
    length_mm: PositiveMM | None = None
    width_mm: PositiveMM | None = None
    height_mm: PositiveMM | None = None
    wheelbase_mm: PositiveMM | None = None
    front_overhang_mm: PositiveMM | None = None
    rear_overhang_mm: PositiveMM | None = None
    track_mm: PositiveMM | None = None
    rim_diameter_in: Annotated[float, Field(gt=0, le=40, allow_inf_nan=False)] | None = None
    unknown_reasons: dict[str, Annotated[str, Field(min_length=1, max_length=500)]]
    provenance: Annotated[str, Field(min_length=1, max_length=2000)]

    @model_validator(mode="after")
    def check_dimensions(self):
        dimensions = (
            "length_mm",
            "width_mm",
            "height_mm",
            "wheelbase_mm",
            "front_overhang_mm",
            "rear_overhang_mm",
            "track_mm",
            "rim_diameter_in",
        )
        for name in dimensions:
            if getattr(self, name) is None and not self.unknown_reasons.get(name):
                raise ValueError(f"{name} needs an explicit unknown reason")
        values = (self.length_mm, self.wheelbase_mm, self.front_overhang_mm, self.rear_overhang_mm)
        if all(v is not None for v in values):
            if not math.isclose(values[0], sum(values[1:]), abs_tol=0.01):
                raise ValueError("length must equal wheelbase plus both overhangs within 0.01 mm")
        if self.length_mm is not None and self.wheelbase_mm is not None:
            if self.wheelbase_mm >= self.length_mm:
                raise ValueError("wheelbase must be shorter than length")
        if self.track_mm is not None and self.width_mm is not None:
            if self.track_mm > self.width_mm:
                raise ValueError("track cannot exceed overall width")
        return self


class SetVehicleSpec(Contract):
    operation: Literal["set_vehicle_spec"]
    args: VehicleSpec


class CheckpointArgs(Contract):
    label: Label


class CreateCheckpoint(Contract):
    operation: Literal["create_checkpoint"]
    args: CheckpointArgs


class RollbackArgs(Contract):
    """Restore the design of an earlier revision as a new revision. History is kept."""

    revision: Annotated[int, Field(ge=0, strict=True)]


class OutlineRef(Contract):
    outline_id: UUID


OPERATIONS: dict[str, tuple[type[Contract], SchemaVersion]] = {
    "set_vehicle_spec": (VehicleSpec, "1.0"),
    "create_checkpoint": (CheckpointArgs, "1.0"),
    "define_material": (Material, "1.1"),
    "define_part": (PartDefinition, "1.1"),
    "attach_component": (PartInstance, "1.1"),
    "detach_component": (InstanceRef, "1.1"),
    "define_joint": (Joint, "1.1"),
    "connect_sockets": (Mate, "1.1"),
    "disconnect_sockets": (MateRef, "1.1"),
    "remove_joint": (JointRef, "1.1"),
    "define_node": (GraphNode, "1.2"),
    "remove_node": (NodeRef, "1.2"),
    "rollback": (RollbackArgs, "1.2"),
    "define_outline": (Outline, "1.3"),
    "remove_outline": (OutlineRef, "1.3"),
}


class Command(Contract):
    schema_version: SchemaVersion = "1.0"
    project_id: UUID
    base_revision: Annotated[int, Field(ge=0, strict=True)]
    idempotency_key: Annotated[str, Field(min_length=1, max_length=128)]
    operation: Literal[
        "set_vehicle_spec",
        "create_checkpoint",
        "define_material",
        "define_part",
        "attach_component",
        "detach_component",
        "define_joint",
        "connect_sockets",
        "disconnect_sockets",
        "remove_joint",
        "define_node",
        "remove_node",
        "rollback",
        "define_outline",
        "remove_outline",
    ]
    args: (
        VehicleSpec
        | CheckpointArgs
        | Material
        | PartDefinition
        | PartInstance
        | InstanceRef
        | Joint
        | Mate
        | MateRef
        | JointRef
        | GraphNode
        | NodeRef
        | RollbackArgs
        | Outline
        | OutlineRef
    )
    dry_run: bool = False

    @model_validator(mode="after")
    def check_operation_args(self):
        expected, since = OPERATIONS[self.operation]
        if not isinstance(self.args, expected):
            raise ValueError(f"{self.operation} has the wrong argument contract")
        if self.schema_version < since:
            raise ValueError(f"{self.operation} needs schema_version {since}")
        return self


class Checkpoint(Contract):
    checkpoint_id: UUID
    label: Label
    source_revision: int


class Snapshot(Contract):
    schema_version: SchemaVersion = "1.0"
    project_id: UUID
    name: Label
    revision: int
    status: Literal["draft"] = "draft"
    authoring_units: Literal["mm"] = "mm"
    frame: Literal["right-handed:X-forward,Y-left,Z-up"] = "right-handed:X-forward,Y-left,Z-up"
    vehicle_spec: VehicleSpec | None = None
    checkpoints: list[Checkpoint] = Field(default_factory=list)
    # Left out when null, so older builds and strict clients can read older projects.
    assembly: Assembly | None = Field(default=None, exclude_if=lambda value: value is None)
    graph: GenerationGraph | None = Field(default=None, exclude_if=lambda value: value is None)
    outlines: Annotated[list[Outline], Field(max_length=MAX_OUTLINES)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def check_version(self):
        needed = "1.0"
        for version, part in (("1.1", self.assembly), ("1.2", self.graph), ("1.3", self.outlines)):
            if part is not None:
                needed = version
        if self.schema_version != needed:
            raise ValueError(f"This snapshot content needs schema_version {needed}")
        if self.graph is not None:
            known = {m.material_id for m in self.assembly.materials} if self.assembly else set()
            for node in self.graph.nodes:
                if not known.issuperset(node.material_ids):
                    raise ValueError(f"{node.node_id} uses an unknown material")
        return self

    @model_validator(mode="after")
    def check_outlines(self):
        outlines = self.outlines or []
        _unique((o.outline_id for o in outlines), "outline ID")
        _unique((o.slug for o in outlines), "outline slug")
        if (count := sum(len(o.points) for o in outlines)) > MAX_OUTLINE_POINTS:
            raise ValueError(
                f"All outlines together have {count} points, over {MAX_OUTLINE_POINTS}"
            )
        return self


class CommandResult(Contract):
    status: Literal["applied", "dry_run"]
    project_id: UUID
    new_revision: int
    snapshot: Snapshot
    replayed: bool = False
    approval_required: bool = False


class ProjectSummary(Contract):
    """revision is the current one. Read the snapshot for the design.

    A null name means that the stored creation request is damaged. The project may still open.
    """

    project_id: UUID
    name: Label | None
    revision: int


class RevisionSummary(Contract):
    """operation is the command that made this revision, or create_project for revision 0.

    A null operation or time was not recorded. Revisions made by older builds have no time.
    """

    revision: int
    operation: str | None
    created_at: str | None


class Artifact(Contract):
    artifact_id: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    size_bytes: int


class JobRequest(Contract):
    """Queue one allowlisted job. A retry with the same key and input returns the same job.

    With node_id the job builds that graph node: its job type and parameters come from the node,
    and success marks the node clean. Without node_id, job_type is required.
    """

    schema_version: Literal["1.2"] = "1.2"
    project_id: UUID
    base_revision: Annotated[int, Field(ge=0, strict=True)]
    idempotency_key: Annotated[str, Field(min_length=1, max_length=128)]
    job_type: Slug | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    node_id: Slug | None = None
    timeout_s: Annotated[int, Field(ge=1, le=3600, strict=True)] = 120
    max_attempts: Annotated[int, Field(ge=1, le=5, strict=True)] = 3

    @model_validator(mode="after")
    def check_source(self):
        if (self.job_type is None) == (self.node_id is None):
            raise ValueError("Give exactly one of job_type or node_id")
        if self.node_id is not None and self.params:
            raise ValueError("A node job takes its parameters from the node")
        try:
            json.dumps(self.params, allow_nan=False, ensure_ascii=False).encode()
        except ValueError as error:
            raise ValueError("params must be finite, valid UTF-8 JSON") from error
        return self


class JobError(Contract):
    code: str
    message: str


class JobArtifact(Contract):
    name: str
    artifact_id: Digest
    size_bytes: int


class Job(Contract):
    """succeeded, failed and cancelled are final. new_revision is set only if a job committed."""

    job_id: UUID
    project_id: UUID
    job_type: Slug
    node_id: Slug | None = None
    base_revision: int
    idempotency_key: str
    params: dict[str, Any]
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    cancel_requested: bool
    attempts: int
    max_attempts: int
    timeout_s: int
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    error: JobError | None = None
    report: dict[str, Any] | None = None
    artifacts: list[JobArtifact] = Field(default_factory=list)
    new_revision: int | None = None
    replayed: bool = False


def contract_schema() -> dict:
    from ves.jobs import JOB_TYPES

    return {
        "schema_version": SCHEMA_VERSION,
        "job_types": {
            name: {"version": kind.version, "params": kind.params.model_json_schema()}
            for name, kind in sorted(JOB_TYPES.items())
        },
        "contracts": {
            model.__name__: model.model_json_schema()
            for model in (
                CreateProject,
                VehicleSpec,
                Command,
                Snapshot,
                CommandResult,
                ProjectSummary,
                RevisionSummary,
                Artifact,
                Finding,
                GraphStatus,
                JobRequest,
                Job,
            )
        },
    }
