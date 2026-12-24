"""Closed outlines without dents: smooth between the corners, and what leaves the course named.

An open line is compared with one smooth course along its whole length. A closed outline has corners
and rounded ends, so each piece between two corners is compared with a stiff curve of its own.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy import linalg, ndimage

from .snap import REPORTED, SWERVE, Edges, Place, Swerve, follow, normals, resample

STEP = 1.5  # Pixels between the points of the outline.
DENSE = 4.0  # Pixels that a point may still move.
ARM = 20  # Points on both sides that tell the direction at a corner.
CORNER = 45.0  # Degrees between the two arms, or more.
STIFF = (3e6, 1e6, 3e5)  # The first that follows the roundings bridges dents of 60 pixels.
FOLLOWS = 0.7  # Share of a piece that its smooth course must follow.
SOFT = 30.0  # Evens out only the wobble from point to point.
BACK = 30.0  # Degrees that a swerve turns back at least.
WHOLE = 0.8  # Share of the course that must lie on an edge to lay a swerve back.
SHARE = 0.25  # Of the whole change of brightness, that lies at the smooth course itself.
LEAST = 24  # Points; a shorter piece cannot tell a swerve from its shape.


def steady_ring(edges: Edges, place: Place) -> Place:
    """The outline with its swerves laid back where an edge lies on the smooth course too."""
    ring = resample(place.points, True, STEP)
    if len(ring) < 2 * LEAST:
        return place
    # A long outline was fitted with points far apart, which cut corners and short steps.
    ring = resample(follow(edges, replace(place, points=ring), DENSE).points, True, STEP)
    at = corners(ring)
    if len(at):
        ring = np.roll(ring, -at[0], axis=0)
        cuts = [*(at - at[0]), len(ring)]
        whole = np.vstack([ring, ring[:1]])
        pieces = [whole[a : b + 1] for a, b in zip(cuts[:-1], cuts[1:], strict=True)]
        lap = 0
    else:  # Once round and a third more on both sides, so that the ends meet.
        lap = len(ring) // 3
        pieces = [np.vstack([ring[-lap:], ring, ring[:lap]])]
    lines, swerves = [], []
    for piece in pieces:
        line, found = steady_piece(edges, piece)
        lines.append(line[lap : len(line) - lap] if lap else line[:-1])
        for first, swerve in found:
            if not lap or lap <= first < len(piece) - lap:
                swerves.append(swerve)
    return replace(place, points=np.vstack(lines), swerves=tuple(swerves))


def steady_piece(edges: Edges, line: np.ndarray) -> tuple[np.ndarray, list[tuple[int, Swerve]]]:
    """A piece between two corners, and its swerves with the number of their first point."""
    if len(line) < LEAST:
        return line, []
    for stiffness in STIFF:
        weights = np.ones(len(line))
        for near in np.geomspace(8, 0.5, 30):  # A course that stretches off it hardly pull.
            course = curve(line, weights, stiffness)
            off = np.hypot(*(line - course).T)
            weights = 1 / (1 + (off / near) ** 2) ** 2
        if np.mean(off <= SWERVE) >= FOLLOWS:
            break
    found, flat = [], line.copy()
    if np.mean(off <= SWERVE) >= FOLLOWS:
        across = normals(course, closed=False)
        runs, count = ndimage.label(ndimage.binary_closing(off > 0.75, np.ones(3)))
        for (run,) in ndimage.find_objects(runs, count):
            away = float(off[run].max())
            # At a corner nothing holds the course from the other side.
            if run.start < 3 or run.stop > len(line) - 3:
                continue
            if away <= SWERVE:  # Too small to tell from the wobble of a painted rim.
                flat[run] = course[run]
                continue
            if to_and_fro(line[max(run.start - 6, 0) : run.stop + 6]) < BACK:
                continue  # A blunt corner turns one way only.
            there = on_edge(edges, course[run], across[run], away) or shade_ends(
                edges, course[run], line[run]
            )
            if away > REPORTED or not there:
                ends = course[[run.start, run.stop - 1]]
                found.append((run.start, Swerve(ends, away, there)))
            if there:
                flat[run] = course[run]
        same = off <= 0.75  # No more than the wobble of an edge.
        flat[same] = course[same]
    even = curve(flat, np.ones(len(flat)), SOFT)
    even[[0, -1]] = line[[0, -1]]
    return even, found


def curve(line: np.ndarray, weights: np.ndarray, stiffness: float) -> np.ndarray:
    """The curve near a line whose bend changes least: D takes the third difference."""
    count = len(line)
    bands = np.zeros((4, count))  # The upper ones of weights + stiffness * D'D.
    d = np.array([-1.0, 3.0, -3.0, 1.0])
    for i in range(4):
        for j in range(i, 4):
            bands[3 - (j - i), j : count - 3 + j] += stiffness * d[i] * d[j]
    bands[3] += weights + 1e-6
    return linalg.solveh_banded(bands, line * (weights + 1e-6)[:, None])


def to_and_fro(line: np.ndarray) -> float:
    """Degrees that a stretch turns and turns back again."""
    even = curve(line, np.ones(len(line)), SOFT)
    runs = np.diff(even, axis=0)
    turns = np.degrees(np.diff(np.unwrap(np.arctan2(runs[:, 1], runs[:, 0]))))
    return float(abs(turns).sum() - abs(turns.sum()))


def corners(ring: np.ndarray) -> np.ndarray:
    """Numbers of the points at corners, among them roundings too narrow to look for swerves."""
    before, after = ring - np.roll(ring, ARM, axis=0), np.roll(ring, -ARM, axis=0) - ring
    cross = before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0]
    turn = abs(np.degrees(np.arctan2(cross, (before * after).sum(axis=1))))
    peak = (turn >= ndimage.maximum_filter1d(turn, 2 * ARM + 1, mode="wrap")) & (turn > CORNER)
    return np.flatnonzero(peak)


def on_edge(edges: Edges, course: np.ndarray, across: np.ndarray, away: float) -> bool:
    """Whether an edge of its own lies on the course, not only the one that was found."""
    moves = np.arange(-2, 2.25, 0.25)
    grid = course + moves[:, None, None] * across
    strength = edges.strength(grid, np.broadcast_to(across, grid.shape)).mean(axis=1)
    inner = strength[1:-1]
    for k in np.flatnonzero((inner >= strength[:-2]) & (inner > strength[2:])) + 1:
        if abs(moves[k]) < away / 2 and edges.at(grid[k], across).mean() >= WHOLE:
            return True
    return False


def shade_ends(edges: Edges, course: np.ndarray, found: np.ndarray) -> bool:
    """Whether the brightness changes at the course already, before the line that was found.

    So close to a stronger edge the weaker one has no peak of its own. Where the part really steps
    aside, the brightness stays the same up to the line that was found.
    """
    aside = found - course
    away = np.hypot(*aside.T)
    far = away > away.max() / 2
    course, aside, away = course[far], aside[far], away[far, None]
    way = aside / away

    def shade(points):
        where = [points[:, 1], points[:, 0]]
        return ndimage.map_coordinates(edges.picture, where, order=1, mode="nearest")

    before, between = shade(course - 2.5 * way), shade(course + way * away / 2)
    beyond = shade(found[far] + 2.5 * way)
    change = abs(before - between)
    clear = change > np.maximum(edges.unlike, SHARE * abs(before - beyond))
    return bool(clear.mean() >= WHOLE)
