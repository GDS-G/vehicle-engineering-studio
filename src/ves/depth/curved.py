"""Lines on a surface that curves both ways, such as the nose, the tail or a side with a crown.

The side view shows how far the nose reaches at each height, the top view how far it reaches at each
place across. Each is the outermost place only, so each alone puts a lamp at the corner too far
forward. Together they give the place: what the one view falls back is taken off the other.
"""

from __future__ import annotations

import numpy as np

from . import result
from .views import FRAMES

SPOTS = 48  # Points along a line.


def join(view: str, closed: bool, outline, surfaces, fitted, slack: dict) -> list[result.StepLine]:
    """For each side of a step that two outer edges show, its line in three directions.

    `slack` says for each view how far past its marked edge a place may lie, in millimetres.
    """
    if not outline:
        return []
    axis, sign = FRAMES[view][2]
    flat, up = (number for number, _ in FRAMES[view][:2])
    level = view == "top"
    spots, found = spread(np.array(outline, float), closed), []
    for side in dict.fromkeys(s.side for s in surfaces):
        edges = [
            s
            for s in surfaces
            if s.side == side
            and s.open is None
            and s.between is None
            # An end view shows the roof above a hood, so there the line lies within the vehicle.
            and (s.outermost or (level and s.along == "y"))
        ]
        rises = "xyz"[up]
        pairs = [(a, b) for a in edges for b in edges if a.along == rises and b.along != rises]
        if not pairs:
            continue
        first, second = min(pairs, key=lambda pair: sum(s.error_mm for s in pair))
        falls, errors, tips = [], [], []
        for edge, places in ((first, spots[:, 1]), (second, spots[:, 0])):
            along, depth = np.array(edge.profile).T
            if level:  # The panel is not the highest place of the vehicle, so only its own counts.
                tip = depth.max()
            else:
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
        # Of a panel seen from above the side view gives the height, the end view only the crown.
        depth = sign * (tips[int(level)] - falls[0] - falls[1])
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


def spread(outline: np.ndarray, closed: bool) -> np.ndarray:
    """Points at even distances along a line, with its corners."""
    if closed:
        outline = np.vstack([outline, outline[:1]])
    ways = np.append(0, np.cumsum(np.hypot(*np.diff(outline, axis=0).T)))
    places = np.union1d(ways, np.linspace(0, ways[-1], SPOTS))
    points = np.column_stack([np.interp(places, ways, values) for values in outline.T])
    return points[:-1] if closed else points
