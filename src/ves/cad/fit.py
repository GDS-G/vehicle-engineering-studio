"""Gap and overlap between two finished CAD parts. measure_fit is the only supported entry point.

It measures and never judges: no fit tolerance is approved, so the report has no pass or fail.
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

Length = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class FitPart(Contract):
    """One stored part and where it stands."""

    brep: Digest
    placement: Transform
    measured: Measurement


class FaceSelector(Contract):
    """Faces of part B lying wholly inside a box in the part's own frame, before its placement.

    With facing, only faces that look that way: the outward normal at the middle of the face is
    within 45 degrees of it. This tells the two sides of a thin sheet apart. expected_count makes
    a changed part fail instead of silently measuring other faces.
    """

    minimum_mm: Vec3
    maximum_mm: Vec3
    facing: Vec3 | None = None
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


class FitRequest(Contract):
    schema_version: Literal["ves.cad.fit.v2"] = FIT_VERSION
    purpose: Purpose
    a: FitPart
    b: FitPart
    seam: Seam | None = None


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
    timeout_s: float = DEFAULT_TIMEOUT_S,
    cancelled: Callable[[], bool] | None = None,
) -> FitReport:
    """Measure two output folders of run_recipe, each moved by its placement. Raise CadError."""
    _check_timeout(timeout_s)
    first, purpose_a, brep_a = _load_part(a, placement_a or Transform())
    second, purpose_b, brep_b = _load_part(b, placement_b or Transform())
    preliminary = "preliminary_test" in (purpose_a, purpose_b)
    purpose = "preliminary_test" if preliminary else "synthetic_test"
    request = FitRequest(purpose=purpose, a=first, b=second, seam=seam)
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
