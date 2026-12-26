"""Checks a finished build against the rules. `check_build` is the only entry point.

The CAD kernel runs in a process of its own. A part or a place that cannot be measured is
`not_checked` with the reason; the other checks go on.
"""

from __future__ import annotations

import hashlib
import math
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from ves.generators.measure import MEMORY_LIMIT_BYTES, run_shares

from .book import ONE_PART, Book, accepted, present
from .report import CheckedPart, Finding, RuleReport, make_report, seen
from .rules import Contradiction, Rule, counting, seam_target, takes_place
from .shares import joined, shares
from .subject import Arch, Joint, LeftOut, Subject

TIMEOUT_S = 1800.0
# Which kind of place a check looks at. Those that are not here look at whole parts.
PLACES = {
    "free_opening": "opening",
    "no_way_through": "pillar",
    "seam_width": "seam",
    "flush_seam": "seam",
    "seam_depth": "seam",
    "joint_width": "joint",
    "smooth_edge": "seam",
    "bends_one_way": "edge",
    "falls_between": "slope",
    "ledge_width": "ledge",
}
READY = {*PLACES, "no_shared_volume", "sheet_thickness", "valid_solid", "no_hollow"}
LONGEST = 2000  # Characters of a reason, see `Text`.
MOST = 500  # Findings of one rule in a report. A build has at most as many parts.


def _silent(step: str, done: int, total: int) -> None:
    """Nobody follows the progress."""


def check_build(
    subject: Subject,
    folder: Path,
    book: Book | None = None,
    timeout_s: float = TIMEOUT_S,
    progress: Callable[[str, int, int], None] = _silent,
    log: Path | None = None,
) -> RuleReport:
    """`folder` holds the files of the parts. Raises CadError if the kernel process fails.

    `log` is a file that keeps what the process wrote, such as the time for each pair of parts. It
    is written even if the process fails.
    """
    book, folder = book or Book(), Path(folder)
    rules = [r for r in present(book) if r.vehicle in (None, subject.vehicle)]
    progress("Reading the parts", 0, 2)
    wrong, files = {}, {}
    for part in subject.parts:
        path = folder / part.file
        try:
            digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            wrong[part.name] = "Its file cannot be read"
            continue
        if digest != part.sha256:
            wrong[part.name] = "Its file is not the one that the build names"
        else:
            files[part.name] = str(path.resolve())
    for part in subject.missing:
        wrong[part.name] = said("It was planned but is not in the build", part.reason)
    planned = [*subject.parts, *subject.missing]
    role_of = {p.name: p.role for p in planned}
    # One that is replaced for all parts has no result. The rule that counts instead names it.
    every, rules = rules, []
    findings: dict[str, list[Finding]] = {}
    planned_places = [*subject.places, *subject.left_out]
    about: dict[str, list[str]] = {}  # The names of the places that each rule is about.
    asked = []
    for rule in every:
        kind = PLACES.get(rule.check.kind) if rule.check else None
        names = {p.name for p in planned if not rule.parts or p.role in rule.parts}
        places = [p for p in planned_places if kind and p.kind == kind]
        if kind and rule.check.kind in ONE_PART:
            # The first part of a place is the one it is about, such as the door in its opening.
            # One that was left out without its part can belong to every rule.
            places = [p for p in places if not p.parts or p.parts[0] in names]
        if kind == "joint":
            places = [p for p in places if _between(p, rule.check.between, planned)]
        try:
            if not rule.parts and _replaced(every, rule, "", subject.vehicle):
                continue
            left = {p.role for p in planned if not _replaced(every, rule, p.role, subject.vehicle)}
        except Contradiction as error:
            rules.append(rule)
            findings[rule.rule_id] = [Finding(status="not_checked", reason=str(error))]
            if kind:
                about[rule.rule_id] = [p.name for p in places]
            continue
        rules.append(rule)
        if rule.check is None or rule.check.kind not in READY:
            continue
        if rule.check.kind in ONE_PART:
            own = {n for n in names if role_of[n] in left}
            still = [p for p in places if not p.parts or p.parts[0] in own]
            if (places and not still) or (not kind and names and not own):
                rules.remove(rule)  # Others count for everything that there is.
                continue
            names, places = own, still
        if kind:
            about[rule.rule_id] = [p.name for p in places]
        if kind and not places:
            reason = f"The build states no {kind}"
            if rule.parts:
                reason += f" of: {', '.join(rule.parts)}"
            findings[rule.rule_id] = [Finding(status="not_checked", reason=reason)]
            continue
        if gone := [p for p in places if isinstance(p, LeftOut)]:
            findings[rule.rule_id] = [_unseen(p) for p in gone]
            places = [p for p in places if p not in gone]
            if not places:
                continue
        asked.append(
            {
                "rule_id": rule.rule_id,
                "check": rule.check.model_dump(mode="json"),
                "parts": sorted(names),
                "places": [
                    p.model_dump(mode="json") | _targets(every, rule, p, role_of, subject.vehicle)
                    for p in places
                ],
            }
        )
        if rule.check.kind == "no_shared_volume" and names:
            # A rule for one kind of part is about what that part shares with any other.
            asked[-1] |= {"about": sorted(names), "parts": sorted(role_of)}
            asked[-1]["kinds"] = rule.parts
        if rule.check.kind == "no_hollow":
            asked[-1]["ridges"] = [
                p.model_dump(mode="json")["points"]
                for p in subject.places
                if p.kind == "line" and p.form == "ridge"
            ]
            asked[-1]["arches"] = [
                p.model_dump(mode="json") for p in subject.places if isinstance(p, Arch)
            ]
    request = {
        "parts": [
            {"name": p.name, "role": p.role, "file": files.get(p.name), "wrong": wrong.get(p.name)}
            for p in planned
        ],
        "missing": [p.name for p in subject.missing],
        "asked": asked,
    }
    if asked:
        progress("Measuring the parts", 1, 2)
        with tempfile.TemporaryDirectory(prefix="ves-rules-", ignore_cleanup_errors=True) as name:
            cut = shares(request)
            try:
                made = run_shares(
                    "ves.buildrules.kernel", "rules", cut, Path(name), timeout_s, MEMORY_LIMIT_BYTES
                )
            finally:
                if log is not None:
                    written = [Path(name) / f"rules-{i + 1}" / "rules.log" for i in range(len(cut))]
                    log.write_bytes(b"".join(w.read_bytes() for w in written if w.exists()))
        for rule_id, found in joined(asked, cut, made).items():
            findings[rule_id] = findings.get(rule_id, []) + read(found)
    looked = {rule_id: seen(findings[rule_id], names) for rule_id, names in about.items()}
    progress("Done", 2, 2)
    parts = [CheckedPart(name=p.name, role=p.role, sha256=p.sha256) for p in subject.parts]
    return make_report(
        subject.vehicle,
        parts,
        rules,
        {rule_id: shortened(found) for rule_id, found in findings.items()},
        accepted(book, subject.vehicle),
        subject.missing,
        looked,
        planned_places,
    )


def said(what: str, reason: str) -> str:
    """The reason that the build states, which can be as long as a reason of the report alone."""
    text = f"{what}: {reason}"
    return text if len(text) <= LONGEST else text[: LONGEST - 1] + "\u2026"


def _between(joint: Joint | LeftOut, between: list[list[str]], planned: list) -> bool:
    """Whether a rule is about this joint. One left out without its parts can belong to each."""
    roles = [p.role for name in joint.parts for p in planned if p.name == name]
    one, other = between
    pairs = [roles, roles[::-1]]
    return len(roles) < 2 or any(a in one and b in other for a, b in pairs)


def _targets(rules: list[Rule], rule: Rule, place, role_of: dict, vehicle: str) -> dict:
    """What the gap to each part around a seam has to be, where the rules for both parts count.

    A local rule that replaces none, or is only proposed, says the same for the whole edge.
    """
    if rule.check.kind != "seam_width":
        return {}
    asked = rule.replaces.rule_id if rule.replaces else rule.rule_id
    public = next((r for r in rules if r.rule_id == asked), None)
    if public is None or not (rule is public and not rule.local or takes_place(rule, public)):
        return {}
    own, *others = place.parts
    found = {}
    for name in others:
        # Two rules for the same part contradict each other. Then this rule was left open before.
        target = seam_target(rules, role_of[own], role_of[name], vehicle, asked)
        found[name] = {"gap_mm": target.gap_mm, "tolerance_mm": target.tolerance_mm}
        if [r.rule_id for r in target.rules] != [rule.rule_id]:
            found[name]["words"] = target.words
    return {"targets": found}


def _unseen(place: LeftOut) -> Finding:
    reason = said("The build could not say where this is", place.reason)
    return Finding(status="not_checked", place=place.name, parts=place.parts, reason=reason)


def _replaced(rules: list[Rule], rule: Rule, role: str, vehicle: str) -> bool:
    """Whether another rule counts instead of this one for a part with this role."""
    asked = rule.replaces.rule_id if rule.replaces else rule.rule_id
    public = next((r for r in rules if r.rule_id == asked), None)
    if public is None or not (rule is public or takes_place(rule, public)):
        return False
    return counting(rules, asked, role, vehicle).rule_id != rule.rule_id


def read(found: list[dict]) -> list[Finding]:
    """What cannot be read costs its own rule only, not the report."""
    try:
        return [Finding.model_validate(f) for f in found]
    except ValidationError:
        reason = "The result of the check does not fit a report"
        return [Finding(status="not_checked", reason=reason)]


def shortened(findings: list[Finding]) -> list[Finding]:
    """The worst findings, and for each status one more that says how many were left out."""
    if len(findings) <= MOST:
        return findings
    order = ("not_met", "not_checked", "met")

    def place(finding: Finding):
        known = None not in (finding.value, finding.limit)
        off = abs(finding.value - finding.limit) if known else math.inf
        return order.index(finding.status), -off if finding.status == "not_met" else 0

    findings = sorted(findings, key=place)
    rest = Counter(f.status for f in findings[MOST:])
    return findings[:MOST] + [
        Finding(status=status, reason=f"{number} more like this are not listed one by one")
        for status, number in rest.items()
    ]
