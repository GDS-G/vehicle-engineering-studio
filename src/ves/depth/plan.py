"""Closed outlines in the top view, such as a hood, a trunk lid or a roof opening.

The top view is only a guide. Where the front view shows how far such an outline reaches to the
sides, or a side view how far to the front and the back, those places count and the outline is
stretched to them. What does not fit is reported.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from ves.assembly import Contract

from . import result
from .guided import OUTLINE, SHORTEST, SOFT, Placed, Spot
from .match import SAME
from .snap import Snap

# Axis of the plane and direction along it.
ENDS = {"ahead": (0, 1), "behind": (0, -1), "left": (1, 1), "right": (1, -1)}
LAST, LEANING = (
    12,
    0.15,
)  # Pixels at the end of a line, and how far it runs outward for each one up.


class EndLine(Contract):
    """A rough line that runs up, where another picture shows how far a top outline reaches."""

    side: Literal["ahead", "behind", "left", "right"]  # Of the vehicle.
    view: Literal["left", "right", "front", "rear"]
    points: Annotated[list[Spot], Field(min_length=2, max_length=50)]
    pick: Literal["left", "right", "paper"] | None = None  # In that picture.

    def fault(self) -> str | None:
        if (self.side in ("left", "right")) != (self.view in ("front", "rear")):
            return f"The {self.view} view does not show how far an outline reaches {self.side}"
        if np.ptp(self.points, axis=0)[1] < SHORTEST:
            return "An end of a top outline is a line that runs up"
        return None


@dataclass(frozen=True)
class Checked(Placed):
    """The top picture for one outline, with the places of its ends from other pictures."""

    ends: tuple = (None, None)  # For X and Y: shown and true places, rising.
    safe: tuple[bool, bool] = (False, False)  # Whether both ends along that axis are known.

    def to_mm(self, points: np.ndarray) -> np.ndarray:
        placed = super().to_mm(points)
        for axis, pairs in enumerate(self.ends):
            if pairs is not None:
                shown, true = pairs
                beyond = placed[:, axis] - np.clip(placed[:, axis], *shown)
                placed[:, axis] = np.interp(placed[:, axis], shown, true) + beyond
        return placed

    def stretch(self, number: int, places) -> float:
        return 0.0 if number < 2 and self.safe[number] else super().stretch(number, places)


def check_ends(lines, fitted: dict[str, Placed], ring, agreement_mm: float):
    """The ends of a top outline as other pictures show them, and the top picture fitted to them.

    `lines` holds each end line with what was found there, `ring` the outline in millimetres.
    """
    top, found, places = fitted["top"], [], {}
    for line, snap in lines:
        axis, sign = ENDS[line.side]
        picture = fitted[line.view]
        data = dict(
            side=line.side, view=line.view, status=snap.status if snap else "missing",
            chosen_by=None, support=0, place_mm=None, shown_mm=None, error_mm=None, others_mm=[],
            open="unmeasured",
        )  # fmt: skip
        if snap:
            data["others_mm"] = [reach(picture, p, sign) for p in snap.others]
            best = snap.best or max(snap.others, key=lambda p: p.support, default=None)
            data["support"] = min(best.support, 1) if best else 0
        if ring is not None:
            data["shown_mm"] = float(sign * (sign * ring[:, axis]).max())
        if snap and snap.best:
            place = reach(picture, snap.best, sign)
            scale = picture.view.mm_per_pixel * picture.fitted.axes[0].scale
            error = np.hypot(snap.best.error, SOFT) * scale
            error = float(np.linalg.norm([error, agreement_mm, picture.stretch(axis, place)]))
            data |= dict(
                chosen_by="pick" if line.pick else "edge", place_mm=place, error_mm=error, open=None
            )
            if ring is not None:
                own = OUTLINE * top.view.mm_per_pixel * top.fitted.axes[axis].scale
                own = np.linalg.norm([own, agreement_mm, top.stretch(axis, data["shown_mm"])])
                beyond = sign * (data["shown_mm"] - place)
                # A flank that still leans outward where the line ends may not have reached its end.
                allowed = 1 if leans(picture, snap.best, sign) else SAME
                if max(beyond / allowed, -beyond / SAME) > np.hypot(own, error):
                    data["open"] = "conflict"
                places[line.side] = data["shown_mm"], place
        found.append(result.StepEnd(**data))
    if not places:
        return found, top
    ends, safe = [None, None], [False, False]
    for axis, (low, high) in enumerate((("behind", "ahead"), ("right", "left"))):
        if low not in places and high not in places:
            continue
        # An end that nothing else shows stays where the top picture has it.
        kept = float(ring[:, axis].min()), float(ring[:, axis].max())
        pairs = [places.get(side, (own, own)) for side, own in zip((low, high), kept, strict=True)]
        (first, last), (true_first, true_last) = zip(*pairs, strict=True)
        if true_last <= true_first:  # One of the lines cannot mean this outline.
            found = [
                f.model_copy(update={"open": "misplaced"}) if f.side in (low, high) else f
                for f in found
            ]
            continue
        ends[axis] = (first, last), (true_first, true_last)
        safe[axis] = low in places and high in places
    data = {name: getattr(top, name) for name in ("fitted", "knots", "stations", "tilt")}
    return found, Checked(**data, ends=tuple(ends), safe=tuple(safe))


def reach(picture: Placed, place, sign: int) -> float:
    """How far a line that runs up reaches along the vehicle or across it."""
    return float(sign * (sign * picture.to_mm(place.points)[:, 0]).max())


def leans(picture: Placed, place, sign: int) -> bool:
    """Whether a line that runs up reaches farthest at one of its ends, and leans outward there."""
    points = picture.to_mm(place.points)
    points = points[np.argsort(points[:, 1])]
    out, up = sign * points[:, 0], points[:, 1]
    piece = min(LAST * picture.view.mm_per_pixel, np.ptp(up) / 2)
    for end, inner in ((0, up <= up[0] + piece), (-1, up >= up[-1] - piece)):
        rise = np.polynomial.Polynomial.fit(up[inner], out[inner], 1).convert().coef[-1]
        if out[inner].max() >= out.max() and rise * (1 if end else -1) > LEANING:
            return True
    return False


def ends_of(lines: list, snap: Snap | None, fitted: dict[str, Placed], agreement_mm: float):
    ring = fitted["top"].to_mm(snap.best.points) if snap and snap.best else None
    return check_ends(lines, fitted, ring, agreement_mm)
