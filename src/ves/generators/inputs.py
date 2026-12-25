"""Where generators get their numbers. Everything not in the blueprint is written down here."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field

from ves.assembly import Contract, Finite, Slug
from ves.generators.blueprint import PlacedBlueprint

if TYPE_CHECKING:
    from ves.generators.ruled import Rules

# Whose problem a changed value is: the generator cannot build it, or the blueprint's values
# cannot all be true.
Cause = Literal["generator_limit", "blueprint_contradiction"]


class Assumption(Contract):
    name: Slug
    value: Finite | str
    unit: str
    reason: Annotated[str, Field(min_length=1, max_length=500)]


class Changed(Contract):
    """A blueprint value that could not be used as it is."""

    name: Slug
    given: Finite
    used: Finite
    cause: Cause
    reason: Annotated[str, Field(min_length=1, max_length=500)]


class Skipped(Contract):
    step: Slug
    missing: list[str]
    needed: bool = True  # False when a complete vehicle can do without it.


class MissingInput(Exception):
    """A step cannot run. missing names the blueprint fields that would allow it."""

    def __init__(self, step: str, missing: Sequence[str]):
        super().__init__(f"{step} needs {', '.join(missing)}")
        self.step, self.missing = step, list(missing)


class GeneratorError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class Inputs:
    """Reads one blueprint for one part and records each assumption and skipped step once."""

    def __init__(self, blueprint: PlacedBlueprint):
        if not isinstance(blueprint, PlacedBlueprint):
            raise TypeError("Generators work in the project frame; use placed(blueprint)")
        self.blueprint = blueprint
        self.used: dict[str, float] = {}
        self.rules: Rules | None = None  # The build rules that are active.
        self.relief: dict[str, tuple[float, float, float]] = {}  # Of the built skin.
        self._assumed: dict[str, Assumption] = {}
        self._changed: dict[str, Changed] = {}
        self.skipped: list[Skipped] = []

    @property
    def assumptions(self) -> list[Assumption]:
        return sorted(self._assumed.values(), key=lambda a: a.name)

    @property
    def changed(self) -> list[Changed]:
        return sorted(self._changed.values(), key=lambda c: c.name)

    def find(self, name: str) -> float | None:
        """`length` or `roof_peak.x`. None when the blueprint does not know it."""
        point, _, axis = name.partition(".")
        value = self.blueprint.coordinate(point, axis) if axis else self.blueprint.size(point)
        if value is not None:
            self.used[name] = value
        return value

    def require(self, step: str, *names: str) -> list[float]:
        values = [self.find(n) for n in names]
        if None in values:
            missing = [n for n, v in zip(names, values, strict=True) if v is None]
            raise MissingInput(step, missing)
        return values

    def axles(self, step: str) -> tuple[float, float]:
        """Where the front and the rear axle lie along the vehicle."""
        (wheelbase,) = self.require(step, "wheelbase")
        return wheelbase / 2, -wheelbase / 2

    def assume(self, name: str, value: float | str, reason: str, unit: str = "mm"):
        """For design values that no blueprint field covers."""
        self._assumed[name] = Assumption(name=name, value=value, unit=unit, reason=reason)
        return value

    def get(self, name: str, fallback: float, reason: str) -> float:
        value = self.find(name)
        return self.assume(name, fallback, reason) if value is None else value

    def fit(self, name: str, value: float, reason: str, cause: Cause) -> float:
        """Use another value than `get` returned, and write that down."""
        if name in self.used:
            if abs(value - self.used[name]) > 0.05:
                self._changed[name] = Changed(
                    name=name,
                    given=self.used[name],
                    used=round(value, 2),
                    cause=cause,
                    reason=reason,
                )
        elif name in self._assumed:
            self.assume(name, value, self._assumed[name].reason)
        return value

    def drop(self, names: Iterable[str]) -> None:
        """Assumptions that turned out to shape nothing, because a drawing shows it after all."""
        for name in names:
            self._assumed.pop(name, None)

    def skip(self, step: str, missing: Sequence[str], needed: bool = True):
        self.skipped.append(Skipped(step=step, missing=list(missing), needed=needed))
