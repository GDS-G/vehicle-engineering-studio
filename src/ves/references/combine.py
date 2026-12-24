"""Joins what several views say about one line, and reports where they disagree."""

from __future__ import annotations

import math
from collections import defaultdict

import numpy as np

from ves.references.sheet import VIEWS
from ves.references.trace import Traced


def to_vehicle(view: str, mm: np.ndarray) -> dict[str, np.ndarray]:
    """Vehicle coordinates of points given in mm right of and below the origin in a view."""
    return {
        axis: mm[:, 0] * r + mm[:, 1] * d
        for axis, r, d in zip("xyz", *VIEWS[view], strict=True)
        if r or d
    }


def coordinates(view: str, line: Traced) -> dict[str, np.ndarray]:
    """The two vehicle coordinates that the view shows, for every traced point."""
    return to_vehicle(view, line.mm)


def by_station(view: str, line: Traced, stations) -> dict[str, list[float | None]]:
    """Width y or height z of a line at each station x. None outside the line."""
    found = coordinates(view, line)
    if "x" not in found:
        raise ValueError(f"The {view} view does not show stations along the vehicle")
    x = found.pop("x")
    ahead = x if x[-1] >= x[0] else -x
    if (np.maximum.accumulate(ahead) - ahead).max() > 2 * line.accuracy_mm:
        raise ValueError(f"{line.name}: the line turns back along the vehicle")
    order = np.argsort(x, kind="stable")
    x = x[order]
    return {
        axis: [
            round(float(np.interp(s, x, abs(v[order]) if axis == "y" else v[order])), 2)
            if x[0] <= s <= x[-1]
            else None
            for s in stations
        ]
        for axis, v in found.items()
    }


def _ends(axis: str, values: np.ndarray) -> tuple[float, float]:
    low, high = float(values.min()), float(values.max())
    # A line may be drawn on the left half in one view and on the right half in the other.
    return (-high, -low) if axis == "y" and low + high < 0 else (low, high)


def conflicts(views: dict[str, list[Traced]], governs: dict[str, str]) -> list[dict]:
    """Lines whose ends lie at different places in two views, by more than their accuracies."""
    ends = defaultdict(list)
    for view, lines in views.items():
        for line in lines:
            for axis, values in coordinates(view, line).items():
                ends[line.name, axis].append((view, _ends(axis, values), line.accuracy_mm))
    found = []
    for (name, axis), entries in sorted(ends.items()):
        for i, (view, here, error) in enumerate(entries):
            for other, there, slack in entries[i + 1 :]:
                allowed = math.hypot(error, slack)
                off = [b - a for a, b in zip(here, there, strict=True)]
                if max(map(abs, off)) > allowed:
                    found.append(
                        {
                            "line": name,
                            "axis": axis,
                            view: [round(v, 1) for v in here],
                            other: [round(v, 1) for v in there],
                            "off_mm": [round(v, 1) for v in off],
                            "allowed_mm": round(allowed, 1),
                            "governing": governs.get(axis),
                        }
                    )
    return found
