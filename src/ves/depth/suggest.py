"""Edges in another picture that may show the same as a mark, for a person or an AI to confirm.

Once the tilt of a side view is known, a mark there says at which height the front view must show
the same edge, for each place across the vehicle, and the other way round. Many edges can fit by
accident, so nothing here is used until someone recognises the edge and gives the mark a line there.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from scipy import ndimage, sparse

from . import result
from .guided import SHORTEST, Mark, Placed, depth_range, edge_error, height
from .snap import STEEPEST, Edges
from .tilt import toward
from .views import FRAMES

ALONG = 15  # Pixels over which an edge must run level.
CLEAR = 0.6  # Share of them that must lie on an edge.
PIECE = 24  # Pixels; a longer edge is judged piece by piece, because the height that fits changes.
GAP = 8.0, 3.0  # Pixels along and up, over which an edge goes on.
MOST = 5  # Suggestions for each mark in each picture.
FITS = 2.0  # Standard deviations.


@dataclass(frozen=True)
class Piece:
    """A short level stretch of an edge."""

    edge: int  # Pieces of one edge have one number.
    ends: np.ndarray  # Two points, (column, row).


def level_pieces(edges: Edges) -> list[Piece]:
    """All level edges of a picture, in short pieces."""
    rows, columns = edges.shape
    grid = np.stack(np.meshgrid(np.arange(columns), np.arange(rows)), -1).astype(float)
    strength = edges.at(grid, np.broadcast_to([0.0, 1.0], grid.shape))
    support = ndimage.uniform_filter1d(strength, ALONG, axis=1, mode="constant")
    peak = support == ndimage.maximum_filter1d(support, 5, axis=0)
    labels, _ = ndimage.label(peak & (support >= CLEAR), np.ones((3, 3)))
    pieces = []
    for number, box in enumerate(ndimage.find_objects(labels), 1):
        own = labels[box] == number
        across = np.flatnonzero(own.any(axis=0))
        middle = np.array([np.flatnonzero(own[:, c]).mean() for c in across]) + box[0].start
        across = across + box[1].start
        for part in np.array_split(np.arange(len(across)), max(round(len(across) / PIECE), 1)):
            if len(part) < SHORTEST:
                continue
            rise, start = np.polyfit(across[part], middle[part], 1)
            if abs(rise) <= 2 * STEEPEST:
                ends = across[part][[0, -1]].astype(float)
                pieces.append(Piece(number, np.column_stack([ends, start + rise * ends])))
    return joined(pieces)


def joined(pieces: list[Piece]) -> list[Piece]:
    """One number for pieces that go on where another one ends."""
    if not pieces:
        return pieces
    ends = np.array([p.ends for p in pieces])
    gaps = ends[None, :, 0] - ends[:, None, 1]  # From the right end of each to the left of another.
    near = (abs(gaps[..., 0]) <= GAP[0]) & (abs(gaps[..., 1]) <= GAP[1])
    number = np.array([p.edge for p in pieces])
    near |= number[:, None] == number
    _, together = sparse.csgraph.connected_components(sparse.csr_array(near), directed=False)
    return [replace(p, edge=int(n)) for p, n in zip(pieces, together, strict=True)]


def find_suggestions(marks: Sequence[Mark], snaps: dict, fitted: dict[str, Placed], edges: dict):
    """For marks that only the front view or only a side view with a known tilt shows."""
    front, found = fitted.get("front"), []
    if front is None or "front" not in edges:
        return found
    pieces: dict[str, list[Piece]] = {}
    for side in ("left", "right"):
        tilt = fitted[side].tilt if side in fitted else None
        if side not in edges or tilt is None or not (tilt.stated or tilt.corrected):
            continue
        for mark in marks:
            lines = {line.view: line for line in mark.lines}
            settled = [
                view
                for view in (side, "front")
                if view in lines and (snap := snaps.get((mark.name, view))) and snap.best
            ]
            if len(settled) != 1:
                continue
            view = settled[0]
            other = "front" if view == side else side
            if other not in pieces:
                pieces[other] = level_pieces(edges[other])
            found += fitting(mark, lines[view], other, pieces[other], snaps, fitted, side)
    return found


def fitting(mark, line, other: str, pieces, snaps, fitted, side: str) -> list[result.Suggestion]:
    """The pieces in the other picture that lie where the mark must show, the best ones first."""
    here, there, tilt = fitted[line.view], fitted[other], fitted[side].tilt
    best = snaps[mark.name, line.view].best
    shown, own_error = height(here, line, best), edge_error(here, best)
    # The same error for an edge there; its exact place is found once it is marked.
    error = float(np.hypot(own_error, edge_error(there, best)))
    place = depth_range(mark, line, snaps, fitted)
    slack = mark.reach_px * there.view.mm_per_pixel
    bounds = [sorted(axis.move(size)) for axis, size in zip(there.fitted.axes, there.fitted.size,
                                                            strict=True)]  # fmt: skip
    fits: dict[int, list] = {}
    for piece in pieces:
        ends = there.to_mm(piece.ends)
        low, high = sorted(ends[:, 0])
        middle = ends.mean(axis=0)
        if any(not b[0] - slack <= v <= b[1] + slack for v, b in zip(middle, bounds, strict=True)):
            continue  # Lettering and shadows beside the part.
        if place:  # Where the mark lies along the direction of its own view, if that is known.
            near = sorted(toward(line.view, low, high))
            if near[1] < place[0] - slack or near[0] > place[1] + slack:
                continue
        if other == "front":
            value, lean = tilt.height(shown, *sorted(toward(side, low, high)))
            off = middle[1] - value
        else:
            across = here.to_mm(best.points)[:, 0]
            value, lean = tilt.height(middle[1], *toward(side, across.min(), across.max()))
            off = value - shown
        unsure = float(np.hypot(error, lean))
        if abs(off) <= FITS * unsure:
            fits.setdefault(piece.edge, []).append((abs(off) / unsure, off, unsure, piece))
    ranked = []
    for group in fits.values():
        misfit, off, unsure, _ = min(group, key=lambda f: f[0])
        ends = np.vstack([f[-1].ends for f in group])
        ends = ends[[ends[:, 0].argmin(), ends[:, 0].argmax()]]
        length = min((ends[1, 0] - ends[0, 0]) / (2 * PIECE), 1)
        ranked.append((length * np.exp(-0.5 * misfit**2), off, unsure, ends))
    ranked.sort(key=lambda r: -r[0])
    axis = "xyz"[FRAMES[other][0][0]]
    return [
        result.Suggestion(
            name=mark.name,
            view=other,
            points=[tuple(p) for p in ends.tolist()],
            axis=axis,
            range_mm=tuple(sorted(there.to_mm(ends)[:, 0].tolist())),
            difference_mm=float(off),
            error_mm=unsure,
            more=len(ranked) - len(ranked[:MOST]),
        )
        for _, off, unsure, ends in ranked[:MOST]
    ]
