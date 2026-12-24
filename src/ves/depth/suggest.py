"""Edges in another picture that may show the same as a mark, for a person or an AI to confirm.

Once the tilt of a side view is known, a mark there says at which height the front view must show
the same edge, for each place across the vehicle, and the other way round. Many edges can fit by
accident, so nothing here is used until someone recognises the edge and gives the mark a line there.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from scipy import ndimage, sparse, spatial

from . import result
from .guided import SHORTEST, Mark, Placed, depth_range, edge_error, height
from .snap import STEEPEST, Edges
from .tilt import toward
from .views import FRAMES

ALONG = 15  # Pixels over which an edge must run level.
CLEAR = 0.6  # Share of them that must lie on an edge.
PIECE = 24  # Pixels; a longer edge is judged piece by piece, because the height that fits changes.
GAP = 8.0, 3.0  # Pixels along and up, over which an edge goes on.
LIMIT = 20_000  # Pieces of one picture.
BAND = 256  # Rows at a time.
MOST = 5  # Suggestions for each mark in each picture.
FITS = 2.0  # Standard deviations.


@dataclass(frozen=True)
class Piece:
    """A short level stretch of an edge."""

    edge: int  # Pieces of one edge have one number.
    ends: np.ndarray  # Two points, (column, row).


def level_pieces(edges: Edges) -> list[Piece]:
    """All level edges of a picture, in short pieces. In rough paintings only the clearest ones."""
    rows, columns = edges.shape
    support = np.zeros((rows, columns), np.float32)
    for top in range(0, rows, BAND):  # A large picture at once needs much memory.
        grid = np.stack(
            np.meshgrid(np.arange(columns), np.arange(top, min(top + BAND, rows))), -1
        ).astype(float)
        support[top : top + BAND] = edges.at(grid, np.broadcast_to([0.0, 1.0], grid.shape))
    support = ndimage.uniform_filter1d(support, ALONG, axis=1, mode="constant")
    peak = support == ndimage.maximum_filter1d(support, 5, axis=0)
    labels, _ = ndimage.label(peak & (support >= CLEAR), np.ones((3, 3)))
    pieces = []
    for number, box in enumerate(ndimage.find_objects(labels), 1):
        if box[1].stop - box[1].start < SHORTEST:
            continue
        own = labels[box] == number
        across = np.flatnonzero(own.any(axis=0))
        middle = (own * np.arange(len(own))[:, None]).sum(axis=0)[across] / own.sum(axis=0)[across]
        middle, across = middle + box[0].start, across + box[1].start
        for part in np.array_split(np.arange(len(across)), max(round(len(across) / PIECE), 1)):
            if len(part) < SHORTEST:
                continue
            rise, start = np.polyfit(across[part], middle[part], 1)
            if abs(rise) <= 2 * STEEPEST:
                ends = across[part][[0, -1]].astype(float)
                pieces.append(Piece(number, np.column_stack([ends, start + rise * ends])))
    if len(pieces) > LIMIT:
        middles = np.array([p.ends.mean(axis=0) for p in pieces])
        strength = edges.strength(middles, np.broadcast_to([0.0, 1.0], middles.shape))
        pieces = [pieces[k] for k in np.sort(np.argsort(-strength)[:LIMIT])]
    return joined(pieces)


def joined(pieces: list[Piece]) -> list[Piece]:
    """One number for pieces that go on where another one ends."""
    if not pieces:
        return pieces
    ends = np.array([p.ends for p in pieces])
    left, right = (spatial.cKDTree(ends[:, k] / GAP) for k in (0, 1))
    beside = right.sparse_distance_matrix(left, 1.0, p=np.inf, output_type="ndarray")
    number = np.array([p.edge for p in pieces])
    order = np.argsort(number, kind="stable")
    same = number[order[1:]] == number[order[:-1]]
    one = np.concatenate([beside["i"], order[1:][same]])
    two = np.concatenate([beside["j"], order[:-1][same]])
    links = sparse.coo_array((np.ones(len(one)), (one, two)), shape=(len(pieces),) * 2)
    _, together = sparse.csgraph.connected_components(links.tocsr(), directed=False)
    return [replace(p, edge=int(n)) for p, n in zip(pieces, together, strict=True)]


def find_suggestions(marks: Sequence[Mark], snaps: dict, fitted: dict[str, Placed], edges: dict):
    """For marks that only the front view or only side views with a known tilt show."""
    if "front" not in edges:
        return []
    sides = [s for s in ("left", "right") if s in edges and (t := fitted[s].tilt) and t.checked]
    pieces: dict[str, list[Piece]] = {}
    found = []
    for mark in marks:
        lines = {line.view: line for line in mark.lines}
        settled = {
            view
            for view in lines
            if (snap := snaps.get((mark.name, view))) is not None and snap.best
        }
        fits: dict[str, dict] = {}  # For each view to look in, the best fit of each edge.
        for side in sides:
            if (side in settled) == ("front" in settled):
                continue
            view, other = (side, "front") if side in settled else ("front", side)
            if other not in pieces:
                pieces[other] = level_pieces(edges[other])
            known = fits.setdefault(other, {})
            for edge, fit in fitting(
                mark, lines[view], other, pieces[other], snaps, fitted, side
            ).items():
                if edge not in known or fit[0] > known[edge][0]:
                    known[edge] = fit
        for other, own in fits.items():
            found += listed(mark, other, list(own.values()), fitted[other])
    return found


def fitting(mark, line, other: str, pieces, snaps, fitted, side: str) -> dict[int, tuple]:
    """For each edge in the other picture that lies where the mark must show: score, how far off,
    error and both ends."""
    here, there, tilt = fitted[line.view], fitted[other], fitted[side].tilt
    best = snaps[mark.name, line.view].best
    shown, own_error = height(here, line, best), edge_error(here, best)
    # The same error for an edge there; its exact place is found once it is marked.
    error = float(np.hypot(own_error, edge_error(there, best)))
    place = depth_range(mark, line, snaps, fitted)
    slack = mark.reach_px * there.view.mm_per_pixel
    bounds = [sorted(axis.move(size)) for axis, size in zip(there.fitted.axes, there.fitted.size,
                                                            strict=True)]  # fmt: skip
    all_ends = np.array([p.ends for p in pieces]).reshape(-1, 2, 2)
    ends = there.to_mm(all_ends.reshape(-1, 2)).reshape(-1, 2, 2)
    low, high, middle = ends[..., 0].min(axis=1), ends[..., 0].max(axis=1), ends.mean(axis=1)
    fits = np.ones(len(ends), bool)
    for values, bound in zip(middle.T, bounds, strict=True):  # Not lettering beside the part.
        fits &= (values >= bound[0] - slack) & (values <= bound[1] + slack)
    if place:  # Where the mark lies along the direction of its own view, if that is known.
        near = toward(line.view, low, high)
        fits &= (near[1] >= place[0] - slack) & (near[0] <= place[1] + slack)
    if other == "front":
        value, lean = tilt.height(shown, *toward(side, low, high))
        off = middle[:, 1] - value
    else:
        across = here.to_mm(best.points)[:, 0]
        value, lean = tilt.height(middle[:, 1], *toward(side, across.min(), across.max()))
        off = value - shown
    unsure = np.hypot(error, lean) * np.ones(len(ends))
    misfit = abs(off) / unsure
    found: dict[int, tuple] = {}
    groups: dict[int, list[int]] = {}
    for k in np.flatnonzero(fits & (misfit <= FITS)):
        groups.setdefault(pieces[k].edge, []).append(k)
    for edge, own in groups.items():
        k = own[int(misfit[own].argmin())]
        spots = all_ends[own].reshape(-1, 2)
        spots = spots[[spots[:, 0].argmin(), spots[:, 0].argmax()]]
        length = min((spots[1, 0] - spots[0, 0]) / (2 * PIECE), 1)
        score = float(length * np.exp(-0.5 * misfit[k] ** 2))
        found[edge] = (score, float(off[k]), float(unsure[k]), spots)
    return found


def listed(mark, other: str, fits: list, picture: Placed) -> list[result.Suggestion]:
    fits.sort(key=lambda f: -f[0])
    return [
        result.Suggestion(
            name=mark.name,
            view=other,
            points=[tuple(p) for p in ends.tolist()],
            axis="xyz"[FRAMES[other][0][0]],
            range_mm=tuple(sorted(picture.to_mm(ends)[:, 0].tolist())),
            difference_mm=off,
            error_mm=unsure,
            more=max(len(fits) - MOST, 0),
        )
        for _, off, unsure, ends in fits[:MOST]
    ]
