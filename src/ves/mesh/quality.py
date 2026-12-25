"""Look for likely mistakes in a whole assembly. Findings are concerns for a person to look at.

A concern never rejects a design. A mesh scan in Blender picks the pairs of parts worth measuring,
and ves.cad.fit measures their overlap on the CAD solids.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from ves.assembly import Assembly, Contract, Reason, Slug, world_transforms
from ves.cad.fit import measure_fit
from ves.cad.report import CadError
from ves.mesh.bridge import MEMORY_MB, _write_failure, _write_report, run_worker
from ves.mesh.job import Tolerance
from ves.mesh.tessellate import PartShape, build_job
from ves.mesh.toolchain import BLENDER_VERSION

WORKER = Path(__file__).with_name("quality_worker.py")
SCHEMA = "ves.mesh.quality.v1"
MIN_OVERLAP_MM3 = 10.0  # As in build rule S5: the measuring error where parts touch.
MIN_SHARED_MM2 = 1.0
ZERO_AREA_MM2 = 1e-6
MAX_FIT_WORKERS = 8
GAP_CHANGE_MM = 1.0  # An accepted gap that changes by more is a new concern.
# What each concern says that build rules S5 (no overlap) and S6 (valid solids) do not.
ADDS = {
    "floating": "S5 and S6 do not look for loose parts.",
    "overlap": "S5 measures this too, on part files that already lie in their place. "
    "This is measured where the assembly puts each instance.",
    "inside-part": "S5 gives the shared volume. New is that the whole part is swallowed.",
    "not-measured": "S5 may measure this pair in another way. Until then it is open.",
    "not-visible": "S5 and S6 do not look at what can be seen.",
    "coincident-faces": "S5 needs a shared volume. Faces in one place have none.",
    "zero-area": "S6 checks the CAD solid. This is in the mesh made from it.",
}


class Accepted(Contract):
    """A known concern about one part. It stays in the report, but not among the open ones.

    source says who accepted it. Nothing here can prove that, so whoever takes requests from an AI
    client must refuse this list from it.
    """

    rule: Literal["floating", "not-visible"]
    part_id: UUID
    reason: Reason
    source: Literal["person", "generator-report"]
    # For floating only: the distance to the nearest part when it was accepted, and the slugs or
    # families of the parts that will hold it. With one of those in the build it is open again.
    gap_mm: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    waits_for: Annotated[tuple[Slug, ...], Field(max_length=32)] = ()

    @model_validator(mode="after")
    def check_entry(self):
        if not self.reason.strip():
            raise ValueError("An accepted concern needs a reason")
        floating = self.rule == "floating"
        if floating != (self.gap_mm is not None) or floating != bool(self.waits_for):
            raise ValueError("gap_mm and waits_for belong to floating, which needs both")
        return self


def _sort_out(concerns, accepted: Sequence[Accepted], assembly: Assembly):
    """Open and accepted concerns. One that was accepted under other conditions is open."""
    entries = {(a.rule, a.part_id): a for a in accepted}
    part_of = {str(i.instance_id): i.part_id for i in assembly.instances}
    present = {name for p in assembly.parts for name in (p.slug, p.family)}
    present |= {i.slug for i in assembly.instances}
    still_open, known = [], []
    for concern in concerns:
        ids = dict.fromkeys(part_of[i] for i in concern["instances"])
        found = [entries.get((concern["rule"], i)) for i in ids]
        if None in found:  # Every part of a group needs an entry of its own.
            still_open.append(concern)
            continue
        changed = []
        for entry in found if concern["rule"] == "floating" else ():
            gap = concern["nearest"]["gap_mm"]
            if abs(gap - entry.gap_mm) > GAP_CHANGE_MM:
                changed.append(f"accepted at {entry.gap_mm:.1f} mm, now {gap:.1f} mm")
            if here := sorted(present & set(entry.waits_for)):
                changed.append(f"now in the build: {', '.join(here)}")
        if changed:
            still_open.append(concern | {"reopened": "; ".join(dict.fromkeys(changed))})
        else:
            known.append(concern | {"accepted": [e.model_dump(mode="json") for e in found]})
    return still_open, known


def _positive(**values: float):
    for name, value in values.items():
        if not (math.isfinite(value) and value > 0):
            raise ValueError(f"{name} must be a positive number")


def _measure_pairs(pairs, items, poses, parts, deadline, cancelled, workers):
    """Measure each pair with ves.cad.fit. Returns the concerns and the pairs left unmeasured.

    A pair that the kernel could not measure is in both, so that nobody takes it for a good one.
    """

    def measure(pair):
        a, b = (items[UUID(i)] for i in pair["instances"])
        folders = [parts.get((i.part_id, i.part_revision)) for i in (a, b)]
        left = deadline - time.monotonic()
        if None in folders:
            return "no_cad_output"
        if left <= 0:
            return "timeout"
        try:
            return measure_fit(
                *folders,
                placement_a=poses[a.instance_id],
                placement_b=poses[b.instance_id],
                timeout_s=left,
                cancelled=cancelled,
            ).result
        except CadError as error:
            if error.code == "cancelled":
                raise
            return error.code

    concerns, unmeasured = [], []
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(measure, pairs))  # In the order of pairs, whichever ends first.
    for pair, fit in zip(pairs, results, strict=True):
        a, b = (items[UUID(i)] for i in pair["instances"])
        if isinstance(fit, str):
            unmeasured.append({"instances": pair["instances"], "reason": fit})
            if fit not in ("no_cad_output", "timeout"):
                concerns.append(
                    {
                        "rule": "not-measured",
                        "instances": pair["instances"],
                        "message": f"{a.slug} and {b.slug} meet, but the CAD kernel could not "
                        f"measure whether they overlap ({fit})",
                        "place": pair["place"],
                    }
                )
        elif fit.overlap_mm3 >= MIN_OVERLAP_MM3:
            inside = fit.state in ("a_inside_b", "b_inside_a")
            inner, outer = (b, a) if fit.state == "b_inside_a" else (a, b)
            message = f"{a.slug} and {b.slug} overlap"
            if inside:
                message = f"{inner.slug} is inside the material of {outer.slug}"
            concerns.append(
                {
                    "rule": "inside-part" if inside else "overlap",
                    "instances": [str(inner.instance_id), str(outer.instance_id)],
                    "message": message,
                    "overlap_mm3": fit.overlap_mm3,
                    "place": fit.overlap_bounds.model_dump(mode="json"),
                }
            )
    return concerns, unmeasured


def check_assembly(
    assembly: Assembly,
    shapes: Mapping[tuple[UUID, int], PartShape],
    output: Path,
    *,
    parts: Mapping[tuple[UUID, int], Path] | None = None,
    accepted: Sequence[Accepted] = (),
    fit_workers: int = 1,
    floating_mm: float = 4.0,
    coincident_mm: float = 0.05,
    tolerance: Tolerance | None = None,
    timeout: float = 600,
    cancelled: Callable[[], bool] | None = None,
    memory_mb: int = MEMORY_MB,
    worker: Path = WORKER,
) -> dict:
    """Write report.json with quality concerns about the visible instances into a new folder.

    parts holds the CAD worker's output folder of each part revision. Pairs without one appear in
    unmeasured_pairs, because a mesh alone cannot tell contact from overlap. A part floats when
    it does not hang together, by gaps of at most floating_mm, with the group of the most surface.

    accepted lists known floating or hidden parts. They move to accepted_concerns, which does not
    mean that they passed. fit_workers is the number of pairs measured at a time. Each takes a
    process with the CAD kernel, so mind the memory.
    """
    _positive(floating_mm=floating_mm, coincident_mm=coincident_mm, timeout=timeout)
    if type(fit_workers) is not int or not 1 <= fit_workers <= MAX_FIT_WORKERS:
        raise ValueError(f"fit_workers must be a whole number from 1 to {MAX_FIT_WORKERS}")
    if unknown := {a.part_id for a in accepted} - {p.part_id for p in assembly.parts}:
        raise ValueError(f"accepted names parts that are not here: {sorted(map(str, unknown))}")
    if len({(a.rule, a.part_id) for a in accepted}) < len(accepted):
        raise ValueError("accepted has two entries for the same rule and part")
    deadline = time.monotonic() + timeout
    tolerance = tolerance or Tolerance()
    items = {i.instance_id: i for i in assembly.instances if i.visible}
    if not items:
        raise ValueError("The assembly has no visible instance to check")
    poses = world_transforms(assembly)
    job = build_job(assembly, shapes, tolerance)
    settings = {
        "schema_version": "ves.quality-settings.v1",
        "units": "mm",
        "floating_mm": floating_mm,
        "coincident_mm": coincident_mm,
        # Two meshes can each miss their surface by the tolerance, so nearer pairs are measured.
        "near_mm": 2 * tolerance.chordal_mm,
        "zero_area_mm2": ZERO_AREA_MM2,
        "poses": {str(i): poses[i].model_dump(mode="json") for i in items},
    }
    output = output.resolve()
    digest = run_worker(
        job,
        output,
        "scan.json",
        {"settings": json.dumps(settings, indent=2, allow_nan=False) + "\n"},
        timeout=timeout,
        worker=worker,
        cancelled=cancelled,
        memory_mb=memory_mb,
    )
    try:
        scan = json.loads((output / "scan.json").read_text("utf-8"))
        slug = {str(k): v.slug for k, v in items.items()}
        concerns, unmeasured = _measure_pairs(
            scan["candidates"], items, poses, parts or {}, deadline, cancelled, fit_workers
        )
        for group in scan["floating"]:
            names, near = [slug[i] for i in group["instances"]], group["nearest"]
            concerns.append(
                {
                    "rule": "floating",
                    "instances": group["instances"],
                    "message": f"{', '.join(names)}: nothing holds it. The nearest part is "
                    f"{slug[near['instance']]}, {near['gap_mm']:.1f} mm away",
                    "nearest": near,
                    "place": group["place"],
                }
            )
        for found in scan["coincident"]:
            if found["same_way_mm2"] >= MIN_SHARED_MM2:
                a, b = found["instances"]
                concerns.append(
                    {
                        "rule": "coincident-faces",
                        "instances": [a, b],
                        "message": f"Faces of {slug[a]} and {slug[b]} lie in one place and look "
                        "the same way",
                        "area_mm2": found["same_way_mm2"],
                        "place": found["place"],
                    }
                )
        for hidden in scan["not_visible"]:
            item = hidden["instance"]
            concerns.append(
                {
                    "rule": "not-visible",
                    "instances": [item],
                    "message": f"{slug[item]}: no line of sight from outside was found",
                    "place": hidden["place"],
                }
            )
        part_names = {str(p.part_id): p.slug for p in job.parts}
        for found in scan["zero_area"]:
            concerns.append(
                {
                    "rule": "zero-area",
                    "instances": found["instances"],
                    "part_id": found["part_id"],
                    "message": f"{part_names[found['part_id']]}: {found['triangles']} triangles "
                    "without area",
                    "place": found["place"],
                }
            )
        for concern in concerns:
            concern["adds"] = ADDS[concern["rule"]]
        concerns, known = _sort_out(concerns, accepted, assembly)
        return _write_report(
            output,
            {
                "schema_version": SCHEMA,
                "status": "done",
                "open_count": len(concerns),
                "accepted_count": len(known),
                "open_concerns": concerns,
                "accepted_concerns": known,
                "unmeasured_pairs": unmeasured,
                "checked_instances": len(items),
                "skipped_instances": len(assembly.instances) - len(items),
                "measured_pairs": len(scan["candidates"]) - len(unmeasured),
                "limits": {
                    "floating_mm": floating_mm,
                    "coincident_mm": coincident_mm,
                    "min_overlap_mm3": MIN_OVERLAP_MM3,
                    "min_shared_mm2": MIN_SHARED_MM2,
                    "zero_area_mm2": ZERO_AREA_MM2,
                    "chordal_mm": tolerance.chordal_mm,
                },
                "blender": BLENDER_VERSION,
                "job_sha256": digest,
            },
        )
    except Exception as error:
        _write_failure(output, digest, "measure", error)
        raise
