"""The job that checks the parts of a finished vehicle build against the build rules. See ADR 012.

ves.buildrules measures and judges. This hands it the files of the build, with the rules as they
were at submission, and reads the report back. A rule that is not met never fails the job.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import tempfile
from collections import Counter
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError

from ves import __version__
from ves.assembly import Contract
from ves.buildrules.book import Book, Deviation
from ves.buildrules.report import RuleReport, RuleResult
from ves.buildrules.subject import Subject
from ves.contracts import (
    AcceptDeviation,
    BuildRulesReport,
    Job,
    NumberedFinding,
    PartRole,
    RuleFindings,
    RuleSummary,
)
from ves.rule_store import DEVIATION, RULE, RuleStore
from ves.service import DomainError, validation_reasons

JOB_TYPE = "build-rules-check"
SUBJECT, REPORT = "subject.json", "rule-report.json"
MOST_REASONS = 5  # For each rule in the overview.

CHECKING = ("buildrules", "cad", "generators")  # The code that measures for a check.
PACKAGES = ("build123d", "cadquery-ocp-novtk", "numpy", "scipy")


class BuildRulesParams(Contract):
    """A vehicle-build job of the same project that succeeded."""

    build_job_id: UUID


@lru_cache(maxsize=1)
def checker() -> dict[str, str | None]:
    """What makes a check: two checks of one build by the same checker find the same.

    code is the digest of all code that a check can run, because the version of VES stays the same
    for long. Rather too much of it than too little: a difference that is none costs a second check,
    one that is not seen makes the program's change look like the car's. null means not known.
    """
    root, said = Path(__file__).parent, hashlib.sha256()
    files = [f for name in CHECKING for f in sorted((root / name).rglob("*.py"))]
    files += [root / name for name in ("assembly.py", "outline.py", "process.py", "rule_job.py")]
    for file in files:
        said.update(f"{file.relative_to(root).as_posix()}\n".encode())
        said.update(file.read_bytes().replace(b"\r\n", b"\n"))
    found: dict[str, str | None] = {"ves": __version__, "code": f"sha256:{said.hexdigest()}"}
    for name in PACKAGES:
        try:
            found[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            found[name] = None
    return found


def freeze(params: BuildRulesParams, db, project_id: str) -> dict:
    """What the worker gets: the files of the build and the rules as they are now."""
    row = db.execute(
        "SELECT job_type,status,artifacts,base_revision FROM jobs WHERE id=? AND project_id=?",
        (str(params.build_job_id), project_id),
    ).fetchone()
    if row is None:
        raise DomainError("not_found", "The project has no such vehicle build", 404)
    if row[:2] != ("vehicle-build", "succeeded"):
        raise DomainError("no_finished_build", "This job is not a finished vehicle build", 409)
    files = {a["name"]: a["artifact_id"] for a in json.loads(row[2] or "[]")}
    if SUBJECT not in files:
        message = "This build does not say what its parts are. Build the vehicle again"
        raise DomainError("no_part_list", message, 409)
    kept, _, unreadable = RuleStore._read(db)
    book = Book(rules=kept[RULE], deviations=kept[DEVIATION])
    return {
        "files": files,
        "revision": row[3],
        "book": book.model_dump(mode="json"),
        "unreadable": unreadable,
    }


def check(context) -> dict:
    """Worker."""
    from ves.buildrules.check import check_build
    from ves.cad.report import CadError
    from ves.jobs import JobFailure

    given = context.frozen
    try:
        subject = Subject.model_validate_json(context.artifact(given["files"][SUBJECT]))
        book = Book.model_validate(given["book"])
    except ValidationError as error:
        raise JobFailure("invalid_input", validation_reasons(error)) from error
    except DomainError as error:
        raise JobFailure(error.code, error.message) from error
    with tempfile.TemporaryDirectory(dir=context.output.parent, ignore_cleanup_errors=True) as name:
        for part in subject.parts:
            # A file that is missing or damaged stays away, and the report names its part.
            if found := given["files"].get(part.file):
                try:
                    data = context.artifact(found)
                except DomainError as error:
                    print(f"{part.file}: {error.message}", file=sys.stderr)  # Goes to worker.log.
                    continue
                (Path(name) / part.file).write_bytes(data)
        try:
            report = check_build(subject, Path(name), book, context.timeout_s, context.progress)
        except CadError as error:
            raise JobFailure(error.code, error.message) from error
    context.output.mkdir()
    (context.output / REPORT).write_text(report.model_dump_json(), encoding="utf-8")
    return {
        "build_job_id": str(context.params.build_job_id),
        "build_revision": given["revision"],
        "vehicle": report.vehicle,
        "counts": counts(report),
        "checked_by": checker(),
        "unreadable": given["unreadable"][:100],
    }


# --- Reading the report --------------------------------------------------------------------------


def newest_check(jobs, build: Job) -> UUID | None:
    """The last rule check of a vehicle build that ran to its end."""
    with jobs.projects._connect() as db:
        row = db.execute(
            "SELECT id FROM jobs WHERE project_id=? AND job_type=? AND status='succeeded' "
            "AND json_extract(params,'$.build_job_id')=? ORDER BY created_at DESC,id LIMIT 1",
            (str(build.project_id), JOB_TYPE, str(build.job_id)),
        ).fetchone()
    return None if row is None else UUID(row[0])


def load(jobs, job_id: UUID) -> tuple[Job, RuleReport]:
    job = jobs.get(job_id)
    if job.job_type == "vehicle-build":
        newest = newest_check(jobs, job)
        there = f"Its newest finished check is {newest}" if newest else "It has no finished one yet"
        message = f"This is the ID of a vehicle build. Give the ID of its {JOB_TYPE} job. {there}"
        raise DomainError("not_a_rule_check", message)
    if job.job_type != JOB_TYPE:
        raise DomainError("not_a_rule_check", f"A job of type {job.job_type} checks no rules")
    if job.status != "succeeded":
        raise DomainError("no_report", f"This check has no report. It is {job.status}", 409)
    file = jobs.artifact(job_id, REPORT)
    try:
        return job, RuleReport.model_validate_json(b"".join(file))
    except ValidationError as error:
        raise DomainError(
            "report_unreadable", "The report comes from another build of VES"
        ) from error
    finally:
        file.close()


def _broken(result: RuleResult) -> list[str]:
    """What is not met: each place or part once, with its worst value. The worst comes first."""
    groups: dict[tuple, list] = {}
    for f in result.findings:
        if f.status == "not_met":
            groups.setdefault((f.place, tuple(f.parts), f.reason), []).append(f)

    def beyond(f):
        return -1.0 if None in (f.value, f.limit) else abs(f.value - f.limit)

    def numbers(reason, unit):
        """Those with the unit. A bare number can be anything, such as a number of places."""
        return [float(n) for n in re.findall(rf"(\d+(?:\.\d+)?) ?{unit}\b", reason)]

    found = []
    for (place, parts, reason), group in groups.items():
        still = [f for f in group if f.accepted is None]
        worst = max(still or group, key=beyond)
        value, limit, unit, reason = worst.value, worst.limit, worst.unit, reason or ""
        words = []
        if value is not None and not (
            told := any(
                n != limit and math.isclose(n, abs(value), rel_tol=0.005)
                for n in numbers(reason, unit)
            )
        ):
            words.append(f"worst {value:.4g} {unit}")
        if None not in (value, limit) and not (told and limit in numbers(reason, unit)):
            words.append(f"limit {limit:g} {unit}")
        if len(group) > 1:
            words.append(f"places: {len(group)}")
        if accepted := sum(f.accepted is not None for f in group):
            words.append(f"accepted: {accepted}")
        names = [n for n in (place, " and ".join(parts)) if n]
        if all(name in reason for name in parts):  # Also if it names no part at all.
            names = [place] if place and place not in reason else []
        said = ": ".join(p for p in (", ".join(names), ", ".join(words)) if p)
        order = not still, -beyond(worst)  # What a person accepted comes last.
        found.append((order, ". ".join(p for p in (said, reason) if p)))
    return [text for _, text in sorted(found, key=lambda f: f[0]) if text]


def summary(result: RuleResult, measured: bool = False) -> RuleSummary:
    """measured puts places, parts and values into the reasons. The window has its own way."""

    def count(status):
        return sum(f.status == status for f in result.findings)

    kinds = ("not_checked",) if measured else ("not_checked", "not_met")
    texts = Counter(f.reason for f in result.findings if f.status in kinds and f.reason)
    reasons = [text for text, _ in texts.most_common(MOST_REASONS)]
    if measured:
        reasons = [*_broken(result)[: MOST_REASONS - bool(reasons)], *reasons]
    return RuleSummary(
        rule_id=result.rule_id,
        version=result.version,
        text=result.text,
        replaces=result.replaces,
        proposed=result.proposed,
        limits_basis=result.limits_basis,
        status=result.status,
        places=result.places,
        met=count("met"),
        not_met=count("not_met"),
        accepted=sum(f.accepted is not None for f in result.findings),
        not_checked=count("not_checked"),
        reasons=reasons[:MOST_REASONS],
    )


def counts(report: RuleReport) -> dict[str, int]:
    """Only rules that a person confirmed. What is still proposed is counted on its own."""
    active = [r for r in report.results if not r.proposed]
    found = report.model_copy(update={"results": active}).counts()
    return found | {"proposed": len(report.results) - len(active)}


def overview(jobs, job_id: UUID, measured: bool = False) -> BuildRulesReport:
    job, report = load(jobs, job_id)
    return BuildRulesReport(
        job_id=job_id,
        parts=[PartRole(name=part.name, role=part.role) for part in report.parts],
        missing=report.missing,
        places=report.places,
        open_places=report.open_places,
        rules=[summary(result, measured) for result in report.results],
        # A check from before proposed rules were counted on their own is counted again.
        **{k: v for k, v in job.report.items() if k not in ("checked_by", "counts")},
        counts=counts(report),
    )


def findings(jobs, job_id: UUID, rule_id: str, limit: int) -> RuleFindings:
    """What is open comes first. The number of a finding is its place in the report."""
    _, report = load(jobs, job_id)
    result = next((r for r in report.results if r.rule_id == rule_id), None)
    if result is None:
        raise DomainError("not_found", "The report has no such rule", 404)
    order = ("not_met", "not_checked", "met")
    numbered = sorted(
        enumerate(result.findings),
        key=lambda n: (n[1].accepted is not None, order.index(n[1].status)),
    )
    return RuleFindings(
        rule=summary(result),
        findings=[NumberedFinding(number=n, finding=f.model_dump()) for n, f in numbered[:limit]],
        not_listed=max(0, len(numbered) - limit),
    )


def accept(jobs, rules: RuleStore, project_id: UUID, request: AcceptDeviation) -> Deviation:
    """The finding comes from the stored report and never from the client."""
    _, report = load(jobs, request.job_id)
    return rules.accept(project_id, report, request)
