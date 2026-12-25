"""What differs between two revisions or two vehicle builds of one project. Read only."""

import json
import math
import re
from typing import Any
from uuid import UUID

from ves import rule_job
from ves.assembly import Contract
from ves.contracts import Job, Outline, Snapshot
from ves.jobs import JobService
from ves.service import DomainError, ProjectService

LONG = 300  # Characters of a value that is still shown.


class Change(Contract):
    """before or after is null if it was not there."""

    what: str
    before: Any = None
    after: Any = None


class RevisionChanges(Contract):
    project_id: UUID
    before: int
    after: int
    design: list[Change]


class BuildChanges(Contract):
    """rules is null if one of the builds has no finished rule check. The note says which."""

    project_id: UUID
    before_job_id: UUID
    after_job_id: UUID
    before_revision: int
    after_revision: int
    result: Change
    design: list[Change]
    parts_lost: list[str]
    parts_gained: list[str]
    checks: list[Change]  # Only what differs and was not good both times.
    checks_still_open: list[str]  # Failed or not measured in the same way both times.
    rules: list[Change] | None
    rules_still_not_met: list[str] | None
    note: str


def revisions(service: ProjectService, project_id: UUID, before: int, after: int):
    old, new = (service.get_project(project_id, n) for n in (before, after))
    return RevisionChanges(
        project_id=project_id, before=before, after=after, design=design(old, new)
    )


def builds(jobs: JobService, before: UUID, after: UUID) -> BuildChanges:
    old, new = (_build(jobs, i) for i in (before, after))
    if old.project_id != new.project_id:
        raise DomainError("other_project", "The two builds belong to different projects")
    snapshots = [jobs.projects.get_project(j.project_id, j.base_revision) for j in (old, new)]
    were, are = _parts(old), _parts(new)
    checked = [_rules(jobs, j) for j in (old, new)]
    lacking = [name for name, r in zip(("before", "after"), checked, strict=True) if r is None]
    note = "Nothing here says that a build is right."
    differ, same = _differ(_checks(old), _checks(new), "pass")
    rules, open_rules = (None, None) if lacking else _differ(*checked, "met")
    if open_rules:
        silent = sum(status == "not_checked" for status, _ in open_rules)
        note += f" Rules that were checked in neither build: {silent}."
    if lacking:
        note += f" No finished build-rules-check of the build {' and '.join(lacking)}."
    return BuildChanges(
        project_id=old.project_id,
        before_job_id=before,
        after_job_id=after,
        before_revision=old.base_revision,
        after_revision=new.base_revision,
        result=Change(what="result", before=old.report["result"], after=new.report["result"]),
        design=design(*snapshots),
        parts_lost=[n for n in were if n not in are],
        parts_gained=[n for n in are if n not in were],
        checks=differ,
        checks_still_open=[words for _, words in same],
        rules=rules,
        rules_still_not_met=None
        if open_rules is None
        else [words for status, words in open_rules if status == "not_met"],
        note=note,
    )


def _build(jobs: JobService, job_id: UUID) -> Job:
    job = jobs.get(job_id)
    if job.job_type != "vehicle-build":
        raise DomainError("not_a_vehicle_build", f"A job of type {job.job_type} builds no car")
    if job.status != "succeeded" or not job.report or "result" not in job.report:
        raise DomainError("no_report", f"This build has no report. It is {job.status}", 409)
    return job


# --- The design ----------------------------------------------------------------------------------


def design(old: Snapshot, new: Snapshot) -> list[Change]:
    was, now = (s.model_dump(mode="json") for s in (old, new))
    found = _fields("", was.get("vehicle_spec") or {}, now.get("vehicle_spec") or {})
    lines = [{str(o.outline_id): o for o in s.outlines or []} for s in (old, new)]
    for key in dict.fromkeys([*lines[0], *lines[1]]):
        a, b = (side.get(key) for side in lines)
        if a is None or b is None:
            name = f"outline {(a or b).slug}"
            found.append(Change(what=name, before=_points(a), after=_points(b)))
        elif a != b:
            found += _outline(a, b)
    for key in ("name", "checkpoints", "assembly", "graph"):
        if was.get(key) != now.get(key):
            found.append(Change(what=key, before=_short(was.get(key)), after=_short(now.get(key))))
    return found


def _fields(of: str, was: dict, now: dict) -> list[Change]:
    return [
        Change(what=of + key, before=_short(was.get(key)), after=_short(now.get(key)))
        for key in dict.fromkeys([*was, *now])
        if was.get(key) != now.get(key)
    ]


def _outline(a: Outline, b: Outline) -> list[Change]:
    was, now = (o.model_dump(mode="json") for o in (a, b))
    moved = was.pop("points") != now.pop("points")
    found = _fields(f"outline {b.slug}: ", was, now)
    if moved:
        far = max(_apart(p, a) for p in b.points), max(_apart(p, b) for p in a.points)
        after = f"{_points(b)}, up to {max(far):.1f} mm from the line before"
        found.append(Change(what=f"outline {b.slug}: points", before=_points(a), after=after))
    return found


def _points(outline: Outline | None) -> str | None:
    return None if outline is None else f"{len(outline.points)} points"


def _apart(point, outline: Outline) -> float:
    """From a point to the nearest place on the straight pieces of an outline."""
    ring = list(outline.points)
    pieces = list(zip(ring, ring[1:], strict=False)) + [(ring[-1], ring[0])] * outline.closed
    return min((_to_piece(point, *piece) for piece in pieces), default=math.dist(point, ring[0]))


def _to_piece(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    long = dx * dx + dy * dy
    t = 0 if long == 0 else ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / long
    t = min(max(t, 0), 1)
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def _short(value):
    return "changed, too long to show" if len(json.dumps(value)) > LONG else value


# --- The results ---------------------------------------------------------------------------------


def _parts(job: Job) -> list[str]:
    parts = job.report.get("parts")
    return [p["name"] for p in parts if p.get("built", True)] if isinstance(parts, list) else []


def _checks(job: Job) -> dict[tuple, tuple[str, str]]:
    """Each check by its part and its words before the measured value."""
    found: dict[tuple, tuple[str, str]] = {}
    checks = job.report.get("checks")
    for check in checks if isinstance(checks, list) else []:
        text = re.sub(r"^(Good|Failed|Not measured): ", "", check["sentence"])
        name = re.split(r" is |, worst place| \(", text)[0]
        part = check.get("part")
        key = part, name if part is None else f"{part}: {name}"
        number = sum(k[:2] == key for k in found)
        found[(*key, number)] = check["result"], check["sentence"]
    return found


def _rules(jobs: JobService, build: Job) -> dict[tuple, tuple[str, str]] | None:
    """What the newest finished check of this build found. None without one."""
    with jobs.projects._connect() as db:
        row = db.execute(
            "SELECT id FROM jobs WHERE project_id=? AND job_type=? AND status='succeeded' "
            "AND json_extract(params,'$.build_job_id')=? ORDER BY created_at DESC,id LIMIT 1",
            (str(build.project_id), rule_job.JOB_TYPE, str(build.job_id)),
        ).fetchone()
    if row is None:
        return None
    _, report = rule_job.load(jobs, UUID(row[0]))
    return {(r.rule_id, f"{r.rule_id}: {r.text}"): (r.status, _worst(r)) for r in report.results}


def _worst(result) -> str:
    words = {"met": "met", "not_met": "not met", "not_checked": "not checked"}[result.status]
    words = f"{words}, version {result.version}"
    found = [f for f in result.findings if f.status == result.status]
    measured = [f for f in found if f.status == "not_met" and None not in (f.value, f.limit)]
    if measured:
        worst = max(measured, key=lambda f: abs(f.value - f.limit))
        words += f", worst {worst.value:.4g} {worst.unit} (limit {worst.limit:g})"
    elif found and found[0].reason:
        words += f", {found[0].reason}"
    return words


def _differ(old: dict, new: dict, good: str) -> tuple[list[Change], list[tuple[str, str]]]:
    """What differs, and what is open in the same way both times. What stayed good is left out."""
    changes, same = [], []
    for key in dict.fromkeys([*new, *old]):
        a, b = old.get(key), new.get(key)
        if {r[0] for r in (a, b) if r} == {good}:
            continue
        if a == b:
            same.append((a[0], f"{key[1]}. {a[1]}"))
        else:
            changes.append(Change(what=key[1], before=a and a[1], after=b and b[1]))
    return changes, same
