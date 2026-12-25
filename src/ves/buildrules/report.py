"""What a build does about each rule. It reports and never rejects."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal, get_args
from uuid import UUID

from pydantic import Field, model_validator

from ves.assembly import Contract, Digest, Finite, Slug, Text, Vec3

from .book import Deviation, in_force
from .rules import Replaces, Rule, RuleId, Version
from .subject import LeftOut, Line, MissingPart, Place

Status = Literal["met", "not_met", "not_checked"]
SAME = 1e-6  # Share of a value that is not a change for the worse.
MOST_PARTS = 32  # In one finding.
NEAR_MM = 50.0  # A fault further away than this from the accepted one is another fault.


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
    parts: Annotated[list[Slug], Field(max_length=MOST_PARTS)] = []
    value: Finite | None = None
    unit: Literal["mm", "mm3", "degrees", "percent"] | None = None
    limit: Finite | None = None
    worse: Literal["higher", "lower"] = "higher"
    at_mm: Vec3 | None = None
    middle_mm: Vec3 | None = None  # Of the stretch along an edge that breaks the rule.
    length_mm: Finite | None = None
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
        if self.status != "not_checked" and None not in (self.value, self.limit):
            way = 1 if self.worse == "higher" else -1
            if (way * (self.value - self.limit) > 0) != (self.status == "not_met"):
                raise ValueError("The status does not follow from the value and its limit")
        return self


Seen = Literal["measured", "partly", "not_measured"]


class Places(Contract):
    """The planned places, such as the seams of the doors, by how far they were measured.

    Without it "0 not met" reads as good, even if nobody could look at the places.
    """

    measured: list[Slug] = []  # In whole.
    partly: list[Slug] = []  # Something there could not be measured.
    not_measured: list[Slug] = []


class OpenPlace(Contract):
    """A place that was measured partly or not at all, for a person to read."""

    name: Slug
    kind: Slug
    parts: Annotated[list[Slug], Field(max_length=MOST_PARTS)] = []
    reason: Text


class RuleResult(Contract):
    """The text is that of the version that was used, so an old report stays readable."""

    rule_id: RuleId
    version: Version
    text: Text
    replaces: Replaces | None = None  # The public rule that it counts instead of.
    proposed: bool  # Nobody has confirmed the rule yet.
    limits_basis: Literal["decided", "proposed"] | None
    status: Status
    places: Places | None = None  # None if the rule is not about places of the build.
    findings: Annotated[list[Finding], Field(min_length=1, max_length=5000)]

    @model_validator(mode="after")
    def check(self):
        if self.status != overall(self.findings):
            raise ValueError("The status of a rule follows from its findings")
        if self.status == "met" and self.places and self.places.partly + self.places.not_measured:
            raise ValueError("A rule is met only if all its places were measured")
        return self


class RuleReport(Contract):
    schema_version: Literal["ves.buildrules.report.v1"] = "ves.buildrules.report.v1"
    vehicle: Slug
    parts: Annotated[list[CheckedPart], Field(max_length=500)]
    missing: Annotated[list[MissingPart], Field(max_length=500)] = []  # Planned and not built.
    # Over all rules. A place counts as measured if each rule that looks there could measure it.
    places: Places | None = None
    open_places: Annotated[list[OpenPlace], Field(max_length=400)] = []  # Each one with its reason.
    rules_sha256: Digest  # Of all rules that were used, with their versions.
    results: Annotated[list[RuleResult], Field(max_length=6000)]

    @model_validator(mode="after")
    def check_places(self):
        named = [p.name for p in self.open_places]
        known = [*self.places.partly, *self.places.not_measured] if self.places else []
        if sorted(named) != sorted(known):
            raise ValueError("Each place that was not measured in whole is named with its reason")
        return self

    def counts(self) -> dict[str, int]:
        """How many rules have each status, and in how many of `not_met` nothing is left open."""
        found = {name: 0 for name in ("met", "not_met", "not_checked", "accepted")}
        for r in self.results:
            found[r.status] += 1
            settled = all(f.status == "met" or f.accepted for f in r.findings)
            found["accepted"] += r.status == "not_met" and settled
        return found


def overall(findings: Sequence[Finding]) -> Status:
    """One place that breaks the rule decides. It is met only if every place was checked."""
    kinds = {f.status for f in findings}
    if "not_met" in kinds:
        return "not_met"
    return "not_checked" if "not_checked" in kinds or not kinds else "met"


def seen(findings: Sequence[Finding], places: Sequence[str]) -> dict[str, Seen]:
    """How far each place was measured. One that no finding names was not.

    What is open without a place, such as a part that could not be read, is open for all of them.
    """
    found, everywhere = {}, {False for f in findings if not f.place and f.status == "not_checked"}
    for place in places:
        kinds = {f.status != "not_checked" for f in findings if f.place == place}
        whole = "partly" if False in kinds | everywhere else "measured"
        found[place] = whole if True in kinds else "not_measured"
    return found


def together(rules: Sequence[Mapping[str, Seen]], places: Sequence[str]) -> dict[str, Seen]:
    """The same over all rules. A place at which no rule looks was not measured."""
    found = {}
    for place in places:
        states = {r[place] for r in rules if place in r} or {"not_measured"}
        found[place] = states.pop() if len(states) == 1 else "partly"
    return found


def sorted_by_state(places: Mapping[str, Seen]) -> Places:
    found = {s: [n for n, own in places.items() if own == s] for s in get_args(Seen)}
    return Places(**found)


def open_places(
    planned: Sequence[Place | LeftOut],
    states: Mapping[str, Seen],
    looked: Mapping[str, Mapping[str, Seen]],
    results: Sequence[RuleResult],
) -> list[OpenPlace]:
    """Each place that is not measured in whole, with what the rules say about it."""
    found = []
    for place in planned:
        if states[place.name] == "measured":
            continue
        rules = [r for r in results if place.name in looked.get(r.rule_id, ())]
        still = [f for r in rules for f in r.findings if f.status == "not_checked"]
        # What a rule says without a place, such as that the check failed, is true for each place.
        said_of = [f.reason for f in still if f.place == place.name]
        said_of += [f.reason for f in still if f.place is None]
        why = "No rule looks there yet" if not rules else "The rules that look there say why"
        why = getattr(place, "reason", None) or next(iter(said_of), why)
        parts = [place.part] if isinstance(place, Line) else getattr(place, "parts", [])
        found.append(OpenPlace(name=place.name, kind=place.kind, parts=parts, reason=why))
    return found


def said(finding: Finding, parts: Sequence[CheckedPart]) -> dict:
    """What a deviation keeps of a finding, so that it covers this one and nothing else."""
    kept = {"place": finding.place, "parts": finding.parts, "value": finding.value}
    kept |= {name: getattr(finding, name) for name in ("at_mm", "middle_mm", "length_mm")}
    kept |= {"words": None, "sha256": []}
    if finding.value is None:
        kept["words"] = finding.reason
    if finding.at_mm is None and None in (finding.value, finding.place):
        # Nothing says where the fault is, so only the same files can have the same one.
        own = [p.sha256 for p in parts if not finding.parts or p.name in finding.parts]
        kept["sha256"] = sorted(own)
    return kept


def covers(
    deviation: Deviation, rule: Rule, finding: Finding, parts: Sequence[CheckedPart]
) -> bool:
    if (deviation.rule_id, deviation.rule_version) != (rule.rule_id, rule.version):
        return False
    now = said(finding, parts)
    if set(deviation.parts) != set(now["parts"]) or any(
        getattr(deviation, name) != now[name] for name in ("place", "words", "sha256")
    ):
        return False
    for name in ("value", "at_mm", "middle_mm", "length_mm"):
        before, after = getattr(deviation, name), getattr(finding, name)
        if (before is None) != (after is None):
            return False
    # The worst place of a stretch can jump to its other end, so there the middle counts.
    place = "middle_mm" if finding.middle_mm else "at_mm"
    now_at = getattr(finding, place)
    if now_at and math.dist(getattr(deviation, place), now_at) > NEAR_MM:
        return False
    if finding.length_mm and finding.length_mm > deviation.length_mm + NEAR_MM:
        return False
    if finding.value is None:
        return True
    more = finding.value - deviation.value
    return (more if finding.worse == "higher" else -more) <= SAME * abs(deviation.value)


def judged(
    rule: Rule,
    findings: Sequence[Finding],
    deviations: Sequence[Deviation],
    parts: Sequence[CheckedPart],
    places: Places | None = None,
) -> RuleResult:
    done, left = [], list(deviations)
    for finding in findings:
        by = next((d for d in left if covers(d, rule, finding, parts)), None)
        if by and finding.status == "not_met":
            left.remove(by)  # One accepted fault covers one fault.
            mark = Accepted(deviation_id=by.deviation_id, version=by.version, reason=by.reason)
            finding = finding.model_copy(update={"accepted": mark})
        done.append(finding)
    return RuleResult(
        rule_id=rule.rule_id,
        version=rule.version,
        text=rule.text,
        replaces=rule.replaces if rule.state == "active" else None,
        proposed=rule.state == "proposed",
        limits_basis=rule.limits_basis,
        status=overall(done),
        places=places,
        findings=done,
    )


def make_report(
    vehicle: str,
    parts: Sequence[CheckedPart],
    rules: Sequence[Rule],
    measured: Mapping[str, Sequence[Finding]],
    deviations: Sequence[Deviation] = (),
    missing: Sequence[MissingPart] = (),
    looked: Mapping[str, Mapping[str, Seen]] | None = None,
    planned: Sequence[Place | LeftOut] | None = None,
) -> RuleReport:
    """Every rule has a result. One that nobody measured is `not_checked` and says why.

    Of the deviations only those count that are in force for this vehicle. `looked` has for each
    rule about places how far it measured them, and `planned` all places.
    """
    deviations = in_force(deviations, vehicle)
    if unknown := set(measured) - {r.rule_id for r in rules}:
        raise ValueError(f"Measured for rules that are not used: {', '.join(sorted(unknown))}")
    results, looked = [], looked or {}
    for rule in rules:
        findings = measured.get(rule.rule_id)
        if not findings:
            why = rule.unchecked or "The studio cannot check this yet"
            findings = [Finding(status="not_checked", reason=why)]
        places = sorted_by_state(looked[rule.rule_id]) if rule.rule_id in looked else None
        results.append(judged(rule, findings, deviations, parts, places))
    states = together(list(looked.values()), [p.name for p in planned or ()])
    used = json.dumps([r.model_dump(mode="json") for r in rules], sort_keys=True)
    return RuleReport(
        vehicle=vehicle,
        parts=list(parts),
        missing=list(missing),
        places=None if planned is None else sorted_by_state(states),
        open_places=open_places(planned or (), states, looked, results),
        rules_sha256="sha256:" + hashlib.sha256(used.encode()).hexdigest(),
        results=results,
    )
