"""Values that the active build rules give to the generator, and what it does not take from them."""

from __future__ import annotations

from collections.abc import Iterable

from ves.buildrules.rules import Rule, public_rules, seam_target, takes_place

from .body_shape import Gap
from .inputs import GeneratorError

# Narrower, the planned skin is not exact enough; wider, the flange behind the edge gets too short.
GAPS_MM = 1.5, 8.0
ROLES = {  # What the build rules call the panels. Every other panel is a `panel`.
    "hood": "hood",
    "trunk": "trunk-lid",
    "front_door": "front-door",
    "rear_door": "rear-door",
    "front_bumper": "front-bumper",
    "rear_bumper": "rear-bumper",
}
NOT_READ = {
    "S3": "It draws no creases or ridges with a radius or size of their own yet",
    "S4": "The rule holds no number that it can read, so the outer sheet of a panel stays 1 mm",
}
NOT_IN_ITS_PLACE = (
    "It does not replace S1, so the gap of S1 was used. A vehicle cannot meet two different gaps"
)
ONLY_CHECKED = "It does not read this rule. Only a check of the finished vehicle can tell"


def role(kind: str | None) -> str:
    """Of a panel, as the build rules call it."""
    return ROLES.get(kind, "panel")


class Rules:
    """The rules of one build. It keeps which of them gave a value, for the report."""

    def __init__(self, rules: Iterable[Rule] = (), vehicle: str | None = None):
        self.vehicle = vehicle
        self.rules = [r for r in rules if r.state == "active"]
        self._used: dict[tuple, dict] = {}
        self._refused: dict[str, str] = {}
        self._counted: dict[str, str] = {}  # For each panel the rules of its gap to the body.
        self._lost: set[str] = set()  # Rules that shaped only parts that were not built.

    def gap(self, part: str, other: str = "body") -> Gap:
        """Between two parts with these roles. Without rules the usual one."""
        if not any(r.rule_id == "S1" for r in self.rules):
            return Gap()
        try:
            target = seam_target(self.rules, part, other, self.vehicle)
        except ValueError as error:  # Two rules that contradict each other. Its text says which.
            raise GeneratorError("rules_contradict", str(error)) from error
        names = " and ".join(r.rule_id for r in target.rules)
        if other == "body":
            self._counted[part] = names
        width, (least, most) = target.gap_mm, GAPS_MM
        if not least <= width <= most:
            for rule in target.rules:
                self._refused[rule.rule_id] = (
                    f"A gap of {width:g} mm cannot be built, only {least:g} to {most:g} mm. "
                    f"{Gap().width:g} mm was used"
                )
            return Gap()
        panels = {part, other} - {"body"}
        for rule in target.rules:
            entry = self._used.setdefault(
                (rule.rule_id, "gap_mm"),
                {
                    "rule_id": rule.rule_id,
                    "version": rule.version,
                    "field": "gap_mm",
                    "value": rule.check.gap_mm,
                    "unit": "mm",
                    "roles": [],
                },
            )
            entry["roles"] = sorted({*entry["roles"], *(panels & set(rule.parts) or panels)})
        return Gap(width, target.tolerance_mm, names, target.words)

    def built(self, roles: set[str]) -> None:
        """A part that was left out after all follows no rule."""
        for key, entry in list(self._used.items()):
            entry["roles"] = sorted(roles & set(entry["roles"]))
            if not entry["roles"]:
                self._lost.add(entry["rule_id"])
                del self._used[key]

    def _instead(self, rule: Rule) -> str:
        """Why a rule for the gap that could be followed was not."""
        if rule.rule_id in self._lost:
            return "It was planned with, but no part with this gap was built"
        others: dict[str, list[str]] = {}
        for part, name in sorted(self._counted.items()):
            if rule.rule_id not in name.split(" and ") and (not rule.parts or part in rule.parts):
                others.setdefault(name, []).append(part)
        if not others:
            return "No part of this vehicle needs it"
        return "Another rule counts instead: " + "; ".join(
            f"{name} for {', '.join(parts)}" for name, parts in sorted(others.items())
        )

    def used(self) -> list[dict]:
        """Rules that a built part was planned with, and the roles of those parts. Whether the
        finished part meets the rule is for its check to say."""
        return [self._used[key] for key in sorted(self._used)]

    def not_followed(self) -> list[dict]:
        """Every other active rule for this vehicle, with the reason. None is claimed silently."""
        public = {r.rule_id: r for r in public_rules()}
        named = {rule_id for rule_id, _ in self._used}
        found = []
        for rule in self.rules:
            followed = rule.rule_id in named and rule.rule_id not in self._refused
            if rule.vehicle not in (None, self.vehicle) or followed:
                continue
            of = rule.replaces.rule_id if rule.replaces else rule.rule_id
            reason = self._refused.get(rule.rule_id) or NOT_READ.get(of, ONLY_CHECKED)
            if of == "S1" and rule.rule_id not in self._refused:
                exact = of == rule.rule_id or takes_place(rule, public[of])
                reason = self._instead(rule) if exact else ONLY_CHECKED
            elif not rule.replaces and rule.check and rule.check.kind == "seam_width":
                reason = self._refused.get(rule.rule_id, NOT_IN_ITS_PLACE)
            found.append({"rule_id": rule.rule_id, "version": rule.version, "reason": reason})
        return found
