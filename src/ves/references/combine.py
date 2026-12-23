"""Joins what several views say about one line, and reports where they disagree."""

from __future__ import annotations

import math
from collections import defaultdict

import numpy as np

from ves.references.sheet import VIEWS
from ves.references.trace import Traced


def coordinates(view: str, line: Traced) -> dict[str, np.ndarray]:
    """The two vehicle coordinates that the view shows, for every traced point."""
    return {
        axis: line.mm[:, 0] * r + line.mm[:, 1] * d
        for axis, r, d in zip("xyz", *VIEWS[view], strict=True)
        if r or d
    }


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


def conflicts(views: dict[str, list[Traced]], governs: dict[str, str]) -> list[dict]:
    """Extents of the same line in two views that differ by more than their accuracies."""
    extents = defaultdict(list)
    for view, lines in views.items():
        for line in lines:
            for axis, values in coordinates(view, line).items():
                span = float(np.ptp(values))
                extents[line.name, axis].append((view, span, line.accuracy_mm * math.sqrt(2)))
    found = []
    for (name, axis), entries in sorted(extents.items()):
        for i, (view, span, error) in enumerate(entries):
            for other, size, slack in entries[i + 1 :]:
                allowed = math.hypot(error, slack)
                if abs(span - size) > allowed:
                    found.append(
                        {
                            "line": name,
                            "extent": axis,
                            view: round(span, 1),
                            other: round(size, 1),
                            "allowed_mm": round(allowed, 1),
                            "governing": governs.get(axis),
                        }
                    )
    return found
