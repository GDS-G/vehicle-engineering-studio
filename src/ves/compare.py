"""What differs between two revisions or two vehicle builds of one project. Read only."""

import json
import math
import re
from itertools import zip_longest
from typing import Any, Literal
from uuid import UUID

from ves import rule_job
from ves.assembly import Contract
from ves.buildrules.report import RuleResult
from ves.contracts import Job, Outline, Snapshot
from ves.jobs import JobService
from ves.service import DomainError, ProjectService

LONG = 300  # Characters of a value that is still shown.
MOST_NAMED = 5  # Places that a sentence names.
# How the reasons of the rule check say how much was not read.
NUMBER = r"(\d+(?:\.\d+)?)"
AMOUNTS = [
    (rf"\bOnly {NUMBER} of {NUMBER}\b", lambda read, all_: 1 - read / all_ if all_ else 1.0),
    (rf"\b{NUMBER} of (?:its )?{NUMBER}\b", lambda part, all_: part / all_ if all_ else 1.0),
    (rf"\b{NUMBER} more like this\b", lambda more: more),
    (rf"\b[Aa]long {NUMBER} mm\b", lambda length: length),
]
UNSEEN = ("not_measured", "not_checked")
# Where a check found its worst place. That moves with the design, so it is no part of the name.
PLACE = r"(?<= at) (?:\S+@|[xyz] = )?-?[\d.]+(?:, -?[\d.]+)*$"


class Change(Contract):
    """before or after is null if it was not there."""

    what: str
    before: Any = None
    after: Any = None


class StillNotMet(Contract):
    """A rule that neither build meets. The trend goes by its number of places and by the worst one.

    mixed means that one of the two got better and the other worse. not_comparable says in why what
    stands against it: another version of the rule or of VES, or a place that was not looked at this
    time.
    """

    what: str
    trend: Literal["worse", "better", "mixed", "same", "not_comparable"]
    why: str | None = None
    before: str
    after: str


class RevisionChanges(Contract):
    project_id: UUID
    before: int
    after: int
    design: list[Change]


class BuildChanges(Contract):
    """rules is null if one of the builds has no finished rule check. The note says which.

    checked_alike is false if two versions of VES made the two checks, or if that is not known.
    What differs in rules can then come from the program and not from the car.
    """

    project_id: UUID
    before_job_id: UUID
    after_job_id: UUID
    before_revision: int
    after_revision: int
    result: Change
    design: list[Change]
    parts_lost: list[str]
    parts_gained: list[str]
    checks: list[Change]  # What differs, also a good one that is not there any more.
    checks_still_open: list[str]  # Failed or not measured in the same way both times.
    checked_alike: bool | None
    rules: list[Change] | None  # Without those that neither build meets.
    rules_still_not_met: list[StillNotMet] | None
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
    checks = [_rules(jobs, j) for j in (old, new)]
    checked = [None if c is None else c[1] for c in checks]
    lacking = [name for name, r in zip(("before", "after"), checked, strict=True) if r is None]
    note = "Nothing here says that a build is right."
    full = [_full(jobs, j) for j in (old, new)]
    # Both by the same kind of name, or a check of one build would not find itself in the other.
    named = all(_raw(report) for report in full)
    differ, same, fresh = _differ(*(_checks(report, named) for report in full), "pass")
    gone = [n for n in were if n not in are]
    # A lost part takes all its checks along, such as one for each part that it does not touch.
    own = [c for c in differ if c.after is None and c.before.startswith("Good")]
    own = [
        c
        for c in own
        if any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", c.what) for n in gone)
    ]
    if own:
        differ = [c for c in differ if c not in own]
        note += f" Good checks that went with the lost parts: {len(own)}."
    if fresh:
        note += f" Good checks that only the build after has: {fresh}."
    if twice := sum((c.before or "")[:7] == (c.after or "")[:7] == "Failed:" for c in differ):
        note += f" Checks that failed both times, but not alike, are under checks: {twice}."
    alike = None if lacking else _alike(checks[0][0], checks[1][0])
    still = None if lacking else _still_not_met(*checked, alike)
    rules, open_rules, fresh = (None, None, 0) if lacking else _differ(*_named(*checked), "met")
    if fresh:
        note += f" Rules that are met and that only the check of the build after has: {fresh}."
    if open_rules:
        silent = sum(status == "not_checked" for status, _ in open_rules)
        note += f" Rules that were checked in neither build: {silent}."
    for name, report in zip(("before", "after"), full, strict=True):
        if isinstance(short := report.get("shortened"), dict) and short.get("checks"):
            note += f" The build {name} has more checks than its report shows: {short['checks']}."
    if alike is False:
        note += (
            " The rules were checked by different versions, or it is not recorded by which. What "
            "differs in rules can come from the program and not from the car. Check both again."
        )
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
        parts_lost=gone,
        parts_gained=[n for n in are if n not in were],
        checks=differ,
        checks_still_open=[words for _, words in same],
        checked_alike=alike,
        rules=rules,
        rules_still_not_met=still,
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


def _full(jobs: JobService, job: Job) -> dict:
    """The report file of a build. The job keeps a summary, which can lack passed checks."""
    try:
        file = jobs.artifact(job.job_id, job.report["files"]["report"])
        try:
            report = json.loads(b"".join(file))
        finally:
            file.close()
        if isinstance(report["checks"], list):
            return report
    except (DomainError, ValueError, KeyError, TypeError):
        pass
    return job.report


def _raw(report: dict) -> list:
    details = report.get("details")
    raw = details.get("checks") if isinstance(details, dict) else None
    return raw if isinstance(raw, list) else []


def _checks(report: dict, named: bool) -> dict[tuple, tuple[str, str]]:
    """Each check by its part and its name, which stays the same whatever was measured."""
    found: dict[tuple, tuple[str, str]] = {}
    checks = report.get("checks")
    checks = checks if isinstance(checks, list) else []
    # The generator describes its checks in their order, and adds some that have only a sentence.
    raw = _raw(report) if named else []
    for check, own in zip_longest(checks, raw[: len(checks)]):
        part, name = check.get("part"), _name(check["sentence"], own)
        key = part, name if part is None else f"{part}: {name}"
        number = sum(k[:2] == key for k in found)
        found[(*key, number)] = check["result"], check["sentence"]
    return found


def _name(sentence: str, own) -> str:
    title = own.get("check") if isinstance(own, dict) else None
    if isinstance(title, str) and title:
        for name in (title, title.partition(": ")[2]):
            if name and name in sentence:
                return re.sub(PLACE, "", name).removesuffix(" at")
    text = re.sub(r"^(Good|Failed|Not measured|Missing): ", "", sentence)
    text = re.split(r" is |, worst place| \(|, at [xyz] |: asked |[.;] ", text)[0]
    return re.sub(PLACE, "", text).removesuffix(" at")


def _rules(jobs: JobService, build: Job) -> tuple[dict | None, dict[str, RuleResult]] | None:
    """Who made the newest finished check of this build, and what it found. None without one."""
    newest = rule_job.newest_check(jobs, build)
    if newest is None:
        return None
    job, report = rule_job.load(jobs, newest)
    return (job.report or {}).get("checked_by"), {r.rule_id: r for r in report.results}


def _named(old: dict[str, RuleResult], new: dict[str, RuleResult]) -> list[dict]:
    """Status and words of each rule, by the same name on both sides if its text was changed."""
    names = {r.rule_id: (r.rule_id, f"{r.rule_id}: {r.text}") for r in (old | new).values()}
    return [{names[i]: (r.status, _worst(r)) for i, r in side.items()} for side in (old, new)]


def _still_not_met(
    old: dict[str, RuleResult], new: dict[str, RuleResult], alike: bool
) -> list[StillNotMet]:
    """Takes them out of both, so that they stand in one list only."""
    found = []
    for rule_id in [i for i in new if i in old]:
        a, b = old[rule_id], new[rule_id]
        if a.status == b.status == "not_met":
            trend, why = _trend(a, b)
            if not alike:
                trend, why = "not_comparable", "Different versions of VES made the two checks"
            found.append(
                StillNotMet(
                    what=f"{rule_id}: {b.text}",
                    trend=trend,
                    why=why,
                    before=_worst(a),
                    after=_worst(b),
                )
            )
            del old[rule_id], new[rule_id]
    return found


def _trend(old: RuleResult, new: RuleResult) -> tuple[str, str | None]:
    if old.version != new.version:
        return "not_comparable", "The two checks used different versions of the rule"
    was, now = _faults(old), _faults(new)
    # As exact as the numbers that are shown. What is not there any more has no fault.
    pairs = [(was.get(k, 0.0), now.get(k, 0.0)) for k in {**was, **now}]
    worse, better = any(b > a for a, b in pairs), any(b < a for a, b in pairs)
    if blind := _not_seen_again(old, new):
        # A fault that nobody could look for again is not gone.
        why = f"Not looked at this time: {'; '.join(blind[:MOST_NAMED])}"
        if (more := len(blind) - MOST_NAMED) > 0:
            why += f"; {more} more"
        return "worse" if worse else "not_comparable", why
    if worse and better:
        return "mixed", None
    return "worse" if worse else "better" if better else "same", None


def _alike(old: dict | None, new: dict | None) -> bool:
    """Whether one program made both checks. What is not known is not the same."""
    return bool(old) and old == new and None not in old.values()


def _unread(finding) -> tuple[str, float]:
    """The reason without its amount, and how much was not read. All other numbers stay in it."""
    reason = finding.reason or ""
    for pattern, amount in AMOUNTS:
        if found := re.search(pattern, reason):
            numbers = [float(n) for n in found.groups()]
            return reason[: found.start()] + "#" + reason[found.end() :], amount(*numbers)
    return reason, 1.0


def _not_seen_again(old: RuleResult, new: RuleResult) -> list[str]:
    """What was not checked now although it was before, or more of it, or for another reason.

    The place and parts alone say too little: a part often has one thing that nobody can check, and
    that must not hide that the whole part is lost now.
    """

    def where(f):
        return f.place, *sorted(f.parts)

    def amounts(result):
        found = {}
        for f in result.findings:
            if f.status == "not_checked":
                text, amount = _unread(f)
                found.setdefault((where(f), text), []).append((amount, f))
        return found

    def looked(result):
        return {where(f) for f in result.findings if f.status != "not_checked" and any(where(f))}

    def largest(entries):
        return sorted((amount for amount, _ in entries), reverse=True)

    before, lost = amounts(old), looked(old) - looked(new)
    blind = []
    for key, entries in amounts(new).items():
        pairs = zip_longest(largest(before.get(key, [])), largest(entries), fillvalue=0.0)
        if key[0] in lost or any(now > was for was, now in pairs):
            f = entries[0][1]
            names = ", ".join(n for n in (f.place, " and ".join(f.parts)) if n)
            blind.append(names or f.reason)
    return list(dict.fromkeys(blind))


def _faults(result: RuleResult) -> dict[str, float]:
    """The number of open places, and for each unit how far the worst lies beyond its limit."""
    found = {"": 0.0}
    for f in result.findings:
        if f.status == "not_met" and f.accepted is None:
            found[""] += 1
            if None not in (f.value, f.limit):
                unit = f"{f.unit} {f.worse}"
                beyond = float(f"{abs(f.value - f.limit):.4g}")
                found[unit] = max(found.get(unit, 0.0), beyond)
    return found


def _worst(result: RuleResult) -> str:
    words = {"met": "met", "not_met": "not met", "not_checked": "not checked"}[result.status]
    words = f"{words}, version {result.version}"
    found = [f for f in result.findings if f.status == result.status]
    if result.status == "not_met":
        words += f", places: {len(found)}"
        if accepted := sum(f.accepted is not None for f in found):
            words += f" ({accepted} accepted)"
    measured = [f for f in found if f.status == "not_met" and None not in (f.value, f.limit)]
    if measured:
        worst = max(measured, key=lambda f: abs(f.value - f.limit))
        words += f", worst {worst.value:.4g} {worst.unit} (limit {worst.limit:g})"
    elif found and found[0].reason:
        words += f", {found[0].reason}"
    return words


def _differ(old: dict, new: dict, good: str) -> tuple[list[Change], list[tuple[str, str]], int]:
    """What differs, what is open in the same way both times, and how many good ones are new.

    What stayed good is left out. A good one that is gone is a change: nobody looked again.
    """
    changes, same, fresh = [], [], 0
    for key in dict.fromkeys([*new, *old]):
        a, b = old.get(key), new.get(key)
        if b and b[0] == good and (a is None or a[0] == good):
            fresh += a is None
            continue
        if a == b or (a and b and a[0] == b[0] and a[0] in UNSEEN):
            same.append((b[0], f"{key[1]}. {b[1]}"))
        else:
            changes.append(Change(what=key[1], before=a and a[1], after=b and b[1]))
    return changes, same, fresh
