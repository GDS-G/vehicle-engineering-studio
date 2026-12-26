"""What a data folder adds to the public rules: its own rules, and accepted deviations.

`decided_by` is kept as stated, not as proven. `by` says who calls, and the caller has to know.

A book is a value: every change gives a new one, so whoever stores it decides how. `load` and
`save` keep it in a file. Nothing is deleted or overwritten; the last version of an ID counts.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, ValidationError, model_validator

from ves.assembly import Contract, Digest, Finite, Reason, Slug, Text, Vec3

from .rules import LOCAL, Decider, Rule, RuleId, Version, order, public_rules, takes_place

FILE = "build-rules.json"
LARGEST = 4 * 1024 * 1024
Who = Literal["person", "ai"]
# Checks that look at one part at a time. The others look at several together, such as at each
# pair, and what lies between the parts of two rules would be left out.
ONE_PART = {
    "seam_width",
    "smooth_edge",
    "flush_seam",
    "seam_depth",
    "valid_solid",
    "sheet_thickness",
}


class RuleError(ValueError):
    """Its message is for a person."""


class StaleRule(RuleError):
    """What a rule would replace has changed since, or another rule replaces it already."""


class Deviation(Contract):
    """What was accepted for one vehicle, although it does not meet a rule.

    From `place` to `sha256` it holds what the finding said; `report.said` gives these fields.
    """

    deviation_id: UUID
    version: Version = 1
    state: Literal["proposed", "active", "withdrawn"] = "active"
    vehicle: Slug
    rule_id: RuleId
    rule_version: Version  # After a change of the rule it has to be accepted again.
    place: Slug | None = None  # Null: the finding names none.
    parts: Annotated[list[Slug], Field(max_length=32)] = []
    value: Finite | None = None  # The worst value that was accepted.
    at_mm: Vec3 | None = None
    middle_mm: Vec3 | None = None  # The middle of a stretch along an edge, and its length.
    length_mm: Finite | None = None
    words: Text | None = None  # What was wrong, if there is no value.
    sha256: Annotated[list[Digest], Field(max_length=500)] = []  # If nothing says where it is.
    reason: Reason
    decided_by: Decider
    on: date


class Book(Contract):
    """Every version of every entry, as far as it could be read.

    A store that cannot read the newest version of an entry has to leave out all of them.
    Otherwise something withdrawn or replaced would apply again.
    """

    schema_version: Literal["ves.buildrules.book.v1"] = "ves.buildrules.book.v1"
    rules: Annotated[list[Rule], Field(max_length=5000)] = []
    deviations: Annotated[list[Deviation], Field(max_length=5000)] = []

    @model_validator(mode="after")
    def check(self):
        for label, items in (
            ("Rule", [(r.rule_id, r.version) for r in self.rules]),
            ("Deviation", [(d.deviation_id, d.version) for d in self.deviations]),
        ):
            last: dict = {}
            for key, version in items:
                # A gap is no fault: a store may leave out an entry that it cannot read.
                if version <= last.get(key, 0):
                    raise ValueError(f"{label} {key} has version {version} twice or out of order")
                last[key] = version
        if public := [r.rule_id for r in self.rules if not r.local]:
            raise ValueError(f"A book holds rules with the letter {LOCAL} only, not {public[0]}")
        return self


def present(book: Book) -> list[Rule]:
    """Every rule that applies or is proposed, in its last version, the public ones first."""
    last = {r.rule_id: r for r in (*public_rules(), *book.rules)}
    return sorted((r for r in last.values() if r.state in ("proposed", "active")), key=order)


def accepted(book: Book, vehicle: str) -> list[Deviation]:
    return in_force(book.deviations, vehicle)


def in_force(deviations: Iterable[Deviation], vehicle: str) -> list[Deviation]:
    """Those of one vehicle whose last version is active."""
    last: dict[UUID, Deviation] = {}
    for d in deviations:
        if d.deviation_id not in last or d.version > last[d.deviation_id].version:
            last[d.deviation_id] = d
    return [d for d in last.values() if d.state == "active" and d.vehicle == vehicle]


def _with_rule(book: Book, rule: Rule) -> Book:
    return Book(rules=[*book.rules, rule], deviations=book.deviations)


def _with_deviation(book: Book, deviation: Deviation) -> Book:
    return Book(rules=book.rules, deviations=[*book.deviations, deviation])


def _local(book: Book, rule_id: str) -> Rule:
    """The last version of a rule of the data folder that can still change."""
    found = [r for r in book.rules if r.rule_id == rule_id]
    if not found:
        raise RuleError(f"There is no rule {rule_id} of this data folder")
    if found[-1].state == "replaced":
        raise RuleError(f"{rule_id} was replaced by {found[-1].replaced_by}")
    if found[-1].state == "withdrawn":
        raise RuleError(f"{rule_id} was withdrawn")
    return found[-1]


def _can_replace(book: Book, rule: Rule) -> None:
    """Refuses what would switch a check off, or leave open which of two rules counts."""
    if rule.replaces is None:
        return
    public = next((r for r in public_rules() if r.rule_id == rule.replaces.rule_id), None)
    if public is None or public.state != "active":
        raise RuleError(f"There is no public rule {rule.replaces.rule_id} that applies")
    if public.version != rule.replaces.version:
        raise StaleRule(f"{public.rule_id} has changed. Read version {public.version} first")
    if not takes_place(rule.model_copy(update={"state": "active"}), public):
        raise RuleError(f"A rule instead of {public.rule_id} needs the same kind of check")
    if rule.parts and public.check and public.check.kind not in ONE_PART:
        raise RuleError(f"{public.rule_id} looks at several parts together. Replace it for all")
    if rule.state != "active":
        return
    for other in present(book):
        if other.rule_id == rule.rule_id or other.vehicle != rule.vehicle:
            continue
        if not takes_place(other, public):
            continue
        if set(other.parts) & set(rule.parts) or not (other.parts or rule.parts):
            raise StaleRule(f"{other.rule_id} replaces {public.rule_id} for the same parts already")


def add_rule(book: Book, by: Who, *, first_free: int = 1, **fields) -> tuple[Book, Rule]:
    """A new rule with the next free ID, at least `first_free`, as when some could not be read.

    What an AI adds stays proposed until a person confirms it.
    """
    number = max((first_free, *(int(r.rule_id[1:]) + 1 for r in book.rules)))
    state = "active" if by == "person" else "proposed"
    rule = Rule(**fields, rule_id=f"{LOCAL}{number}", state=state)
    _can_replace(book, rule)
    return _with_rule(book, rule), rule


def change_rule(book: Book, by: Who, rule_id: str, **fields) -> tuple[Book, Rule]:
    """A new version. An AI can only change what is still proposed.

    A rule can get a check later, but then keeps its kind. Another kind is another rule.
    """
    old = _local(book, rule_id)
    if by != "person" and old.state != "proposed":
        raise RuleError(f"{rule_id} was confirmed. Only a person can change it")
    if fixed := {"rule_id", "version", "state", "replaced_by"} & set(fields):
        raise RuleError(f"This cannot be changed: {', '.join(sorted(fixed))}")
    rule = Rule(**(old.model_dump() | fields | {"version": old.version + 1}))
    if old.check and (rule.check is None or rule.check.kind != old.check.kind):
        raise RuleError(f"{rule_id} keeps its kind of check. Add a new rule instead")
    _can_replace(book, rule)
    return _with_rule(book, rule), rule


def _seen(old: Rule | Deviation, version: int) -> None:
    if old.version != version:
        raise RuleError(f"It was changed since. Read version {old.version} first")


def confirm_rule(book: Book, by: Who, rule_id: str, version: int) -> tuple[Book, Rule]:
    """`version` is the one that the person has read. An AI may have changed it since."""
    old = _local(book, rule_id)
    if by != "person":
        raise RuleError("Only a person can confirm a rule")
    _seen(old, version)
    if old.state != "proposed":
        raise RuleError(f"{rule_id} is not proposed")
    rule = old.model_copy(update={"state": "active", "version": old.version + 1})
    _can_replace(book, rule)
    return _with_rule(book, rule), rule


def replace_rule(book: Book, by: Who, rule_id: str, replaced_by: str) -> tuple[Book, Rule]:
    """Ends a local rule, as when the public page has taken it over."""
    old = _local(book, rule_id)
    if by != "person":
        raise RuleError("Only a person can replace a rule")
    fits = (None, old.vehicle)  # One for a single vehicle cannot end a rule for all.
    active = {r.rule_id for r in present(book) if r.state == "active" and r.vehicle in fits}
    if replaced_by == rule_id or replaced_by not in active:
        raise RuleError(f"There is no other confirmed rule {replaced_by}")
    change = {"state": "replaced", "replaced_by": replaced_by, "version": old.version + 1}
    rule = Rule(**(old.model_dump() | change))
    return _with_rule(book, rule), rule


def withdraw_rule(book: Book, by: Who, rule_id: str) -> tuple[Book, Rule]:
    """Ends a local rule without another one, as when an AI has proposed something wrong."""
    old = _local(book, rule_id)
    if by != "person":
        raise RuleError("Only a person can withdraw a rule")
    rule = old.model_copy(update={"state": "withdrawn", "version": old.version + 1})
    return _with_rule(book, rule), rule


def accept(book: Book, by: Who, **fields) -> tuple[Book, Deviation]:
    """An accepted deviation. What an AI enters stays proposed and covers nothing."""
    state = "active" if by == "person" else "proposed"
    deviation = Deviation(**fields, state=state)
    rule = next((r for r in present(book) if r.rule_id == deviation.rule_id), None)
    if rule is None or rule.version != deviation.rule_version:
        raise RuleError(f"There is no rule {deviation.rule_id} in version {deviation.rule_version}")
    if rule.vehicle not in (None, deviation.vehicle):
        raise RuleError(f"{rule.rule_id} is for another vehicle")
    if any(d.deviation_id == deviation.deviation_id for d in book.deviations):
        raise RuleError("This deviation is there already")
    return _with_deviation(book, deviation), deviation


def settle(
    book: Book,
    by: Who,
    deviation_id: UUID,
    version: int,
    state: str,
    on: date,
    reason: str | None = None,
) -> tuple[Book, Deviation]:
    """Confirms a proposed deviation (`active`), or withdraws one (`withdrawn`), on this day.

    `version` is the one that the person has read.
    """
    found = [d for d in book.deviations if d.deviation_id == deviation_id]
    if not found:
        raise RuleError("There is no such deviation")
    old = found[-1]
    if by != "person":
        raise RuleError("Only a person can confirm or withdraw a deviation")
    _seen(old, version)
    if (old.state, state) not in (
        ("proposed", "active"),
        ("proposed", "withdrawn"),
        ("active", "withdrawn"),
    ):
        raise RuleError(f"A deviation that is {old.state} cannot become {state}")
    change = {"state": state, "on": on, "reason": reason or old.reason}
    deviation = Deviation(**(old.model_dump() | change | {"version": old.version + 1}))
    return _with_deviation(book, deviation), deviation


def load(folder: Path) -> Book:
    path = Path(folder) / FILE
    if not path.exists():
        return Book()
    if path.stat().st_size > LARGEST:
        raise RuleError(f"{FILE} is too large")
    try:
        return Book.model_validate_json(path.read_bytes())
    except ValidationError as error:
        raise RuleError(f"{FILE} cannot be read: {error.errors()[0]['msg']}") from error


def save(folder: Path, old: Book, new: Book) -> None:
    """Writes the book if the file still holds the old one. Not for two writers at one moment."""
    folder = Path(folder)
    place = folder.resolve()
    if any((parent / ".git").exists() for parent in (place, *place.parents)):
        raise RuleError("Rules and deviations of a data folder must stay outside any Git checkout")
    if load(folder) != old:
        raise RuleError("Somebody else has changed the rules. Read them again")
    if new.rules[: len(old.rules)] != old.rules or (
        new.deviations[: len(old.deviations)] != old.deviations
    ):
        raise RuleError("Rules and deviations are added to, never changed or removed")
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{FILE}.part"
    part.write_text(new.model_dump_json(indent=1) + "\n", "utf-8", newline="\n")
    os.replace(part, folder / FILE)
