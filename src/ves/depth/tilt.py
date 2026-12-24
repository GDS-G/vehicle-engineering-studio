"""Side views that look slightly down or up, and what that does to the heights in them.

In such a view a thing appears the lower, the nearer it is to the viewer. So the same edge on the
near and the far side of the vehicle shows at two heights, and a height is right only together with
the place across the vehicle. The front view gives both and is taken as true.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from ves.assembly import Contract, Text

from . import result
from .views import FRAMES

MOST = 15.0  # Degrees; beyond it a side view is no side view.
CERTAIN = 3.0  # Standard deviations from zero before heights are corrected.
LIKELY = 2.0  # The same for a warning.
MATTERS = 5.0  # Millimetres over the whole width below which a tilt is left alone.
FEWEST = 5  # Comparisons behind a tilt that nobody stated.
LEAN = 1.5  # Standard deviations by which the tilt may move if one mark is left out.
OUTLIER = 3.0  # Standard deviations.
ART = 5.0  # Millimetres, one standard deviation: ends of the part are never exact in art.
# Where the ends of the outline lie, as a share of half the width: usual place and one standard
# deviation. Tyres and sills reach nearly the full width, but not every part has some.
LOWER, UPPER = (0.7, 0.3), (0.5, 0.3)
UNSURE = 15.0  # Millimetres; a height less certain than this does not check another view.
CENTRAL = 0.1  # Share of the width; what lies nearer to the middle plane is on neither side.


class StatedTilt(Contract):
    """How far a side view looks down (positive) or up, from a person or an AI who measured it."""

    view: Literal["left", "right"]
    degrees: Annotated[float, Field(ge=-MOST, le=MOST, allow_inf_nan=False)]
    error_degrees: Annotated[float, Field(gt=0, le=MOST, allow_inf_nan=False)]
    source: Text


@dataclass(frozen=True)
class Seen:
    """One marked line in a side view, with where it lies toward the viewer (mm)."""

    name: str
    shown: float  # Height by the fit to the written sizes.
    error: float
    low: float
    high: float
    along: float  # Place along the vehicle, toward the viewer of the front view.
    true: float | None = None  # Height in the front view.
    true_error: float = 0.0

    @property
    def middle(self) -> float:
        return (self.low + self.high) / 2

    @property
    def spread(self) -> float:
        return (self.high - self.low) / np.sqrt(12)


@dataclass(frozen=True)
class Tilt:
    """Shown height = true height + a shift at the bottom and at the top - slope * nearness."""

    view: str
    values: np.ndarray  # Shift at the bottom, shift at the top, slope; millimetres and tangent.
    spread: np.ndarray  # Their covariance.
    z: tuple[float, float]  # Written bottom and top.
    y: tuple[float, float]  # Sides of the vehicle, toward the viewer.
    used: tuple[str, ...]
    left_out: tuple[str, ...]
    stated: bool
    corrected: bool
    end: tuple[float, float] | None  # Tilt of the front view and its error, in degrees.

    warning = "tilt"
    far_side = True  # What lies on the upper outline of a view looking down is on the far side.

    @property
    def likely(self) -> bool:
        """Whether to warn of it, even if too little is known to correct it."""
        slope, error = abs(self.values[2]), np.sqrt(self.spread[2, 2])
        return self.corrected or bool(
            slope > LIKELY * error and slope * (self.y[1] - self.y[0]) > 2 * MATTERS
        )

    def data(self) -> result.Tilt:
        slope, error = self.values[2], np.sqrt(self.spread[2, 2])
        return result.Tilt(
            view=self.view,
            degrees=float(np.degrees(np.arctan(slope))),
            error_degrees=float(np.degrees(error)),
            across_mm=float(abs(slope) * (self.y[1] - self.y[0])),
            compared=list(self.used),
            left_out=list(self.left_out),
            stated=self.stated,
            corrected=self.corrected,
            end_view_degrees=self.end[0] if self.end else None,
            end_view_error_degrees=self.end[1] if self.end else None,
        )

    def height(self, shown, low=None, high=None):
        """True height and its error by the tilt, for something between two places.

        The places count toward the viewer. Without them it may lie anywhere across the vehicle.
        """
        low = self.y[0] if low is None else np.maximum(low, self.y[0])
        high = self.y[1] if high is None else np.minimum(high, self.y[1])
        near, spread = (low + high) / 2, np.maximum(high - low, 0) / np.sqrt(12)

        def true(values):
            bottom, top, slope = values
            scale = 1 + (top - bottom) / (self.z[1] - self.z[0])
            return self.z[0] + (shown - self.z[0] - bottom + slope * scale * near) / scale

        value = true(self.values)
        steps = np.array([1.0, 1.0, 1e-3])
        change = [(true(self.values + d) - value) / d.sum() for d in np.diag(steps)]
        square = sum(change[i] * change[j] * self.spread[i, j] for i in range(3) for j in range(3))
        return value, np.sqrt(np.maximum(square, 0) + (self.values[2] * spread) ** 2)

    @property
    def checked(self) -> bool:
        """Whether it is known well enough how far the view is tilted, straight ones included.

        A stated tilt counts by its error too: "straight, give or take 5 degrees" tells nothing.
        """
        reach = np.sqrt(self.spread[2, 2]) * (self.y[1] - self.y[0]) / 2
        return self.corrected or bool(reach <= UNSURE)

    @property
    def suspected(self) -> bool:
        """Likely, but too little is known to correct it."""
        return self.likely and not self.corrected

    def settle(self, shown, low=None, high=None):
        """The height to report and its error by the tilt; like `height`, if that is corrected.

        A tilt that is only likely changes no height, but all that it would change is an error.
        """
        value, error = self.height(shown, low, high)
        if self.corrected:
            return value, error
        return shown, np.hypot(value - shown, error) if self.likely else np.zeros_like(error)

    def near_side(self, low, high) -> bool:
        """Whether something is said to lie on the side toward the viewer."""
        return (low + high) / 2 > CENTRAL * (self.y[1] - self.y[0])


def find_tilt(view: str, seen: Sequence[Seen], twins, z, y, stated: StatedTilt | None):
    """The tilt of one side view, or nothing if there is too little to compare.

    `twins` are pairs of `seen` that have one height.
    """
    tall, width = z[1] - z[0], y[1] - y[0]
    rows = []  # Name, factors of (bottom, top, slope, slope of the end view), value, error, spread.
    for one, two in twins:
        rows.append(
            (one.name, np.array([0, 0, two.middle - one.middle, 0]), one.shown - two.shown,
             np.hypot(one.error, two.error), np.hypot(one.spread, two.spread))
        )  # fmt: skip
    for s in seen:
        if s.true is not None:
            up = np.clip((s.true - z[0]) / tall, 0, 1)
            rows.append(
                (s.name, np.array([1 - up, up, -s.middle, s.along]), s.shown - s.true,
                 np.hypot(s.error, s.true_error), s.spread)
            )  # fmt: skip
    if stated is None and len({name for name, *_ in rows}) < 2:
        return None
    found, spread, off = solve(rows, tall, width, stated)
    good = abs(off) <= OUTLIER
    names = [name for name, *_ in rows]
    used = tuple(dict.fromkeys(n for n, ok in zip(names, good, strict=True) if ok))
    out = tuple(dict.fromkeys(n for n, ok in zip(names, good, strict=True) if not ok))
    if good.sum() > 3:  # Art that agrees worse than it should makes everything less sure.
        spread = spread * max(1.0, float(np.sum(off[good] ** 2) / (good.sum() - 2)))
    error = float(np.sqrt(spread[2, 2]))
    if stated is None:  # One wrong mark must not make a tilt.
        without = [
            solve([r for r in rows if r[0] != name], tall, width, None)[0][2] for name in used
        ]
        moved = max((abs(w - found[2]) for w in without), default=0.0)
        spread = spread * max(1.0, moved / (LEAN * error)) ** 2
        error = float(np.sqrt(spread[2, 2]))
    slope = abs(float(found[2]))
    corrected = (
        (stated is not None or good.sum() >= FEWEST and len(used) > 2 * len(out))
        and np.tan(np.radians(MOST)) >= slope > CERTAIN * error
        and slope * width > MATTERS
    )
    tip = float(np.degrees(np.arctan(found[3]))), float(np.degrees(np.sqrt(spread[3, 3])))
    return Tilt(
        view, found[:3], spread[:3, :3], z, y, used, out, stated is not None, bool(corrected),
        tip if any(s.true is not None for s in seen) else None,
    )  # fmt: skip


def solve(rows, tall: float, width: float, stated: StatedTilt | None):
    """The four values, their covariance, and how many standard deviations each row is off."""
    slope, scale = 0.0, 1.0
    weights, off = np.ones(len(rows)), np.zeros(len(rows))
    for _ in range(40):
        # The outline is taller than the part, and was laid over the written height. In a view that
        # looks down its lower end is the near side, its upper end something behind the middle.
        half = abs(slope) * width / 2
        prior = np.array([half * LOWER[0], -half * UPPER[0], 0.0, 0.0])
        ends = np.hypot(ART, half * np.array([LOWER[1], UPPER[1]]))
        loose = np.array([*ends, 0.15, 0.03])
        factors, values = [np.diag(1 / loose)], [prior / loose]
        if stated:
            error = np.radians(stated.error_degrees)
            factors.append(np.array([[0, 0, 1 / error, 0]]))
            values.append([np.tan(np.radians(stated.degrees)) / error])
        stretch = np.array([1, 1, scale, 1])
        errors = [np.hypot(error, slope * spread) for *_, error, spread in rows]
        for (_, factor, value, *_), error, weight in zip(rows, errors, weights, strict=True):
            factors.append((factor * stretch * np.sqrt(weight) / error)[None])
            values.append([value * np.sqrt(weight) / error])
        matrix, wanted = np.vstack(factors), np.concatenate(values)
        spread = np.linalg.inv(matrix.T @ matrix)
        found = spread @ matrix.T @ wanted
        if rows:
            shown = np.array([factor * stretch @ found for _, factor, *_ in rows])
            off = (np.array([value for _, _, value, *_ in rows]) - shown) / errors
            weights = 1 / (1 + (off / OUTLIER) ** 2) ** 2
        slope, scale = float(found[2]), 1 + (found[1] - found[0]) / tall
    return found, spread, off


def paper_beyond(picture: np.ndarray, points: np.ndarray, slope: float) -> bool:
    """Whether the paper begins at a line, on the side where a tilted view shows the far side."""
    columns, rows = np.clip(np.round(points).astype(int), 0, np.array(picture.shape)[::-1] - 1).T
    steps = np.arange(5, 9)[:, None]
    above, below = (
        np.median(picture[np.clip(rows + way * steps, 0, len(picture) - 1), columns])
        for way in (-1, 1)
    )
    return bool(above > below if slope > 0 else below > above)


def toward(view: str, low, high) -> tuple:
    """A range of project coordinates, or many, counted toward the viewer of a view."""
    return (low, high) if FRAMES[view][2][1] > 0 else (-high, -low)
