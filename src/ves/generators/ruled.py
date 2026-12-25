"""Values that the active build rules give to the generator, and what it does not take from them."""

from __future__ import annotations

from collections.abc import Iterable

from ves.buildrules.rules import Rule, counting, public_rules, takes_place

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

    def gap(self, part: str) -> Gap:
        """Between a part with this role and its neighbours. Without rules the usual one."""
        if not any(r.rule_id == "S1" for r in self.rules):
            return Gap()
        try:
            rule = counting(self.rules, "S1", part, self.vehicle)
        except ValueError as error:  # Two rules that contradict each other. Its text says which.
            raise GeneratorError("rules_contradict", str(error)) from error
        width, (least, most) = rule.check.gap_mm, GAPS_MM
        if not least <= width <= most:
            self._refused[rule.rule_id] = (
                f"A gap of {width:g} mm cannot be built, only {least:g} to {most:g} mm. "
                f"{Gap().width:g} mm was used"
            )
            return Gap()
        entry = self._used.setdefault(
            (rule.rule_id, "gap_mm"),
            {
                "rule_id": rule.rule_id,
                "version": rule.version,
                "field": "gap_mm",
                "value": width,
                "unit": "mm",
                "roles": [],
            },
        )
        entry["roles"] = sorted({*entry["roles"], part})
        return Gap(width, rule.check.tolerance_mm, rule.rule_id)

    def built(self, roles: set[str]) -> None:
        """A part that was left out after all follows no rule."""
        for key, entry in list(self._used.items()):
            entry["roles"] = sorted(roles & set(entry["roles"]))
            if not entry["roles"]:
                del self._used[key]

    def used(self) -> list[dict]:
        """Rules whose value shaped a part, and the roles of those parts."""
        return [self._used[key] for key in sorted(self._used)]

    def not_followed(self) -> list[dict]:
        """Every other active rule for this vehicle, with the reason. None is claimed silently."""
        public = {r.rule_id: r for r in public_rules()}
        named = {rule_id for rule_id, _ in self._used}
        found = []
        for rule in self.rules:
            if rule.vehicle not in (None, self.vehicle) or rule.rule_id in named:
                continue
            of = rule.replaces.rule_id if rule.replaces else rule.rule_id
            reason = self._refused.get(rule.rule_id) or NOT_READ.get(of, ONLY_CHECKED)
            if of == "S1" and rule.rule_id not in self._refused:
                exact = of == rule.rule_id or takes_place(rule, public[of])
                reason = "No part of this vehicle needs it" if exact else ONLY_CHECKED
            found.append({"rule_id": rule.rule_id, "version": rule.version, "reason": reason})
        return found
