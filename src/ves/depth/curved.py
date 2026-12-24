"""Lines on a surface that curves both ways, such as the nose, the tail or a side with a crown.

The side view shows how far the nose reaches at each height, the top view how far it reaches at each
place across. Each is the outermost place only, so each alone puts a lamp at the corner too far
forward. Together they give the place: what the one view falls back is taken off the other.
"""

from __future__ import annotations

import numpy as np

from . import result
from .match import SAME
from .views import FRAMES

SPOTS = 48  # Points along a line.
# How far the crown of a panel may differ at its other end (one standard deviation): by this share
# of the crown itself, and of the distance from its highest place.
CROWN, FLANK = 0.5, 0.04
INSET = 0.05  # Share of the width at each end of an edge that is left out.


def join(view: str, closed: bool, outline, surfaces, fitted, slack: dict) -> list[result.StepLine]:
    """For each side of a step that two outer edges show, its line in three directions.

    `slack` says for each view how far past its marked edge a place may lie, in millimetres.
    """
    if not outline:
        return []
    axis, sign = FRAMES[view][2]
    flat, up = (number for number, _ in FRAMES[view][:2])
    spots, found = spread(np.array(outline, float), closed), []
    for side in dict.fromkeys(s.side for s in surfaces):
        edges = [
            s
            for s in surfaces
            if s.side == side and s.open is None and s.between is None and s.outermost
        ]
        rises = "xyz"[up]
        pairs = [(a, b) for a in edges for b in edges if a.along == rises and b.along != rises]
        if not pairs:
            continue
        first, second = min(pairs, key=lambda pair: sum(s.error_mm for s in pair))
        falls, errors, tips = [], [], []
        for edge, places in ((first, spots[:, 1]), (second, spots[:, 0])):
            along, depth = np.array(edge.profile).T
            fitting = fitted[edge.view].fitted
            which = next(i for i, a in enumerate(fitting.axes) if a.number == axis)
            tip = max(sign * v for v in fitting.axes[which].move(fitting.size[which]))
            fall = tip - sign * np.interp(places, along, depth)
            room = slack[edge.view]
            missing = (places < along[0] - room) | (places > along[-1] + room)
            for low, high in edge.steep:
                missing |= (places > low) & (places < high)
            tips.append(tip)
            falls.append(np.where(missing, np.nan, np.maximum(fall, 0)))
            errors.append(edge.error_mm)
        known = np.isfinite(falls[0] + falls[1])
        if not known.any():
            continue
        depth = sign * (tips[0] - falls[0] - falls[1])
        # A corner like that of a box lies farther out by the smaller fall, a round one farther in.
        doubt = np.minimum(*falls) / 2
        error = np.sqrt(np.square(errors).sum() + doubt**2)
        points = np.empty((len(spots), 3))
        points[:, axis], points[:, flat], points[:, up] = depth, spots[:, 0], spots[:, 1]
        found.append(
            result.StepLine(
                side=side,
                views=(first.view, second.view),
                points=[tuple(p) for p in points[known].tolist()],
                errors_mm=error[known].tolist(),
                corner_mm=float(doubt[known].max()),
                covers=float(known.mean()),
            )
        )
    return found


def across_panel(outline, surfaces, slack: dict) -> tuple[list[result.StepLine], bool]:
    """The same for an outline in the top view, such as a hood, and whether the pictures disagree.

    A side view shows the highest place across at each X, which may be a fender. A line across the
    panel in an end view shows its height where it lies, so there that one counts.
    """
    spots, found, clash = spread(np.array(outline, float), True) if outline else None, [], False
    for side in dict.fromkeys(s.side for s in surfaces) if outline else ():
        known = [s for s in surfaces if s.side == side and s.open is None and s.between is None]
        above = [s for s in known if s.along == "x" and s.outermost]
        lines = [s for s in known if s.along == "y" and s.at_mm and s.second_to is None]
        if not above or not lines:
            continue
        above = min(above, key=lambda s: s.error_mm)
        lines = sorted(lines, key=lambda s: sum(s.at_mm))
        lines = [lines[0], lines[-1]] if len(lines) > 1 else lines
        along, heights = np.array(above.profile).T
        x, y = spots.T
        room = slack[above.view]
        missing = (x < along[0] - room) | (x > along[-1] + room)
        for low, high in above.steep:
            missing |= (x > low) & (x < high)
        places, lower, doubts, offs, covered = [], [], [], [], []
        for line in lines:
            across, level = np.array(line.profile).T

            def place(at, line=line, across=across):
                if line.at:
                    return edge_places(spots, at, line.at, across[[0, -1]])
                return np.full(len(at), sum(line.at_mm) / 2)

            # By how much the panel lies below the side view, along the line.
            below = level - np.interp(place(across), along, heights)
            top = int(below.argmax())
            off = float(below[top])
            clash |= abs(off) > SAME * np.hypot(above.error_mm, line.error_mm)
            fit = np.polynomial.Polynomial.fit(across, below, min(len(across) - 1, 2))
            near = np.clip(y, across[0], across[-1])
            beyond = fit(y) - fit(near)  # The panel may be wider elsewhere.
            places.append(place(near))
            lower.append(np.interp(near, across, below) + beyond)
            crown = off - np.interp(near, across, below)
            doubts.append(CROWN * crown + FLANK * abs(y - across[top]) + abs(beyond))
            offs.append(abs(off))
            covered.append(abs(y - near) <= slack[line.view])
        length = max(np.ptp(x), 1e-6)
        if len(lines) == 1:
            share = np.minimum(abs(x - places[0]) / length, 1)
            drop, grows = lower[0], share * (doubts[0] + offs[0])
        else:
            part = (x - places[0]) / np.maximum(places[1] - places[0], 1e-6)
            part = np.clip(part, 0, 1)
            drop = (1 - part) * lower[0] + part * lower[1]
            grows = part * (1 - part) * (np.maximum(*doubts) + max(offs))
        known = ~missing & np.any(covered, axis=0)
        if not known.any():
            continue
        error = np.hypot(above.error_mm, max(s.error_mm for s in lines))
        points = np.column_stack([x, y, np.interp(x, along, heights) + drop])
        found.append(
            result.StepLine(
                side=side,
                views=(lines[0].view, above.view),
                points=[tuple(p) for p in points[known].tolist()],
                errors_mm=np.hypot(error, grows)[known].tolist(),
                corner_mm=float(grows[known].max()),
                covers=float(known.mean()),
            )
        )
    return found, bool(clash)


def edge_places(ring: np.ndarray, across, side: str, ends) -> np.ndarray:
    """X of the front or the rear edge of an outline at places across the vehicle.

    `ends` are those of the line along that edge. At them the outline already turns into its flank.
    """
    low, high = max(min(ends), ring[:, 1].min()), min(max(ends), ring[:, 1].max())
    if low >= high:
        low, high = ring[:, 1].min(), ring[:, 1].max()
    within = INSET * (high - low)
    across = np.clip(across, low + within, high - within)
    start, end = ring, np.roll(ring, -1, axis=0)
    low = np.minimum(start[:, 1], end[:, 1])[None]
    high = np.maximum(start[:, 1], end[:, 1])[None]
    met = (across[:, None] >= low) & (across[:, None] <= high)
    rise = end[:, 1] - start[:, 1]
    part = (across[:, None] - start[:, 1]) / np.where(rise == 0, 1, rise)
    places = start[:, 0] + part * (end[:, 0] - start[:, 0])
    if side == "ahead":
        return np.where(met, places, -np.inf).max(axis=1)
    return np.where(met, places, np.inf).min(axis=1)


def spread(outline: np.ndarray, closed: bool) -> np.ndarray:
    """Points at even distances along a line, with its corners."""
    if closed:
        outline = np.vstack([outline, outline[:1]])
    ways = np.append(0, np.cumsum(np.hypot(*np.diff(outline, axis=0).T)))
    places = np.union1d(ways, np.linspace(0, ways[-1], SPOTS))
    points = np.column_stack([np.interp(places, ways, values) for values in outline.T])
    return points[:-1] if closed else points
