"""Heights of a rear view, checked and corrected with details that another view shows too.

Its picture is fitted to the written height of the vehicle, but its lowest line may belong to a part
far ahead, and it may look slightly down. So its heights can be shifted, stretched, and depend on
the place along the vehicle. Details that a side view shows as well tell by how much.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations

import numpy as np
from scipy.stats import chi2

from . import result
from .tilt import MATTERS, OUTLIER, Seen

FEWEST = 3  # Details that must agree.
SPARE = 0.8  # Of them, how many must be left over after the fit, to show a wrong one.
CHANCE = 0.05  # Details that all mean the same edge differ this much or more in one of 20 cases.
MOST_WRONG = 3  # Details that may be left out, and at most one of every four.
# One standard deviation of what is thinkable before any detail is known: millimetres at the bottom
# and at the top, and the slope.
LOOSE = np.array([200.0, 100.0, 0.06])
KNOWN = 1.0  # Degrees; a tilt with a larger error counts as unknown.


@dataclass(frozen=True)
class Shift:
    """True height = shown height + a shift at the bottom and at the top + slope * nearness."""

    view: str
    values: np.ndarray
    spread: np.ndarray  # Their covariance.
    z: tuple[float, float]  # Written bottom and top.
    x: tuple[float, float]  # Ends of the vehicle, toward the viewer.
    middle: float  # Of the details, toward the viewer.
    seen: tuple[Seen, ...]
    used: tuple[str, ...]
    left_out: tuple[str, ...]
    checked: bool  # Enough details agree, with or without a correction.
    corrected: bool
    off: float  # Largest difference to the other views, where it is not checked.

    warning = "shift"
    far_side = False  # Its upper outline is not judged.

    @property
    def suspected(self) -> bool:
        """The details disagree, but do not say how to correct it."""
        return not self.checked and self.off > 0

    @property
    def likely(self) -> bool:
        return self.corrected or self.suspected

    def height(self, shown, low=None, high=None):
        """True height and its error by the shift, for something between two places."""
        low = self.x[0] if low is None else np.maximum(low, self.x[0])
        high = self.x[1] if high is None else np.minimum(high, self.x[1])
        near, spread = (low + high) / 2, np.maximum(high - low, 0) / np.sqrt(12)
        shown = np.asarray(shown, float)
        rows = np.stack(factors(shown, near - self.middle, self.z), axis=-1)
        square = np.einsum("...i,ij,...j->...", rows, self.spread, rows)
        slope = self.values[2] ** 2 + self.spread[2, 2]
        return shown + rows @ self.values, np.sqrt(square + slope * spread**2)

    def settle(self, shown, low=None, high=None):
        """The height to report and its error by the shift."""
        if not self.checked:
            return shown, np.full(np.shape(shown), self.off)
        value, error = self.height(shown, low, high)
        # Nothing to correct at the details, but far from them the view may still be off.
        return (value, error) if self.corrected else (shown, np.hypot(value - shown, error))

    def near_side(self, low, high) -> bool:
        return False

    def data(self) -> result.Shift:
        error = float(np.degrees(np.sqrt(self.spread[2, 2])))
        known = self.checked and error < KNOWN
        details = [s for s in self.seen if s.name in self.used] if self.checked else []
        sign = -1 if self.view == "rear" else 1
        return result.Shift(
            view=self.view,
            bottom_mm=float(self.values[0]) if self.checked else None,
            top_mm=float(self.values[1]) if self.checked else None,
            degrees=float(np.degrees(np.arctan(self.values[2]))) if known else None,
            error_degrees=error if known else None,
            x=span([sign * v for s in details for v in (s.low, s.high)]),
            z=span([s.true for s in details]),
            compared=list(self.used),
            left_out=list(self.left_out),
            checked=self.checked,
            corrected=self.corrected,
        )


def span(values) -> tuple[float, float] | None:
    return (float(min(values)), float(max(values))) if values else None


def factors(shown, near, z):
    up = (shown - z[0]) / (z[1] - z[0])
    return 1 - up, up, np.broadcast_to(near, np.shape(up))


def find_shift(view: str, seen: Sequence[Seen], z, x) -> Shift:
    """What the shared details say about one view. All of `seen` have a true height."""
    seen = tuple(seen)
    middle = float(np.mean([s.middle for s in seen])) if seen else 0.0
    differ = [abs(s.true - s.shown) for s in seen if abs(s.true - s.shown) > doubt(s)]
    fits, count = [], 0
    for count in range(min(MOST_WRONG, len(seen) // 4) + 1):
        if len(seen) - count < FEWEST:
            break
        fits = [
            (kept, solved)
            for kept in combinations(seen, len(seen) - count)
            if (solved := solve(kept, z, middle, SPARE + count))
        ]
        if fits:
            break
    if len(fits) != 1:  # Too few, none agree, or it is open which one is wrong.
        off = max(differ, default=0.0)
        values, spread = np.zeros(3), np.diag(LOOSE**2)
        return Shift(view, values, spread, z, x, middle, seen, (), (), False, False, off)
    kept, (values, spread) = fits[0]
    # Among few details a wrong one can hide. Then the result moves far if it is left out.
    for one in kept:
        (rest, _), *_ = fit(tuple(s for s in kept if s is not one), z, middle)
        spread = spread + np.outer(rest - values, rest - values)
    used = tuple(s.name for s in kept)
    out = tuple(s.name for s in seen if s.name not in used)
    corrected = any(abs(s.true - s.shown) > max(doubt(s), MATTERS) for s in kept)
    return Shift(view, values, spread, z, x, middle, seen, used, out, True, corrected, 0.0)


def doubt(detail: Seen) -> float:
    """How far two views may differ on one detail for no other reason than its edges."""
    return OUTLIER * float(np.hypot(detail.error, detail.true_error))


def solve(details, z, middle, spare):
    """The three values and their covariance, if all details agree and enough are left over."""
    (values, spread), scaled, off = fit(details, z, middle)
    if len(details) - np.trace(scaled @ spread @ scaled.T) < spare:
        return None
    if np.sum(off**2) + np.sum((values / LOOSE) ** 2) > chi2.ppf(1 - CHANCE, len(details)):
        return None
    return values, spread


def fit(details, z, middle):
    """Values and covariance, the factors by their errors, and what each detail is off by those."""
    shown = np.array([s.shown for s in details])
    near = np.array([s.middle for s in details]) - middle
    rows = np.column_stack(factors(shown, near, z))
    wanted = np.array([s.true - s.shown for s in details])
    values = np.zeros(3)
    for _ in range(4):  # Where a detail lies is known only as well as its range is short.
        errors = np.array(
            [np.linalg.norm([s.error, s.true_error, values[2] * s.spread]) for s in details]
        )
        scaled = rows / errors[:, None]
        spread = np.linalg.inv(scaled.T @ scaled + np.diag(LOOSE**-2))
        values = spread @ scaled.T @ (wanted / errors)
    return (values, spread), scaled, (wanted - rows @ values) / errors
