"""Public v1 contracts. Unknown physical dimensions remain explicit planning unknowns."""

from __future__ import annotations

import math
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from ves.assembly import (
    Assembly,
    Contract,
    Finding,
    InstanceRef,
    Joint,
    JointRef,
    Mate,
    MateRef,
    Material,
    PartDefinition,
    PartInstance,
)

# Newest supported version. Requests that omit a version still mean 1.0, so old retries replay.
SCHEMA_VERSION = "1.1"
SchemaVersion = Literal["1.0", "1.1"]
# Fits the largest valid part, even indented and ASCII-escaped. REST and the CLI share it.
MAX_REQUEST_BYTES = 4 * 1024 * 1024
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
    # Left out when null, so 1.0 builds and strict 1.0 clients can read 1.0 projects.
    assembly: Assembly | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def check_version(self):
        if (self.assembly is not None) != (self.schema_version == "1.1"):
            raise ValueError("Assembly data and schema_version 1.1 go together")
        return self


class CommandResult(Contract):
    status: Literal["applied", "dry_run"]
    project_id: UUID
    new_revision: int
    snapshot: Snapshot
    replayed: bool = False
    approval_required: bool = False


class Artifact(Contract):
    artifact_id: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    size_bytes: int


def contract_schema() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "contracts": {
            model.__name__: model.model_json_schema()
            for model in (
                CreateProject,
                VehicleSpec,
                Command,
                Snapshot,
                CommandResult,
                Artifact,
                Finding,
            )
        },
    }
