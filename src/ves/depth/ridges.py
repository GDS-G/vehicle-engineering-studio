"""Ridges and pressed beads: the line they follow, their width, and whether they stand out.

One picture shows the two sides of a ridge as edges. Its shading shows which way it goes, if it is
known where the light comes from: a raised ridge is brighter on the side toward the light, a pressed
one on the side away from it. How high it is cannot be read from that, so no height is given.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator
from scipy import ndimage

from ves.assembly import Contract, Slug, Text

from . import result
from .guided import SHORTEST, SOFT, Placed, Spot, inside_picture
from .match import DepthError
from .result import Name, Range
from .snap import Edges, Place, normals, resample
from .steps import lifted, snap_open, straightened, swerves
from .views import FRAMES

LIGHTS = {
    "left": (-1, 0), "right": (1, 0), "above": (0, -1), "below": (0, 1),
    "above-left": (-1, -1), "above-right": (1, -1),
    "below-left": (-1, 1), "below-right": (1, 1),
}  # fmt: skip
ACROSS = 0.5  # Share of the light that must come from beside a ridge.
PIECES = 12  # Most pieces of a ridge that are judged one by one.
AGREE = 0.8  # Share of the pieces that must show the same direction.
CLEAR = 4.0  # Mean of the pieces against its own error.
VISIBLE = 0.004  # Least difference of brightness between the two halves, of 1.
BESIDE = 2.0  # Pixels from a found side to the surface beside a ridge; blur and ink lie between.
QUIET = 0.5  # Most shading just beside a ridge, as a share of that inside it.
WIDTHS = 3.0  # Pixels; two pairs of sides whose widths fit equally well leave the ridge open.


class Light(Contract):
    """Where the light of one picture comes from, as seen in the picture."""

    view: Name
    comes_from: Literal[
        "left", "right", "above", "below", "above-left", "above-right", "below-left", "below-right"
    ]
    source: Text  # What shows it, such as "the towers are bright on their upper left side".


class RidgeMark(Contract):
    """The rough middle line of one ridge or bead, and its rough width."""

    name: Slug
    means: Text
    view: Name
    points: Annotated[list[Spot], Field(min_length=2, max_length=100)]
    width_px: Annotated[float, Field(ge=5, le=300)]  # From one side to the other.
    # Between which project coordinates it lies along the direction of view, if that is known.
    depth_mm: Range | None = None
    reach_px: Annotated[float, Field(ge=3, le=60)] = 6.0
    source: Text

    @model_validator(mode="after")
    def check(self):
        if max(np.ptp(self.points, axis=0)) < max(SHORTEST, 2 * self.width_px):
            raise ValueError(f"{self.name} is too short for its width")
        if self.depth_mm and self.depth_mm[0] > self.depth_mm[1]:
            raise ValueError("A range runs from the lower to the higher value")
        return self


def find_ridges(marks, lights, fitted: dict[str, Placed], edges: dict[str, Edges], agreement_mm):
    """The measured ridges, and for the check pictures: view, mark, whether closed, snap, text."""
    shining = {light.view: light for light in lights}
    if len(shining) != len(lights):
        raise DepthError("Each picture has one light")
    if len({mark.name for mark in marks}) != len(marks):
        raise DepthError("Each ridge needs its own name")
    lying: dict[str, Edges] = {}
    found, shown = [], []
    for mark in marks:
        if mark.view not in fitted:
            raise DepthError(f"{mark.name} has a line in the {mark.view} view, which is missing")
        inside_picture(mark, mark.points, fitted[mark.view].view)
        points = np.array(mark.points, float)
        width, height = np.ptp(points, axis=0)
        upright = bool(height > width)
        picture = edges.get(mark.view)
        if upright and picture and mark.view not in lying:
            seen = fitted[mark.view].view
            lying[mark.view] = Edges(seen.picture.T, seen.mm_per_pixel)
        snaps, pair, open_ = [], None, "unmeasured"
        if picture:
            snaps = sides(mark, points, lying[mark.view] if upright else picture, upright)
            pair, open_ = matched(snaps, mark.width_px, upright)
        for snap, side in zip(snaps, ("one side", "other side"), strict=False):
            snap = replace(snap, best=pair[side == "other side"] if pair else None)
            line = snap.best.points if pair else points
            text = f"{mark.name}, {side}: {mark.means}"
            shown.append((mark.view, line.tolist(), False, snap, text))
        light = shining.get(mark.view)
        found.append(measured(mark, pair, open_, light, fitted[mark.view], picture, agreement_mm))
    return found, shown


def sides(mark, points, edges: Edges, upright: bool):
    """Both sides, looked for beside the middle line."""
    order = np.argsort(points[:, 1 if upright else 0])
    line = resample(points[order], False, 8.0) if len(points) > 2 else points[order]
    across = normals(line, closed=False)
    return [
        snap_open(edges, line + move * mark.width_px / 2 * across, mark.reach_px, upright, None)
        for move in (-1, 1)
    ]


def matched(snaps, width: float, upright: bool):
    """The two edges whose distance fits the marked width, if one pair fits best."""
    listed = [[p for p in (s.best, *s.others) if p] if s.status != "faint" else [] for s in snaps]
    pairs = []
    for one in listed[0]:
        for two in listed[1]:
            apart = distances(one, two, upright)
            if apart.min() > 0.3 * width:  # They do not meet.
                pairs.append((abs(float(np.median(apart)) - width), one, two))
    if not pairs:
        return None, "unmeasured"
    pairs.sort(key=lambda p: p[0])
    if len(pairs) > 1 and pairs[1][0] - pairs[0][0] < WIDTHS:
        return None, "ambiguous"
    return pairs[0][1:], None


def common(one: Place, two: Place, upright: bool):
    """Both sides at the same places along the ridge."""
    along = int(upright)
    a, b = (p.points[np.argsort(p.points[:, along])] for p in (one, two))
    low, high = max(a[0, along], b[0, along]), min(a[-1, along], b[-1, along])
    places = np.arange(low, high + 0.5) if high > low else np.array([low])
    return places, *(np.interp(places, p[:, along], p[:, 1 - along]) for p in (a, b))


def distances(one: Place, two: Place, upright: bool) -> np.ndarray:
    """The width at each place, square to the ridge."""
    places, a, b = common(one, two, upright)
    middle = (a + b) / 2
    lean = np.gradient(ndimage.gaussian_filter1d(middle, 5)) if len(places) > 2 else 0.0
    return abs(b - a) / np.hypot(1, lean)


def measured(mark, pair, open_, light, picture: Placed, edges, agreement_mm) -> result.Ridge:
    axes = [axis for axis, _ in FRAMES[mark.view][:2]]
    scale = picture.view.mm_per_pixel * max(axis.scale for axis in picture.fitted.axes)
    data = dict(
        name=mark.name, means=mark.means, source=mark.source, view=mark.view,
        plane="".join("xyz"[a] for a in axes), line=[], width_mm=None, width_range_mm=None,
        edge_error_mm=None, error_mm=None, support=0, swerves=[], open=open_,
        direction=None, direction_support=None, direction_unread=None, height_mm=None,
        light=light.comes_from if light else None, depth_mm=mark.depth_mm,
    )  # fmt: skip
    if not pair:
        return result.Ridge(**(data | {"direction_unread": "sides"}))
    width, height = np.ptp(mark.points, axis=0)
    upright = bool(height > width)
    places, a, b = common(*pair, upright)
    middle = np.column_stack([places, (a + b) / 2])
    middle = middle[:, ::-1] if upright else middle
    wide = distances(*pair, upright) * scale
    exact = float(np.hypot(max(p.error for p in pair), SOFT) * scale)
    direction, share, unread = turned(edges, middle, float(np.median(wide)) / scale, light)
    line, lean, _ = lifted(mark, picture, [], middle)
    flat = [(a, line[:, i]) for i, a in enumerate(axes)]
    return result.Ridge(
        **data
        | dict(
            stretch_mm=max(picture.stretch(a, [v.min(), v.max()]) for a, v in flat),
            line=straightened(line, 0.7 * scale),
            tilt_error_mm=lean,
            width_mm=float(np.median(wide)),
            width_range_mm=tuple(np.percentile(wide, [5, 95]).tolist()),
            edge_error_mm=exact,
            error_mm=float(np.linalg.norm([exact, agreement_mm, lean or 0])),
            support=min(*(p.support for p in pair), 1),
            swerves=[
                s
                for p in pair
                for s in swerves(p, lambda q: lifted(mark, picture, [], q)[0], scale)
            ],
            direction=direction,
            direction_support=share,
            direction_unread=unread,
        )
    )


def turned(edges: Edges, middle: np.ndarray, width: float, light: Light | None):
    """Raised or pressed, the share of the ridge that shows it, or why it cannot be read."""
    if light is None:
        return None, None, "light"
    line = resample(middle, False, 1.0)
    line = line[len(line) // 10 : len(line) - len(line) // 10]  # Its ends are shaded otherwise.
    across = normals(line, closed=False)
    ray = np.array(LIGHTS[light.comes_from], float)
    toward = across @ (ray / np.hypot(*ray))
    if np.median(abs(toward)) < ACROSS:
        return None, None, "light_along"
    reach = width / 2 + max(4.0, 0.3 * width)
    offsets = np.arange(-reach, reach + 0.25, 0.5)
    grid = line[None] + offsets[:, None, None] * across
    values = ndimage.map_coordinates(edges.picture, [grid[..., 1], grid[..., 0]], order=1)
    inside = abs(offsets) <= width / 2 + 1
    # Shading that changes evenly across the ridge comes from the surface around it.
    slope = np.array([np.polyfit(offsets[~inside], v[~inside], 1) for v in values.T])
    values = values - (slope[:, :1] * offsets + slope[:, 1:]).T
    half = values[inside & (offsets > 0)].mean(axis=0) - values[inside & (offsets < 0)].mean(axis=0)
    half = half * np.sign(toward)  # Brighter toward the light.
    inner, beside = against_far(edges.picture, line, across, toward, width)
    if abs(beside) > max(QUIET * abs(inner), VISIBLE):
        return None, None, "flanks"
    count = int(np.clip(len(line) / max(width, 12), 3, PIECES))
    pieces = np.array([p.mean() for p in np.array_split(half, count)])
    mean, error = pieces.mean(), pieces.std(ddof=1) / np.sqrt(count)
    share = float(np.mean(np.sign(pieces) == np.sign(mean)))
    if abs(inner) < VISIBLE or np.sign(mean) != np.sign(inner):  # The background decides.
        return None, share, "unclear"
    if abs(mean) < VISIBLE or abs(mean) < CLEAR * error or share < AGREE:
        return None, share, "unclear"
    return ("raised" if mean > 0 else "pressed"), share, None


def against_far(picture: np.ndarray, line, across, toward, width: float) -> tuple[float, float]:
    """How much brighter the half toward the light is: inside a ridge, and just beside it.

    Both against the surface further out. If only the flat top was marked, its flanks lie beside it
    and carry the shading. They must not pass for the surface around the ridge: that would turn the
    direction round.
    """
    half = width / 2
    offsets = np.arange(0.25, half + max(20.0, 1.5 * width), 0.5)

    def values(side: int) -> np.ndarray:
        grid = line[None] + side * offsets[:, None, None] * across
        places = [grid[..., 1], grid[..., 0]]
        return ndimage.map_coordinates(picture, places, order=1, mode="nearest")

    brighter = ((values(1) - values(-1)) * np.sign(toward)).mean(axis=1)
    far = offsets > half + max(10.0, 0.8 * width)
    slope = np.sum(brighter[far] * offsets[far]) / np.sum(offsets[far] ** 2)
    brighter = brighter - slope * offsets
    beside = (offsets > half + BESIDE) & (offsets <= half + BESIDE - 1 + max(4.0, 0.3 * width))
    return float(brighter[offsets <= half + 1].mean()), float(brighter[beside].mean())
