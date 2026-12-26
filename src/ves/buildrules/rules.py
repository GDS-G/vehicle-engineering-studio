"""The rules as data. The public ones equal docs/vehicle-build-rules.md; see ADR 012."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import resources
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ves.assembly import Contract, Slug, Text

RuleId = Annotated[str, Field(pattern=r"^[A-Z][1-9][0-9]{0,3}$")]
Version = Annotated[int, Field(ge=1, strict=True)]
Limit = Annotated[float, Field(gt=0, le=10_000, allow_inf_nan=False)]
Decider = Literal["owner", "team"]
LOCAL = "L"  # First letter of the rules that only a data folder holds.


class FallsBetween(Contract):
    """The panel falls all the way from one place to another. Without limits only that counts."""

    kind: Literal["falls_between"] = "falls_between"
    longest_mm: Limit | None = None
    flattest_degrees: Limit | None = None


class LedgeWidth(Contract):
    kind: Literal["ledge_width"] = "ledge_width"
    widest_mm: Limit | None = None


class Smooth(Contract):
    """No deeper dent and no sharper kink. A dent is a stretch that bends the wrong way."""

    dent_mm: Limit = 0.05
    kink_degrees: Limit = 0.5


class BendsOneWay(Smooth):
    """Here a stretch of any length counts. For `smooth_edge` it is one shorter than 300 mm."""

    kind: Literal["bends_one_way"] = "bends_one_way"


class SmoothEdge(Smooth):
    kind: Literal["smooth_edge"] = "smooth_edge"


class FreeOpening(Contract):
    """Lines straight down through an opening meet no part above a height that the place states.

    Parts with these roles close the opening and do not count.
    """

    kind: Literal["free_opening"] = "free_opening"
    closed_by: Annotated[list[Slug], Field(max_length=32)] = []
    margin_mm: Limit = 5  # Beside the edge of the opening, where its own rim may stand in.
    spacing_mm: Limit = 20


class NoWayThrough(Contract):
    """Lines from the side always meet metal. A hole smaller than the spacing can be missed."""

    kind: Literal["no_way_through"] = "no_way_through"
    spacing_mm: Limit = 4


class HiddenBy(Contract):
    """What is pressed in or out by more than this lies where these parts cover it."""

    kind: Literal["hidden_by"] = "hidden_by"
    covers: Annotated[list[Slug], Field(min_length=1, max_length=32)]
    pressed_mm: Limit = 1


class SeamWidth(Contract):
    kind: Literal["seam_width"] = "seam_width"
    gap_mm: Limit
    tolerance_mm: Limit


class FlushSeam(Contract):
    """Both skins beside a seam have the same height and the same slope there."""

    kind: Literal["flush_seam"] = "flush_seam"
    step_mm: Limit
    slope_degrees: Limit


Roles = Annotated[list[Slug], Field(min_length=1, max_length=32)]


class SeamDepth(Contract):
    """How far one looks into a seam before a surface comes. Parts of `may_fill` do not count."""

    kind: Literal["seam_depth"] = "seam_depth"
    clear_mm: Limit
    may_fill: Annotated[list[Slug], Field(max_length=32)] = []


class JointWidth(Contract):
    """The gap along each joint between two parts with these roles."""

    kind: Literal["joint_width"] = "joint_width"
    between: Annotated[list[Roles], Field(min_length=2, max_length=2)]
    gap_mm: Limit
    tolerance_mm: Limit
    may_touch: bool = False  # Then a place without a gap is right too.


class SheetThickness(Contract):
    """Sheets are this thick, and the parts of `thicker` are thicker everywhere.

    A role in none of the three lists is `not_checked`, so that a new kind of part is noticed.
    """

    kind: Literal["sheet_thickness"] = "sheet_thickness"
    thick_mm: Limit
    tolerance_mm: Limit
    sheets: Roles
    thicker: Annotated[list[Slug], Field(max_length=32)] = []
    no_metal: Annotated[list[Slug], Field(max_length=64)] = []


class NoSharedVolume(Contract):
    kind: Literal["no_shared_volume"] = "no_shared_volume"
    noise_mm3: Limit = 10  # What the kernel may find where two parts only touch.


class NoHollow(Contract):
    """How far the outer skin sinks below a straight line that lies on it at both ends.

    A line ends where the skin ends. The crest of a stated ridge is no end of a line. Parts of
    `inside` are no outer skin. A role in neither list is `not_checked`, as in `SheetThickness`.
    """

    kind: Literal["no_hollow"] = "no_hollow"
    deepest_mm: Limit
    over_mm: Annotated[float, Field(ge=50, le=1000, allow_inf_nan=False)] = 400
    skin: Roles
    inside: Annotated[list[Slug], Field(max_length=64)] = []


class ValidSolid(Contract):
    kind: Literal["valid_solid"] = "valid_solid"


Check = Annotated[
    FallsBetween
    | LedgeWidth
    | BendsOneWay
    | SmoothEdge
    | FreeOpening
    | NoWayThrough
    | HiddenBy
    | SeamWidth
    | FlushSeam
    | SeamDepth
    | JointWidth
    | SheetThickness
    | NoSharedVolume
    | ValidSolid
    | NoHollow,
    Field(discriminator="kind"),
]


class Replaces(Contract):
    """The public rule that a rule counts instead of, in the version that the person has read."""

    rule_id: RuleId
    version: Version


class Rule(Contract):
    """One version of a rule. A change makes a new version; the old ones are kept."""

    rule_id: RuleId
    version: Version = 1
    state: Literal["proposed", "active", "replaced", "withdrawn"] = "active"
    replaced_by: RuleId | None = None
    # A local rule that counts instead of this public one, for its `parts` or, without, for all.
    replaces: Replaces | None = None
    vehicle: Slug | None = None  # The ID of the only vehicle that it is for. Null: every one.
    decided_by: Decider
    text: Text
    check_text: Text | None = None  # How a person checks it.
    parts: Annotated[list[Slug], Field(max_length=32)] = []  # Roles. Empty: all parts.
    check: Check | None = None
    unchecked: Text | None = None  # Why the studio cannot check it.
    limits_basis: Literal["decided", "proposed"] | None = None

    @model_validator(mode="after")
    def check_whole(self):
        if (self.check is None) != (self.unchecked is not None):
            raise ValueError("A rule has a check, or says why there is none")
        if (self.check is None) != (self.limits_basis is None):
            raise ValueError("limits_basis belongs to a check")
        if (self.state == "replaced") != (self.replaced_by is not None):
            raise ValueError("Only a replaced rule names the one that replaced it")
        if self.replaced_by == self.rule_id:
            raise ValueError("A rule cannot replace itself")
        if self.replaces and (not self.local or self.replaces.rule_id.startswith(LOCAL)):
            raise ValueError("Only a rule of a data folder replaces one, and only a public one")
        if self.vehicle and not self.local:
            raise ValueError("A public rule is for every vehicle")
        return self

    @property
    def local(self) -> bool:
        return self.rule_id.startswith(LOCAL)

    def digest(self) -> str:
        """Of what the rule says. Its number and its state do not count."""
        said = self.model_dump(mode="json", exclude={"version", "state", "replaced_by"})
        for name in ("replaces", "vehicle"):  # Newer than the first digests, which stay.
            if said[name] is None:
                del said[name]
        return "sha256:" + hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()


def order(rule: Rule) -> tuple:
    """Public groups as on the page, then local rules; within a group by number."""
    groups = "TDBS"
    group = rule.rule_id[0]
    return groups.find(group) % 100, group, int(rule.rule_id[1:])


class Contradiction(ValueError):
    """Two confirmed rules say something else for the same parts. Its message is for a person."""


def takes_place(rule: Rule, of: Rule) -> bool:
    """Whether this rule counts instead of that public one, at least for some parts."""
    if rule.state != "active" or not rule.replaces or rule.replaces.rule_id != of.rule_id:
        return False
    # The public rule can have got another kind of check since. Then both count.
    return of.check is None or (rule.check is not None and rule.check.kind == of.check.kind)


def counting(rules: Iterable[Rule], rule_id: str, role: str, vehicle: str | None) -> Rule:
    """The rule that counts for a part with this role where the public rule `rule_id` is asked.

    The one place where this is decided, for the build and for the check. `rules` are those of
    `book.present`, `vehicle` is the ID that `Subject` and `Deviation` hold. A rule for this
    vehicle goes before one for all; among those, a rule for certain parts before one for all.
    An accepted deviation changes nothing here: it lets a fault pass and is no value to build to.
    """
    rules = list(rules)
    public = next((r for r in rules if r.rule_id == rule_id), None)
    if public is None:
        raise ValueError(f"There is no rule {rule_id}")
    levels: dict[tuple[bool, bool], list[Rule]] = {}
    for rule in rules:
        own = rule.vehicle in (None, vehicle) and (not rule.parts or role in rule.parts)
        if own and takes_place(rule, public):
            levels.setdefault((rule.vehicle is not None, bool(rule.parts)), []).append(rule)
    if not levels:
        return public
    first, *more = levels[max(levels)]
    if more:
        names = f"{first.rule_id} and {more[0].rule_id}"
        raise Contradiction(f"{names} both replace {rule_id} for the same parts. Withdraw one")
    return first


@dataclass(frozen=True)
class SeamTarget:
    """How wide the gap between two parts has to be, and the one or two rules that say so."""

    gap_mm: float
    tolerance_mm: float
    rules: tuple[Rule, ...]

    @property
    def words(self) -> str:
        """For a person, such as `4 mm, the mean of L1 (5 mm) and S1 (3 mm)`."""
        named = [f"{r.rule_id} ({r.check.gap_mm:g} mm)" for r in self.rules]
        if len(named) == 1:
            return f"{self.gap_mm:g} mm by rule {self.rules[0].rule_id}"
        return f"{self.gap_mm:g} mm, the mean of {named[0]} and {named[1]}"


def seam_target(
    rules: Iterable[Rule], one: str, other: str, vehicle: str | None, rule_id: str = "S1"
) -> SeamTarget:
    """What counts for the one gap between parts with these two roles.

    The one place where this is decided, for the build and for the check. The order of the roles
    does not matter. Of the two rules that `counting` gives for them, the one with the higher rank
    counts: for this vehicle, then for all vehicles, then public; and among those of a data folder
    one for certain parts before one for all. Two of the same rank give the mean, with the smaller
    tolerance. Raises Contradiction only if two rules say something else for the same part.
    """
    rules = list(rules)
    found = {
        r.rule_id: r for r in (counting(rules, rule_id, role, vehicle) for role in (one, other))
    }

    def rank(rule: Rule) -> tuple[bool, bool, bool]:
        return rule.local, rule.vehicle is not None, bool(rule.parts)

    highest = max(rank(r) for r in found.values())
    chosen = sorted((r for r in found.values() if rank(r) == highest), key=order)
    if len({(r.check.gap_mm, r.check.tolerance_mm) for r in chosen}) == 1:
        chosen = chosen[:1]
    gap = sum(r.check.gap_mm for r in chosen) / len(chosen)
    return SeamTarget(gap, min(r.check.tolerance_mm for r in chosen), tuple(chosen))


def public_rules() -> list[Rule]:
    """The rules of the repository, each in its present version."""
    return [Rule.model_validate(entry["rule"]) for entry in _file()["rules"]]


def public_history() -> dict[str, list[str]]:
    """The digest of every version of each public rule, so that no change goes without one."""
    return {entry["rule"]["rule_id"]: entry["digests"] for entry in _file()["rules"]}


def _file() -> dict:
    return json.loads(resources.files(__package__).joinpath("rules.json").read_text("utf-8"))


def page_rules(page: str) -> dict[str, tuple[str, str | None]]:
    """ID, text and check of every rule in the tables of the page."""
    found = {}
    for line in page.splitlines():
        if not re.match(r"^\| [A-Z][1-9][0-9]* \|", line):
            continue
        rule_id, text, *check = (cell.strip() for cell in line.strip().strip("|").split("|"))
        if rule_id in found or len(check) > 1:
            raise ValueError(f"The page has {rule_id} twice, or with too many columns")
        found[rule_id] = text, check[0] if check else None
    return found
