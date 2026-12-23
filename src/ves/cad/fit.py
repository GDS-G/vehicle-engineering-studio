"""Gap and overlap between two finished CAD parts. measure_fit is the only supported entry point.

It measures and never judges: no fit tolerance is approved, so the report has no pass or fail.
Importing this module never loads the kernel.
"""

from __future__ import annotations

import hashlib
import json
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

FIT_VERSION = "ves.cad.fit.v1"
# Skins closer than this count as touching. It equals the read-back limit of a stored part.
TOUCH_MM = 1e-4

Length = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class FitPart(Contract):
    """One stored part and where it stands."""

    brep: Digest
    placement: Transform
    measured: Measurement


class FitRequest(Contract):
    schema_version: Literal["ves.cad.fit.v1"] = FIT_VERSION
    purpose: Purpose
    a: FitPart
    b: FitPart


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
        return self


class FitReport(FitRequest):
    touch_mm: Literal[1e-4] = TOUCH_MM
    kernel: str
    result: FitMeasurement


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
    timeout_s: float = DEFAULT_TIMEOUT_S,
    cancelled: Callable[[], bool] | None = None,
) -> FitReport:
    """Measure two output folders of run_recipe, each moved by its placement. Raise CadError."""
    _check_timeout(timeout_s)
    first, purpose_a, brep_a = _load_part(a, placement_a or Transform())
    second, purpose_b, brep_b = _load_part(b, placement_b or Transform())
    preliminary = "preliminary_test" in (purpose_a, purpose_b)
    purpose = "preliminary_test" if preliminary else "synthetic_test"
    request = FitRequest(purpose=purpose, a=first, b=second)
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
