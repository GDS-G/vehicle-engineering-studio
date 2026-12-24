"""What a build does about each rule. It reports and never rejects."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from ves.assembly import Contract, Digest, Finite, Slug, Text, Vec3

from .book import Deviation
from .rules import Rule, RuleId, Version

Status = Literal["met", "not_met", "not_checked"]
SAME = 1e-6  # Share of a value that is not a change for the worse.


class CheckedPart(Contract):
    name: Slug
    role: Slug
    sha256: Digest


class Accepted(Contract):
    deviation_id: UUID
    version: Version
    reason: Text


class Finding(Contract):
    """One place, one part or one pair of parts. `value` is the worst one measured there."""

    status: Status
    reason: Text | None = None  # Why it was not checked, or what is wrong in words.
    place: Slug | None = None
    parts: Annotated[list[Slug], Field(max_length=32)] = []
    value: Finite | None = None
    unit: Literal["mm", "mm3", "degrees", "percent"] | None = None
    limit: Finite | None = None
    worse: Literal["higher", "lower"] = "higher"
    at_mm: Vec3 | None = None
    spacing_mm: Finite | None = None  # Between measured places. Smaller things can be missed.
    accepted: Accepted | None = None

    @model_validator(mode="after")
    def check(self):
        if self.status == "not_checked" and self.reason is None:
            raise ValueError("What was not checked needs a reason")
        if (self.value is None) != (self.unit is None):
            raise ValueError("A value and its unit belong together")
        if self.accepted and self.status != "not_met":
            raise ValueError("Only what does not meet a rule can be accepted")
        return self


class RuleResult(Contract):
    """The text is that of the version that was used, so an old report stays readable."""

    rule_id: RuleId
    version: Version
    text: Text
    proposed: bool  # Nobody has confirmed the rule yet.
    limits_basis: Literal["decided", "proposed"] | None
    status: Status
    findings: Annotated[list[Finding], Field(min_length=1, max_length=5000)]

    @model_validator(mode="after")
    def check(self):
        if self.status != overall(self.findings):
            raise ValueError("The status of a rule follows from its findings")
        return self


class RuleReport(Contract):
    schema_version: Literal["ves.buildrules.report.v1"] = "ves.buildrules.report.v1"
    vehicle: Slug
    parts: Annotated[list[CheckedPart], Field(max_length=500)]
    rules_sha256: Digest  # Of all rules that were used, with their versions.
    results: Annotated[list[RuleResult], Field(max_length=6000)]

    def counts(self) -> dict[str, int]:
        """How many rules have each status, and how many of `not_met` are accepted as a whole."""
        found = {name: 0 for name in ("met", "not_met", "not_checked", "accepted")}
        for r in self.results:
            found[r.status] += 1
            open_ = [f for f in r.findings if f.status == "not_met" and not f.accepted]
            found["accepted"] += r.status == "not_met" and not open_
        return found


def overall(findings: Sequence[Finding]) -> Status:
    """One place that breaks the rule decides. It is met only if every place was checked."""
    kinds = {f.status for f in findings}
    if "not_met" in kinds:
        return "not_met"
    return "not_checked" if "not_checked" in kinds or not kinds else "met"


def covers(deviation: Deviation, rule: Rule, finding: Finding) -> bool:
    if (deviation.rule_id, deviation.rule_version) != (rule.rule_id, rule.version):
        return False
    same = deviation.place == finding.place and set(deviation.parts) == set(finding.parts)
    if not same or (deviation.value is None) != (finding.value is None):
        return False
    if finding.value is None:
        return True
    more = finding.value - deviation.value
    return (more if finding.worse == "higher" else -more) <= SAME * abs(deviation.value)


def judged(rule: Rule, findings: Sequence[Finding], deviations: Sequence[Deviation]) -> RuleResult:
    done = []
    for finding in findings:
        by = next((d for d in deviations if covers(d, rule, finding)), None)
        if by and finding.status == "not_met":
            mark = Accepted(deviation_id=by.deviation_id, version=by.version, reason=by.reason)
            finding = finding.model_copy(update={"accepted": mark})
        done.append(finding)
    return RuleResult(
        rule_id=rule.rule_id,
        version=rule.version,
        text=rule.text,
        proposed=rule.state == "proposed",
        limits_basis=rule.limits_basis,
        status=overall(done),
        findings=done,
    )


def make_report(
    vehicle: str,
    parts: Sequence[CheckedPart],
    rules: Sequence[Rule],
    measured: Mapping[str, Sequence[Finding]],
    deviations: Sequence[Deviation] = (),
) -> RuleReport:
    """Every rule has a result. One that nobody measured is `not_checked` and says why."""
    if unknown := set(measured) - {r.rule_id for r in rules}:
        raise ValueError(f"Measured for rules that are not used: {', '.join(sorted(unknown))}")
    results = []
    for rule in rules:
        findings = measured.get(rule.rule_id)
        if not findings:
            why = rule.unchecked or "The studio cannot check this yet"
            findings = [Finding(status="not_checked", reason=why)]
        results.append(judged(rule, findings, deviations))
    used = json.dumps([r.model_dump(mode="json") for r in rules], sort_keys=True)
    return RuleReport(
        vehicle=vehicle,
        parts=list(parts),
        rules_sha256="sha256:" + hashlib.sha256(used.encode()).hexdigest(),
        results=results,
    )
