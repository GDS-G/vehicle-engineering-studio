"""Public v1 contracts. Unknown physical dimensions remain explicit planning unknowns."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field, StrictBool, model_validator

from ves.assembly import (
    Assembly,
    Contract,
    Digest,
    Finding,
    Finite,
    InstanceRef,
    Joint,
    JointRef,
    Mate,
    MateRef,
    Material,
    PartDefinition,
    PartInstance,
    Reason,
    Slug,
    Text,
    _unique,
)
from ves.buildrules.book import Deviation
from ves.buildrules.report import Finding as MeasuredFinding
from ves.buildrules.report import OpenPlace, Places, Status
from ves.buildrules.rules import Check, Decider, Replaces, Rule, RuleId
from ves.buildrules.subject import MissingPart
from ves.graph import GenerationGraph, GraphNode, GraphStatus, NodeRef
from ves.outline import Coordinate, Outline, Pixels, View

# Newest supported version. Requests that omit a version still mean 1.0, so old retries replay.
SCHEMA_VERSION = "1.6"
SchemaVersion = Literal["1.0", "1.1", "1.2", "1.3", "1.4", "1.5", "1.6"]
# What needs each version within an operation that older versions have too.
NEW_IN = {
    "1.4": "construction, body_type, separate tracks and a length that differs by more than "
    "0.01 mm from wheelbase plus overhangs",
    "1.5": "tyre sizes, a length more than 1 mm off wheelbase plus overhangs, and a track wider "
    "than the vehicle",
    "1.6": "a front or rear silhouette, a closed or named panel line, and the size or tilt of a "
    "drawing",
}
# Fits the largest valid part, even indented and ASCII-escaped. REST and the CLI share it.
MAX_REQUEST_BYTES = 4 * 1024 * 1024
# Each revision stores every outline.
MAX_OUTLINES = 128
MAX_OUTLINE_POINTS = 32_000
PositiveMM = Annotated[float, Field(gt=0, le=100_000, allow_inf_nan=False)]
Label = Annotated[str, Field(min_length=1, max_length=160)]


Construction = Literal["ladder", "unibody"]
BodyType = Literal["three_box", "two_box", "van", "pickup"]
LENGTH_GAP_MM = 1.0  # Published sizes are rounded. Before schema 1.4 it was 0.01 mm.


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
    track_mm: PositiveMM | None = None  # Both axles. Otherwise give front and rear below.
    rim_diameter_in: Annotated[float, Field(gt=0, le=40, allow_inf_nan=False)] | None = None
    unknown_reasons: dict[str, Annotated[str, Field(min_length=1, max_length=500)]]
    provenance: Annotated[str, Field(min_length=1, max_length=2000)]
    # Schema 1.4. Left out when null, so older requests and projects keep their exact content.
    construction: Construction | None = Field(default=None, exclude_if=lambda value: value is None)
    body_type: BodyType | None = Field(default=None, exclude_if=lambda value: value is None)
    front_track_mm: PositiveMM | None = Field(default=None, exclude_if=lambda value: value is None)
    rear_track_mm: PositiveMM | None = Field(default=None, exclude_if=lambda value: value is None)
    # Schema 1.5, in the same way. The outside size of the tyre, the same on both axles.
    tyre_diameter_mm: PositiveMM | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    tyre_width_mm: PositiveMM | None = Field(default=None, exclude_if=lambda value: value is None)

    def length_gap(self) -> float:
        """How far length is from wheelbase plus overhangs, or 0 while one of them is unknown."""
        parts = (self.wheelbase_mm, self.front_overhang_mm, self.rear_overhang_mm)
        if self.length_mm is None or None in parts:
            return 0.0
        return abs(self.length_mm - sum(parts))

    def disagrees(self) -> bool:
        """Sizes that do not fit together but can still be built. Before schema 1.5 they were
        refused. The generator reports them as conflicts."""
        tracks = (self.track_mm, self.front_track_mm, self.rear_track_mm)
        wide = self.width_mm is not None and max(t or 0 for t in tracks) > self.width_mm
        return wide or round(self.length_gap(), 6) > LENGTH_GAP_MM  # 4500.1 - 4499.1 is not 1.

    def version(self) -> SchemaVersion:
        """The first schema version that can hold this specification."""
        if (self.tyre_diameter_mm, self.tyre_width_mm) != (None, None) or self.disagrees():
            return "1.5"
        new = (self.construction, self.body_type, self.front_track_mm, self.rear_track_mm)
        return "1.0" if new == (None,) * 4 and self.length_gap() <= 0.01 else "1.4"

    @model_validator(mode="after")
    def check_dimensions(self):
        tracks = (self.front_track_mm, self.rear_track_mm)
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
        lacking = [n for n in dimensions if not (getattr(self, n) or self.unknown_reasons.get(n))]
        if None not in tracks and "track_mm" in lacking:
            lacking.remove("track_mm")
        if lacking:
            each = ": each" if len(lacking) > 1 else ""
            raise ValueError(f"{', '.join(lacking)}{each} needs an explicit unknown reason")
        if self.length_mm is not None and self.wheelbase_mm is not None:
            if self.wheelbase_mm >= self.length_mm:
                raise ValueError("wheelbase must be shorter than length")
        if self.track_mm is not None and tracks != (None, None):
            raise ValueError("Give track_mm for both axles, or front_track_mm and rear_track_mm")
        if None not in (self.tyre_diameter_mm, self.rim_diameter_in):
            if self.tyre_diameter_mm <= self.rim_diameter_in * 25.4:
                raise ValueError("tyre diameter must be larger than the rim diameter")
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
        if isinstance(self.args, VehicleSpec | GraphNode | Outline):
            needed = self.args.version()
            if self.schema_version < needed:
                raise ValueError(f"{NEW_IN[needed]} need schema_version {needed}")
        return self


class Checkpoint(Contract):
    checkpoint_id: UUID
    label: Label
    source_revision: int


def content_version(spec, assembly, graph, outlines, ends: bool = True) -> SchemaVersion:
    """The first schema version that can hold this project content. `ends` as in the outline."""
    needed = ["1.0"]
    if spec is not None:
        needed.append(spec.version())
    if assembly is not None:
        needed.append("1.1")
    if graph is not None:
        needed += ["1.2", *(node.version() for node in graph.nodes)]
    if outlines is not None:
        needed += ["1.3", *(outline.version(ends) for outline in outlines)]
    return max(needed)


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
        content = (self.vehicle_spec, self.assembly, self.graph, self.outlines)
        needed = content_version(*content)
        # Builds before schema 1.6 saved front and rear silhouettes under an older version. Such a
        # project opens unchanged if nothing else in it is newer. The next save gives it 1.6.
        if self.schema_version not in (needed, content_version(*content, ends=False)):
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
    name is that of the outline, part, material, vehicle or checkpoint that the command set.
    """

    revision: int
    operation: str | None
    created_at: str | None
    name: str | None = None


class Artifact(Contract):
    artifact_id: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    size_bytes: int


def _without_default(schema: dict) -> None:
    del schema["default"]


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
    # Left out, the limit of the job type applies. The 120 stays in the stored request only, so that
    # an old request still equals its retry. The schema must not show it as what applies.
    timeout_s: Annotated[int, Field(ge=1, le=3600, strict=True)] = Field(
        default=120,
        description="Seconds until the job is stopped. Best left out: then the limit of the job "
        "type applies, 3600 for vehicle-build, 1800 for build-rules-check and 120 for the others. "
        "list_capabilities has the present limit of each type.",
        json_schema_extra=_without_default,
    )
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


class KeptFiles(Contract):
    """What the attempts of one ended job left on the disk: request, log and partial output.

    The request can hold a copy of the project. What cannot be read in a damaged record is null.
    With delete_pending the files could not be deleted yet and go when the service starts again.
    """

    job_id: UUID
    project_id: UUID | None
    project_name: Label | None
    job_type: Slug | None
    status: Literal["succeeded", "failed", "cancelled"] | None
    base_revision: int | None
    finished_at: str | None
    error: JobError | None
    attempts: int  # How many of them left files.
    size_bytes: int
    delete_pending: bool


class KeptFilesList(Contract):
    """Newest first. The totals also count jobs beyond the limit of the list."""

    jobs: list[KeptFiles]
    total_jobs: int
    total_bytes: int


class KeptFilesDeleted(Contract):
    """Nothing is left if delete_pending is false. Otherwise the rest goes at the next start."""

    job_id: UUID
    left_bytes: int
    delete_pending: bool


class KeptFilesCleared(Contract):
    """What a clean-up took. A job in failed_jobs still has its files; try again later."""

    jobs: list[KeptFilesDeleted]
    freed_bytes: int
    failed_jobs: list[UUID]


KeepDrawings = Literal["on_load", "on_request"]
DrawnView = Literal["front", "rear", "left", "right", "top", "under"]
FileName = Annotated[str, Field(min_length=1, max_length=255)]


class SetSettings(Contract):
    """on_load keeps a drawing with the project as soon as a person loads it, on_request only
    when they ask for it. A change deletes nothing."""

    keep_drawings: KeepDrawings
    expected_version: Annotated[int, Field(ge=0, strict=True)]


class Settings(Contract):
    keep_drawings: KeepDrawings
    version: int  # Rises with every change.


class SetDrawingAccess(Contract):
    ai_may_see: StrictBool


class DrawingPlace(Contract):
    """Where a drawing lies in a view, with the same meaning as in OutlineDrawing. Without a
    scale or position, the person has not set it yet."""

    sha256: Digest
    mm_per_pixel: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)] | None = None
    position_mm: tuple[Coordinate, Coordinate] | None = None
    quarter_turns: Annotated[int, Field(ge=0, le=3, strict=True)] = 0
    size_px: tuple[Pixels, Pixels] | None = None
    tilt_degrees: Annotated[float, Field(ge=-15, le=15, allow_inf_nan=False)] | None = None
    tilt_error_degrees: Annotated[float, Field(ge=0, le=15, allow_inf_nan=False)] | None = None


class PlaceDrawing(DrawingPlace):
    # The version of the view that the client saw, or null if the view was empty.
    expected_version: Annotated[int, Field(ge=1, strict=True)] | None


class PlacedDrawing(DrawingPlace):
    view: DrawnView
    version: int


class DrawingSummary(Contract):
    """What a clean-up needs to know.

    in_use: an outline of any saved revision names it.
    placed: it lies in a view, but nothing is traced from it yet.
    recent: neither, but added, or taken out of a view, in the last 24 hours.
    unused: none of these. Only these can be deleted by an AI client.
    """

    sha256: Digest
    size_bytes: int
    added_at: str
    last_used_at: str
    state: Literal["in_use", "placed", "recent", "unused"]
    file: Literal["ok", "missing", "damaged"]  # By its size. Reading it checks the digest.


class DrawingOutline(Contract):
    slug: Slug
    latest_revision: int
    current: bool  # Whether the newest revision still has it.


class Drawing(DrawingSummary):
    name: FileName  # For display only.
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    views: list[DrawnView]
    outlines: list[DrawingOutline]


class DrawingList(Contract):
    """While a revision cannot be read, no drawing of the project counts as unused."""

    project_id: UUID
    ai_may_see: bool
    drawings: list[Drawing]
    views: list[PlacedDrawing]
    unreadable_revisions: list[int]
    unreadable_drawings: int


class SharedDrawings(Contract):
    """For an AI client. details stays null until the person shares the drawings."""

    project_id: UUID
    ai_may_see: bool
    drawings: list[DrawingSummary]
    details: DrawingList | None


class DrawingDeleted(Contract):
    project_id: UUID
    sha256: Digest
    size_bytes: int
    delete_pending: bool  # Another program holds the file. It goes when the service starts again.


class DrawingsDeleted(Contract):
    drawings: list[DrawingDeleted]
    freed_bytes: int


Asker = Literal["person", "ai", "command_line"]


class Activity(Contract):
    """One picture that an AI client read, or one deletion. It never holds the picture.

    build_picture_read is a picture of a built vehicle, all others are about drawings or job files.
    """

    at: str
    action: Literal["drawing_read", "build_picture_read", "drawing_deleted", "job_files_deleted"]
    by: Asker  # The way in that was used. Whoever holds the REST token counts as a person.
    project_id: UUID | None
    subject: str  # The digest of the drawing, or the job ID.
    size_bytes: int  # Of the picture, or the space that a deletion frees.
    name: FileName | None  # Only while the project still keeps the drawing.


class ActivityList(Contract):
    """Newest first. Only the last 10,000 reads and the last 10,000 deletions are kept."""

    entries: list[Activity]
    unreadable: int


class Amount(Contract):
    count: int
    size_bytes: int


class ProjectStorage(Contract):
    project_id: UUID
    name: Label | None
    drawings_in_use: Amount
    drawings_placed: Amount
    drawings_recent: Amount
    drawings_unused: Amount
    kept_files: Amount


class Storage(Contract):
    """Disk space by use. kept_files counts jobs, the others count files."""

    keep_drawings: KeepDrawings
    drawings_in_use: Amount
    drawings_placed: Amount
    drawings_recent: Amount
    drawings_unused: Amount
    kept_files: Amount
    artifacts: Amount
    database_bytes: int
    free_bytes: int
    projects: list[ProjectStorage]


RequestKey = Annotated[str, Field(min_length=1, max_length=128)]
SeenVersion = Annotated[int, Field(ge=1, strict=True)]


class RuleFields(Contract):
    """What a build rule says. It has a check and its limits_basis, or says in unchecked why the
    studio cannot check it. decided_by is kept as stated and not proven."""

    text: Text
    check_text: Text | None = None  # How a person checks it.
    parts: Annotated[list[Slug], Field(max_length=32)] = Field(default_factory=list)
    check: Check | None = None
    unchecked: Text | None = None
    limits_basis: Literal["decided", "proposed"] | None = None
    decided_by: Decider
    # The public rule that this one counts instead of, as soon as a person confirms it. Left out
    # when null, so that a request of an older client is still the same request.
    replaces: Replaces | None = Field(default=None, exclude_if=lambda value: value is None)


class ProposeRule(RuleFields):
    """With only_project, the rule is for the vehicle of that project alone."""

    only_project: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    idempotency_key: RequestKey


class ChangeRule(RuleFields):
    """A field that the request leaves out stays as it is. Only an explicit null clears it.

    So a client that does not know a field cannot end it by accident. With replaces null, the public
    rule counts again. The vehicle of a rule never changes.
    """

    expected_version: SeenVersion
    idempotency_key: RequestKey


class ConfirmRule(Contract):
    expected_version: SeenVersion
    idempotency_key: RequestKey


class ActivateRule(ConfirmRule):
    """replaces and vehicle are those of the rule. They say that the person has seen that it counts
    instead of a public rule, or for one vehicle only. A rule with one that is not named here is
    not confirmed."""

    replaces: Replaces | None = Field(default=None, exclude_if=lambda value: value is None)
    vehicle: Slug | None = Field(default=None, exclude_if=lambda value: value is None)


class ReplaceRule(ConfirmRule):
    replaced_by: RuleId


class RuleProject(Contract):
    project_id: UUID
    name: Label


class RuleStep(Contract):
    """One version of a rule: who made it and by which way, as the service noted it.

    by is person or ai. way is api (the window, or another program with the token of this service),
    mcp, cli, or code for a script past the service. null means that it was not recorded. This is a
    trace and no proof: a script on this computer can write anything here.
    """

    version: int
    state: str
    recorded_at: str
    by: str | None
    way: str | None


class RuleEntry(Contract):
    """projects are those with the vehicle of the rule, or null for a rule for every vehicle.

    More than one can have the same vehicle. None is left if its vehicle was changed.
    """

    rule: Rule
    local: bool  # A rule of this data folder. The others come with VES and never change here.
    recorded_at: str | None
    projects: list[RuleProject] | None = None
    history: list[RuleStep] = Field(default_factory=list)  # The last 20 versions, oldest first.


class BuildRules(Contract):
    """unreadable names entries that are damaged or come from a newer build."""

    rules: list[RuleEntry]
    unreadable: list[str]


class AcceptDeviation(Contract):
    """One finding of a report. What it says is taken from the report and never from the client."""

    job_id: UUID  # The build-rules-check job.
    deviation_id: UUID
    rule_id: RuleId
    rule_version: SeenVersion
    finding: Annotated[int, Field(ge=0, strict=True)]  # The number in RuleFindings.
    reason: Reason
    decided_by: Decider
    idempotency_key: RequestKey


class SettleDeviation(ConfirmRule):
    state: Literal["active", "withdrawn"]
    reason: Reason | None = None


class RuleSummary(Contract):
    """One rule in a report, with the number of findings of each kind."""

    rule_id: RuleId
    version: int
    text: str
    replaces: Replaces | None = None
    proposed: bool
    limits_basis: Literal["decided", "proposed"] | None
    status: Status
    places: Places | None = None  # Null for a rule that is not about places, or an older report.
    met: int
    not_met: int
    accepted: int  # Of those that are not met.
    not_checked: int
    # Why findings are not met or not checked: the most frequent texts, at most five. An AI client
    # reads the worst places with their values instead.
    reasons: list[str] = Field(default_factory=list)


class PartRole(Contract):
    name: Slug
    role: Slug  # What it is, such as front-door.


class BuildRulesReport(Contract):
    """What a build does about each rule. It judges no build: that is Job.checks of the build.

    unreadable names rules and deviations of this data folder that could not be used. missing are
    planned parts that the build does not have. No rule that is not met says little while places
    were not measured: open_places names them with the reason.
    """

    job_id: UUID
    build_job_id: UUID
    build_revision: int
    vehicle: str
    counts: dict[str, int]
    unreadable: list[str]
    parts: list[PartRole] = Field(default_factory=list)  # Those that were built.
    missing: list[MissingPart] = Field(default_factory=list)
    places: Places | None = None
    open_places: list[OpenPlace] = Field(default_factory=list)
    rules: list[RuleSummary]


class RuleFinding(MeasuredFinding):
    """Its own name, because the check of an assembly has a Finding too."""


class NumberedFinding(Contract):
    number: int
    finding: RuleFinding


class RuleFindings(Contract):
    rule: RuleSummary
    findings: list[NumberedFinding]
    not_listed: int


class Deviations(Contract):
    deviations: list[Deviation]
    unreadable: list[str]


class VehicleItem(Contract):
    """One thing a vehicle build lacks, assumes or finds. The sentence is ready to show."""

    code: str
    sentence: str
    field: str | None = None  # A key of the vehicle specification, or for example outline:side.
    part: str | None = None
    id: str | None = None  # Only for a conflict, if a concern names it.


class VehicleCheck(Contract):
    """What a vehicle build of one revision would lack or assume, without building anything.

    complete is false for the quick answer: planning can find more, above all assumptions.
    missing means not given. Only buildable says whether a build can start.
    """

    revision: int
    buildable: bool
    complete: bool
    unsuitable_folder: str | None = None
    missing: list[VehicleItem] = Field(default_factory=list)
    assumptions: list[VehicleItem] = Field(default_factory=list)
    conflicts: list[VehicleItem] = Field(default_factory=list)
    left_out: list[VehicleItem] = Field(default_factory=list)


class ConcernValue(Contract):
    amount: Finite
    unit: Annotated[str, Field(min_length=1, max_length=16)]


class ConcernPicture(Contract):
    """The drawing that a concern is about. box_px is left, top, right and bottom in it."""

    sha256: Digest
    box_px: tuple[Finite, Finite, Finite, Finite] | None = None


class VehicleConcern(Contract):
    """An entry of "concerns" in the report of a vehicle build, for a person to look at.

    unclear is a place that was built with an assumption, design a flaw of the design itself.
    A concern never changes checks, whatever its severity: high is for a person to look at first,
    and null means not judged. conflict is the id of the entry of "conflicts" that says the same, so
    that it is shown once. box_mm has the lowest and then the highest x, y and z in the
    project frame of ADR-002.
    """

    id: Annotated[str, Field(min_length=1, max_length=128)]
    kind: Literal["unclear", "design"]
    code: str
    title: Annotated[str, Field(min_length=1, max_length=500)]
    part: str | None = None
    unclear: str | None = None  # What was unclear, or what was found in the design.
    assumed: str | None = None
    settle: str | None = None  # What could settle it.
    value: ConcernValue | None = None
    field: str | None = None  # As in VehicleItem.
    view: View | None = None
    box_mm: tuple[Finite, Finite, Finite, Finite, Finite, Finite] | None = None
    picture: ConcernPicture | None = None
    severity: Literal["high", "low"] | None = None
    outline: str | None = None  # The name of the outline that it comes from.
    conflict: str | None = None
    camera: dict[str, Any] | None = None  # Not used yet.

    @model_validator(mode="after")
    def check(self):
        if self.box_mm and any(a > b for a, b in zip(self.box_mm, self.box_mm[3:], strict=False)):
            raise ValueError("box_mm needs the lowest corner first")
        return self


ConcernText = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"\S")]


class AddConcern(Contract):
    """What an AI client noticed in a finished build. The fields are those of VehicleConcern."""

    kind: Literal["unclear", "design"]
    title: Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]
    part: Annotated[str, Field(min_length=1, max_length=128, pattern=r"\S")] | None = None
    unclear: ConcernText | None = None
    assumed: ConcernText | None = None
    settle: ConcernText | None = None
    value: ConcernValue | None = None
    field: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    view: View | None = None
    box_mm: tuple[Finite, Finite, Finite, Finite, Finite, Finite] | None = None
    severity: Literal["high", "low"] | None = None
    idempotency_key: RequestKey


class AddedConcern(Contract):
    """A concern from an AI client and not from the studio. Only a person can close it.

    concern.id is made by the store and is a UUID, so no concern of the report has it.
    """

    job_id: UUID  # The vehicle build.
    by: Literal["ai"]
    added_at: str
    version: Annotated[int, Field(ge=1)] = 1
    state: Literal["open", "closed"] = "open"
    closed_at: str | None = None
    reason: Reason | None = None  # Of the person who closed it.
    concern: VehicleConcern


class CloseConcern(ConfirmRule):
    """expected_version is the version that the person has read."""

    reason: Reason | None = None


class VehicleConcerns(Contract):
    """The concerns of one vehicle build, high ones first. Empty until the build has succeeded.

    not_listed counts the entries that are missing here: the report was shortened, or an entry
    cannot be read. The file report.json of the build has all of them.

    added holds those of AI clients, oldest first, also closed ones. They are no part of the report.
    """

    job_id: UUID
    revision: int
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    concerns: list[VehicleConcern]
    not_listed: int
    added: list[AddedConcern] = Field(default_factory=list)
    added_unreadable: int = 0


class JobError(Contract):
    code: str
    message: str


class JobArtifact(Contract):
    name: str
    artifact_id: Digest
    size_bytes: int


class JobProgress(Contract):
    """What a running job does now. done of total steps are finished; steps differ in length."""

    done: Annotated[int, Field(ge=0)]
    total: Annotated[int, Field(ge=1)]
    step: Annotated[str, Field(min_length=1, max_length=200)]

    @model_validator(mode="after")
    def check(self):
        if self.done > self.total:
            raise ValueError("done is over total")
        return self


class Job(Contract):
    """succeeded, failed and cancelled are final. new_revision is set only if a job committed.

    checks is only there for a finished job that checks what it built. Nothing but pass is passed.
    progress is only there while a job runs that reports it.
    """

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
    checks: Literal["pass", "incomplete", "fail"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    progress: JobProgress | None = Field(default=None, exclude_if=lambda value: value is None)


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
                KeptFilesList,
                KeptFilesDeleted,
                KeptFilesCleared,
                SetSettings,
                Settings,
                SetDrawingAccess,
                PlaceDrawing,
                PlacedDrawing,
                Drawing,
                DrawingList,
                SharedDrawings,
                DrawingDeleted,
                DrawingsDeleted,
                ActivityList,
                Storage,
                Rule,
                ProposeRule,
                ChangeRule,
                ActivateRule,
                CloseConcern,
                ConfirmRule,
                ReplaceRule,
                BuildRules,
                Deviation,
                AcceptDeviation,
                SettleDeviation,
                Deviations,
                BuildRulesReport,
                RuleFindings,
                VehicleCheck,
                VehicleConcern,
                VehicleConcerns,
            )
        },
    }
