"""Gap and overlap between two finished CAD parts. measure_fit is the only supported entry point.

It measures; limits come from the caller. Only the smoothness of an outline has limits of its own.
Importing this module never loads the kernel.
"""

from __future__ import annotations

import hashlib
import json
import math
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator

from ves.assembly import Bounds, Contract, Digest, Transform, Vec3
from ves.cad.recipe import Purpose
from ves.cad.report import CadError, CadReport, Measurement
from ves.cad.worker import (
    DEFAULT_TIMEOUT_S,
    FILE_LIMIT_BYTES,
    child_main,
    load_kernel,
    run_child,
)
from ves.cad.worker import check_timeout as _check_timeout

FIT_VERSION = "ves.cad.fit.v2"
# Skins closer than this count as touching. It equals the read-back limit of a stored part.
TOUCH_MM = 1e-4
# An outline is smooth when it has no dent deeper than this over less than this length ...
DENT_MM, DENT_LENGTH_MM = 0.05, 300.0
KINK_DEGREES = 0.5  # ... and no kink sharper than this,
CORNER_DEGREES = 10.0  # but from here on a kink is a corner, and a dent that turns more a bend.

Length = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class FitPart(Contract):
    """One stored part and where it stands."""

    brep: Digest
    placement: Transform
    measured: Measurement


class FaceSelector(Contract):
    """Faces of part B lying wholly inside a box in the part's own frame, before its placement.

    With facing, only faces that look that way: the outward normal at the middle of the face is
    within_degrees of it. This tells the two sides of a thin sheet apart. The round of an edge
    looks about 45 degrees away from the skin beside it, so 30 leaves the rounds out.
    expected_count makes a changed part fail instead of silently measuring other faces.
    """

    minimum_mm: Vec3
    maximum_mm: Vec3
    facing: Vec3 | None = None
    within_degrees: Annotated[float, Field(gt=0, le=90, allow_inf_nan=False)] = 45.0
    expected_count: Annotated[int, Field(ge=1, le=64, strict=True)]

    @model_validator(mode="after")
    def check_order(self):
        if any(a > b for a, b in zip(self.minimum_mm, self.maximum_mm, strict=True)):
            raise ValueError("Face region minimum cannot exceed maximum")
        if self.facing is not None and math.hypot(*self.facing) < 1e-6:
            raise ValueError("facing needs a direction")
        return self


class Seam(Contract):
    """Where part B should follow the skin of part A. The caller states the limit."""

    faces_b: FaceSelector
    limit_mm: Length | None = None


class SeamLine(Contract):
    """The gap along the outline of part B: its width, how flush the skins are, and how smooth.

    faces_b are the faces of B's visible skin; the outline is the longest closed line around them.
    depth_mm is how far below the skin the gap is measured. It must be more than the radius of the
    rounds on both sides, and less than the depth of both walls.

    corners is the number of sharp corners in the design, inward_bends that of rounded bends to the
    inside, such as the one of a door that ends at a wheel opening. Any other one is a fault.
    """

    faces_b: FaceSelector
    depth_mm: Annotated[float, Field(ge=0.1, le=20, allow_inf_nan=False)]
    gap_mm: Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)] | None = None
    gap_tolerance_mm: Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)] | None = None
    flush_tolerance_mm: Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)] | None = None
    step_mm: Annotated[float, Field(ge=1, le=100, allow_inf_nan=False)] = 2.0
    corners: Annotated[int, Field(ge=0, le=64, strict=True)] = 0
    inward_bends: Annotated[int, Field(ge=0, le=64, strict=True)] = 0

    @model_validator(mode="after")
    def check_gap(self):
        if (self.gap_mm is None) != (self.gap_tolerance_mm is None):
            raise ValueError("gap_mm and gap_tolerance_mm belong together")
        return self


class FitRequest(Contract):
    schema_version: Literal["ves.cad.fit.v2"] = FIT_VERSION
    purpose: Purpose
    a: FitPart
    b: FitPart
    seam: Seam | None = None
    line: SeamLine | None = None


class SeamMeasurement(Contract):
    """Distances from points on the chosen faces of B to the skin of A.

    Every place on those faces lies within reach_mm of a measured point, so no distance there is
    larger than largest_mm + reach_mm. within_limit speaks for the measured points only. It is
    missing without a limit, and when a face could not be measured; reason then says why.
    """

    smallest_mm: Length | None = None
    largest_mm: Length | None = None
    largest_at_mm: Vec3 | None = None
    points: Annotated[int, Field(ge=0)] = 0
    reach_mm: Length | None = None
    within_limit: bool | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def check_complete(self):
        values = (self.smallest_mm, self.largest_mm, self.largest_at_mm, self.reach_mm)
        known = [value is not None for value in values]
        if any(known) != all(known) or all(known) != (self.points > 0):
            raise ValueError("A seam has all of its distances or none")
        if all(known) == (self.reason is not None):
            raise ValueError("Only a seam without distances needs a reason")
        if self.within_limit is not None and not all(known):
            raise ValueError("within_limit needs measured distances")
        if all(known) and self.smallest_mm > self.largest_mm:
            raise ValueError("smallest_mm cannot exceed largest_mm")
        return self


class Place(Contract):
    value: Annotated[float, Field(allow_inf_nan=False)]
    at_mm: Vec3


class LineFault(Contract):
    """One kind of fault with its worst value, its place and how many there are.

    no_wall, no_neighbour and no_skin mean that nothing could be measured at a place, and in_round
    that depth_mm is too small there: a wall is still round. value is then the number of places.
    uneven_round is how far the round of the edge stands out or back against an even one.
    overlap is in mm3, kink in degrees, corners and inward_bends are the numbers found, and the
    other values are in mm.
    """

    kind: Literal[
        "overlap",
        "no_wall",
        "no_neighbour",
        "in_round",
        "no_skin",
        "gap_too_small",
        "gap_too_large",
        "not_flush",
        "dent",
        "uneven_round",
        "kink",
        "corners",
        "inward_bends",
    ]
    count: Annotated[int, Field(ge=1)]
    value: Annotated[float, Field(allow_inf_nan=False)]
    limit: Annotated[float, Field(allow_inf_nan=False)]
    at_mm: Vec3


class LineMeasurement(Contract):
    """Measured at places along the outline of B, at most spacing_mm apart, and around the worst.

    gap is square to the wall of A. flush is how far the skin of A stands out over the skin of B,
    carried on across the gap; it is negative where A lies lower. dent is the deepest stretch where
    the outline bends the wrong way over less than 300 mm.

    round_mm is the usual radius of the edge, 0 if it is sharp for the most part. round_unread_mm
    is the length along which the shape of the round could not be read, so that nothing is known
    about it there. Both are missing in reports from before this was measured, round_mm also if no
    place was clear.
    """

    length_mm: Length
    points: Annotated[int, Field(ge=1)]
    spacing_mm: Length
    gap_smallest: Place | None
    gap_largest: Place | None
    gap_mean_mm: Length | None
    flush_lowest: Place | None
    flush_highest: Place | None
    deepest_dent: Place | None
    sharpest_kink: Place | None
    corners: Annotated[int, Field(ge=0)]
    inward_bends: Annotated[int, Field(ge=0)]
    round_mm: Length | None = None
    round_unread_mm: Length | None = None
    faults: list[LineFault]


class FitMeasurement(Contract):
    """state: a_inside_b and b_inside_a mean that every solid of one part is inside the other.

    gap_mm is the least distance between the two skins. It is 0 when they cross. For a part inside
    another it is the room around it. An overlap with a gap means that only some solids of a part
    are inside the other. closest_mm holds a point on each skin.
    """

    state: Literal["apart", "touching", "overlapping", "a_inside_b", "b_inside_a"]
    gap_mm: Length
    closest_mm: tuple[Vec3, Vec3]
    overlap_mm3: Length
    overlap_bounds: Bounds | None
    seam: SeamMeasurement | None = None
    line: LineMeasurement | None = None

    @model_validator(mode="after")
    def check_state(self):
        if (self.overlap_mm3 > 0) != (self.overlap_bounds is not None):
            raise ValueError("overlap_bounds belongs to a part with overlap, and only to it")
        if (self.state in ("apart", "touching")) != (self.overlap_mm3 == 0):
            raise ValueError("state does not match overlap_mm3")
        if self.state == "apart" and self.gap_mm <= TOUCH_MM:
            raise ValueError("Parts that stand apart need a gap")
        if self.state == "touching" and self.gap_mm > TOUCH_MM:
            raise ValueError("Touching parts have no gap")
        if self.overlap_mm3 > 0 and self.seam and self.seam.within_limit:
            raise ValueError("Overlapping parts are never within the limit of a seam")
        return self


class FitReport(FitRequest):
    touch_mm: Literal[1e-4] = TOUCH_MM
    kernel: str
    result: FitMeasurement

    @model_validator(mode="after")
    def check_seam(self):
        seam = self.result.seam
        if (self.seam is None) != (seam is None):
            raise ValueError("A seam is measured when it was asked for, and only then")
        if (self.line is None) != (self.result.line is None):
            raise ValueError("A line is measured when it was asked for, and only then")
        if seam and seam.largest_mm is not None:
            limit, expected = self.seam.limit_mm, None
            if limit is not None:
                expected = self.result.overlap_mm3 == 0 and seam.largest_mm <= limit
            if seam.within_limit != expected:
                raise ValueError("within_limit does not match the limit")
        return self


def _load_part(folder: Path, placement: Transform) -> tuple[FitPart, Purpose, bytes]:
    folder = Path(folder)
    try:
        report = CadReport.model_validate_json((folder / "report.json").read_bytes())
        artifact = next(a for a in report.artifacts if a.role == "brep")
        path = folder / "part.brep"
        if path.stat().st_size > FILE_LIMIT_BYTES:
            raise CadError("invalid_request", f"{folder.name}/part.brep is too large")
        data = path.read_bytes()
    except OSError as error:
        raise CadError("file_error", f"Cannot read the part {folder.name}: {error}") from error
    except (ValidationError, StopIteration) as error:
        raise CadError(
            "invalid_request", f"{folder.name} is not the output of a passed CAD run"
        ) from error
    if "sha256:" + hashlib.sha256(data).hexdigest() != artifact.sha256:
        raise CadError("invalid_request", f"{folder.name}/part.brep does not match its report")
    part = FitPart(brep=artifact.sha256, placement=placement, measured=artifact.measured)
    return part, report.purpose, data


def measure_fit(
    a: Path,
    b: Path,
    *,
    placement_a: Transform | None = None,
    placement_b: Transform | None = None,
    seam: Seam | None = None,
    line: SeamLine | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    cancelled: Callable[[], bool] | None = None,
) -> FitReport:
    """Measure two output folders of run_recipe, each moved by its placement. Raise CadError."""
    _check_timeout(timeout_s)
    first, purpose_a, brep_a = _load_part(a, placement_a or Transform())
    second, purpose_b, brep_b = _load_part(b, placement_b or Transform())
    preliminary = "preliminary_test" in (purpose_a, purpose_b)
    purpose = "preliminary_test" if preliminary else "synthetic_test"
    request = FitRequest(purpose=purpose, a=first, b=second, seam=seam, line=line)
    try:
        # Windows can hold files for a moment after the worker ends; that must not hide a result.
        with tempfile.TemporaryDirectory(prefix="ves-fit-", ignore_cleanup_errors=True) as name:
            stage = Path(name)
            (stage / "a.brep").write_bytes(brep_a)
            (stage / "b.brep").write_bytes(brep_b)
            (stage / "request.json").write_text(request.model_dump_json(), encoding="utf-8")
            run_child("ves.cad.fit", stage, timeout_s, cancelled)
            report = FitReport.model_validate_json((stage / "fit.json").read_bytes())
    except OSError as error:
        raise CadError("file_error", f"A file operation failed: {error}") from error
    except ValidationError as error:
        raise CadError("invalid_report", "The worker left no usable fit report") from error
    if FitRequest(**{k: getattr(report, k) for k in FitRequest.model_fields}) != request:
        raise CadError("invalid_report", "The fit report does not match the request")
    return report


def _measure(stage: Path):
    request = FitRequest.model_validate_json((stage / "request.json").read_bytes())
    load_kernel()
    from ves.cad import fit_kernel

    try:
        result = fit_kernel.measure(request, stage / "a.brep", stage / "b.brep")
    except CadError:
        raise
    except Exception as error:  # OCP raises many unrelated exception types.
        detail = str(error).strip().splitlines()[:1] or ["no detail"]
        raise CadError(
            "kernel_error", f"The fit failed: {type(error).__name__}: {detail[0]}"
        ) from error
    text = json.dumps({**request.model_dump(mode="json"), **result})
    (stage / "fit.json").write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(child_main(_measure))
