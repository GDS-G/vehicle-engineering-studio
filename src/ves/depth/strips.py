"""Drawn lines such as seams: their middle, their drawn width, and where they cannot be seen.

An edge is a change from one brightness to another. A seam is a strip that is darker, or brighter,
than both its sides. So it has a middle and a width, and a plain edge is no seam.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from scipy import ndimage, spatial

from .smooth import CORNER, LEAST, SOFT, curve, pieces, smooth_course, to_and_fro
from .snap import (
    APART,
    LEAST_SUPPORT,
    NEARLY,
    SWERVE,
    Edges,
    Place,
    Snap,
    Swerve,
    normals,
    resample,
)

STEP = 1.5  # Pixels between the points of a line.
FINE = 0.25  # Pixels between the places across it.
WIDTHS = (1.5, 2.5, 4.0, 6.0, 9.0, 12.0)  # Pixels; the strips that are looked for.
FLANK = 1.0, 3.5  # Pixels beside a strip, between which its surroundings are read.
PULL = 0.3  # What the farthest place from the mark costs, against a clear strip of 1.
JUMP = 0.4  # What a move of one pixel from one point to the next costs.
FAINTEST = 0.02  # Least difference of brightness of a strip, of 1.
STRONGER = 3.0  # So many times as clear as the nearer one, a strip farther out leaves it open.
WIDER = 1.8  # Times its usual width: something else lies on the seam there.
WOBBLE = 0.5  # Pixels off the smooth course that are left alone.
ALONE = 0.4  # Most that the line may lie off the course beside a dent, as a share of its depth.
BACK = 5.0  # Degrees that a dent turns back at least; a bend turns one way only.
MEET = 0.3  # Share of their usual distance at which two lines meet.
DOUBLE = 0.25  # Share of its depth by which the middle of a strip is less clear than both halves.
MISSED = 6  # Points in a row without the seam before the stretch is listed.
FURTHER = 4.0  # Pixels that the second look may still move a line.


@dataclass(frozen=True)
class Strip:
    """What was found along one marked seam."""

    snap: Snap
    widths: np.ndarray  # Pixels, where the seam is seen.
    hidden: list[np.ndarray]  # The two ends of each stretch where it is not.


def trace(edges: Edges, marked: np.ndarray, closed: bool, reach: float, shade: str) -> Strip:
    """The strip that a rough mark means, unless there is none or the choice is open."""
    sign = 1 if shade == "dark" else -1
    line = resample(marked, closed, STEP)
    first = path(edges, line, closed, reach, sign)
    places = [place(edges, line, closed, sign, reach, first)]
    second = path(edges, line, closed, reach, sign, first, places[0][1])
    if second is not None:
        places.append(place(edges, line, closed, sign, reach, second))
    places = [p for p in places if p[0].support >= LEAST_SUPPORT]
    if not places:
        return Strip(Snap("faint", None), np.zeros(0), [])
    places.sort(key=lambda p: -p[0].score)
    best, widths, hidden = places[0]
    # Once more along the line itself, because a rough mark cuts corners.
    again = place(edges, best.points, closed, sign, reach, np.zeros(len(best.points)))
    if again[0].support >= best.support:
        best, widths, hidden = replace(again[0], score=best.score), *again[1:]
    others = [p[0] for p in places[1:]]
    if two := halved(edges, best, closed, sign, float(np.median(widths))):
        return Strip(Snap("ambiguous", None, [*two, *others]), np.zeros(0), [])
    if any(p.score >= NEARLY * best.score or p.strength > STRONGER * best.strength for p in others):
        return Strip(Snap("ambiguous", None, [best, *others]), np.zeros(0), [])
    if others:
        best = replace(best, swerves=(*best.swerves, *meetings(best, others[0], closed)))
    tree = spatial.cKDTree(best.points)
    away = [float(np.median(tree.query(p.points)[0])) for p in others]
    return Strip(Snap("snapped", best, others, away), widths, hidden)


def meetings(best: Place, other: Place, closed: bool) -> list[Swerve]:
    """Where the line meets the one beside it. It may go over to the wrong one there.

    That happens where a rough mark cuts a corner and comes close to the other line.
    """
    away = spatial.cKDTree(other.points).query(best.points)[0]
    usual, count = float(np.median(away)), len(away)
    near = away < MEET * usual
    runs, number = ndimage.label(np.tile(near, 3) if closed else near)
    found = []
    for (run,) in ndimage.find_objects(runs, number):
        if not closed or count <= run.start < 2 * count:
            ends = best.points[[run.start % count, (run.stop - 1) % count]]
            found.append(Swerve(ends, usual, False))
    return found


def halved(edges: Edges, found: Place, closed: bool, sign: int, width: float) -> list[Place]:
    """The two lines, if the strip is in truth two that lie so close that they run together."""
    offsets, across, values = across_line(edges, found.points, closed, 0)
    profile = np.median(values * sign, axis=1)
    middle, inside = len(offsets) // 2, round(width / 2 / FINE)
    left = middle - inside + int(profile[middle - inside : middle].argmin())
    right = middle + 1 + int(profile[middle + 1 : middle + inside + 1].argmin())
    bump = profile[left : right + 1].max() - max(profile[left], profile[right])
    depth = min(profile[: middle - inside].max(), profile[middle + inside :].max()) - min(
        profile[left], profile[right]
    )
    if bump < DOUBLE * depth:
        return []
    return [replace(found, points=found.points + offsets[k] * across) for k in (left, right)]


def across_line(edges: Edges, line: np.ndarray, closed: bool, reach: float):
    """Brightness at places across a line: offsets, directions and values (place, point)."""
    mode = "wrap" if closed else "nearest"
    soft = ndimage.gaussian_filter1d(line, 3, axis=0, mode=mode)
    across = normals(soft, closed)
    most = reach + WIDTHS[-1] / 2 + FLANK[1]
    offsets = np.arange(-round(most / FINE), round(most / FINE) + 1) * FINE
    grid = line + offsets[:, None, None] * across
    where = [grid[..., 1], grid[..., 0]]
    values = ndimage.map_coordinates(edges.picture, where, order=1, mode="nearest")
    return offsets, across, ndimage.gaussian_filter1d(values, 1.5, axis=1, mode=mode)


def clearness(values: np.ndarray, sign: int) -> np.ndarray:
    """By how much a strip is darker (sign 1) or brighter than both its sides, at each place.

    Against the side that is more like it, so a plain edge has none. The brightest place within it
    counts, so two lines side by side are not one wide strip.
    """
    total = np.cumsum(np.vstack([np.zeros((1, values.shape[1])), values * sign]), axis=0)
    count = len(values)

    def mean(low: float, high: float) -> np.ndarray:
        a, b = round(low / FINE), round(high / FINE)
        at = np.arange(count)
        i, j = np.clip(at + a, 0, count - 1), np.clip(at + b, 0, count - 1)
        return (total[j + 1] - total[i]) / (j - i + 1)[:, None]

    best = np.full(values.shape, -np.inf)
    for width in WIDTHS:
        half = width / 2
        beside = np.minimum(
            mean(-half - FLANK[1], -half - FLANK[0]), mean(half + FLANK[0], half + FLANK[1])
        )
        inner = ndimage.maximum_filter1d(values * sign, 2 * round(half / 2 / FINE) + 1, axis=0)
        best = np.maximum(best, beside - inner)
    return best


def path(edges, line, closed, reach, sign, taken=None, widths=None) -> np.ndarray | None:
    """Offsets of the clearest strip that runs on smoothly, or of the next one beside it."""
    offsets, _, values = across_line(edges, line, closed, reach)
    if taken is not None:  # Without the first strip, whose flanks would look like others.
        half = (float(np.median(widths)) if len(widths) else 0.0) / 2 + FLANK[0] + 0.5
        for k, middle in enumerate(taken):
            inside = abs(offsets - middle) < half
            values[inside, k] = np.interp(offsets[inside], offsets[~inside], values[~inside, k])
    clear = clearness(values, sign)
    near = abs(offsets) <= reach
    offsets, clear = offsets[near], clear[near]
    seen = seen_share(edges, clear) - PULL * (offsets[:, None] / reach) ** 2
    if taken is not None:
        apart = max(APART, float(np.median(widths)) if len(widths) else 0.0)
        seen[abs(offsets[:, None] - taken) < apart] = -1
        if (seen.max(axis=0) > 0).mean() < LEAST_SUPPORT:
            return None
    rounds = np.tile(seen, 3) if closed else seen
    size, points = rounds.shape
    most = 4  # Places from one point to the next.
    total, back = rounds[:, 0], np.zeros((points, size), int)
    for i in range(1, points):
        padded = np.pad(total, most, constant_values=-np.inf)
        choices = np.array(
            [
                padded[most + m : most + m + size] - JUMP * FINE * abs(m)
                for m in range(-most, most + 1)
            ]
        )
        k = choices.argmax(axis=0)
        back[i] = np.arange(size) + k - most
        total = choices[k, np.arange(size)] + rounds[:, i]
    course = np.empty(points, int)
    course[-1] = total.argmax()
    for i in range(points - 1, 0, -1):
        course[i - 1] = back[i, course[i]]
    count = len(line)
    return offsets[course[count : 2 * count] if closed else course]


def seen_share(edges: Edges, clear: np.ndarray) -> np.ndarray:
    """0 to 1; a faint strip counts nearly as much as a strong one."""
    usual = max(FAINTEST, edges.unlike / 2)
    clear = np.maximum(clear, 0)
    return clear**2 / (clear**2 + usual**2)


def place(edges, line, closed, sign, reach, course) -> tuple[Place, np.ndarray, list[np.ndarray]]:
    """A strip exactly: its middle between the two places where its brightness is half gone."""
    _, across, _ = across_line(edges, line, closed, reach)
    score_off = float(np.mean((course / reach) ** 2))
    found = line + course[:, None] * across
    mode = "wrap" if closed else "nearest"
    found = ndimage.gaussian_filter1d(found, 2, axis=0, mode=mode)
    found = resample(found, closed, STEP)
    offsets, across, values = across_line(edges, found, closed, FURTHER)
    clear = clearness(values, sign)
    near = np.flatnonzero(abs(offsets) <= 1.5)
    at = near[0] + clear[near].argmax(axis=0)
    depth = clear[at, np.arange(len(found))]
    middle, widths = halves(offsets, values * sign, at)
    share = seen_share(edges, depth)
    usual = np.median(widths[share > 0.5]) if (share > 0.5).any() else 0
    good = (share > 0.5) & (widths <= max(WIDER * usual, usual + 2)) & (abs(middle) < FURTHER)
    support = float(good.mean())
    result = Place(found, support, support - PULL * score_off, strength=0.0)
    if support < LEAST_SUPPORT:
        return result, widths[good], []
    lines, hidden = joined(found + middle[:, None] * across, good, closed)
    points, swerves = lines
    strength = float(np.median(depth[good]))
    result = replace(result, points=points, strength=strength, swerves=tuple(swerves))
    return result, widths[good], hidden


def halves(offsets, values, at) -> tuple[np.ndarray, np.ndarray]:
    """Middle and width of the strip at each point.

    It ends where it is half as deep as against the surroundings on that side.
    """
    points = np.arange(values.shape[1])
    low = values[at, points]
    ends = []
    most = round((WIDTHS[-1] / 2 + FLANK[1]) / FINE)
    for way in (-1, 1):
        steps = np.clip(at + way * np.arange(most + 1)[:, None], 0, len(offsets) - 1)
        line = values[steps, points]
        side = line[: round(8 / FINE)].max(axis=0)
        half = (low + side) / 2
        k = np.maximum(np.argmax(line >= half, axis=0), 1)
        a, b = line[k - 1, points], line[k, points]
        part = np.clip((half - a) / np.maximum(b - a, 1e-9), 0, 1)
        ends.append(offsets[at] + way * (k - 1 + part) * FINE)
    return (ends[0] + ends[1]) / 2, ends[1] - ends[0]


def joined(points, good, closed):
    """The seam as one smooth line over the stretches where it is not seen, and those."""
    size = len(points)
    if not closed:  # Not past the last place where it is seen.
        first, last = np.flatnonzero(good)[[0, -1]]
        points, good = points[first : last + 1], good[first : last + 1]
    else:
        start = int(np.argmax(good))
        points, good = np.roll(points, -start, axis=0), np.roll(good, -start)
    runs, count = ndimage.label(~good)
    hidden = []
    for (run,) in ndimage.find_objects(runs, count):
        if run.stop - run.start >= MISSED:
            hidden.append(points[[run.start - 1, run.stop % len(points)]])
    if closed:
        around = np.arange(-(size // 3), size + size // 3) % size
        line = curve(points[around], good[around].astype(float), 3)[size // 3 : size // 3 + size]
        line = resample(line, True, STEP)
        parts, swerves = [], []
        for piece, lap in pieces(line):
            even, found = steady(piece)
            parts.append(even[lap : len(even) - lap] if lap else even[:-1])
            swerves += [s for k, s in found if not lap or lap <= k < len(piece) - lap]
        return (np.vstack(parts), swerves), hidden
    line = resample(curve(points, good.astype(float), 3), False, STEP)
    parts, swerves = [], []
    for piece in split(line):
        even, found = steady(piece)
        parts.append(even if not parts else even[1:])
        swerves += [s for _, s in found]
    return (np.vstack(parts), swerves), hidden


def steady(line: np.ndarray) -> tuple[np.ndarray, list[tuple[int, Swerve]]]:
    """A piece between two corners without small dents, and its larger ones, which are kept."""
    if len(line) < LEAST:
        return line, []
    course, off = smooth_course(line)
    flat, found = line.copy(), []
    runs, count = ndimage.label(ndimage.binary_closing(off > WOBBLE, np.ones(3)))
    for (run,) in ndimage.find_objects(runs, count):
        if run.start < 3 or run.stop > len(line) - 3:
            continue
        away, wide = float(off[run].max()), max(run.stop - run.start, 6)
        before, after = slice(max(run.start - wide, 0), run.start), slice(run.stop, run.stop + wide)
        # Where a bend is too tight for the course, it leaves the line on both sides in turn.
        if max(off[before].mean(), off[after].mean()) > ALONE * away:
            continue
        around = line[before.start : after.stop]
        if to_and_fro(around) < max(BACK, bend(around) / 3):  # Such as a round corner.
            continue
        if away <= SWERVE:
            flat[run] = course[run]
        else:
            found.append((run.start, Swerve(course[[run.start, run.stop - 1]], away, False)))
    even = curve(flat, np.ones(len(flat)), SOFT)
    even[[0, -1]] = line[[0, -1]]
    return even, found


def bend(line: np.ndarray) -> float:
    """Degrees between the directions at both ends of a stretch."""
    first, last = line[5] - line[0], line[-1] - line[-6]
    cross = first[0] * last[1] - first[1] * last[0]
    return abs(float(np.degrees(np.arctan2(cross, first @ last))))


def split(line: np.ndarray) -> list[np.ndarray]:
    """The pieces of an open line between its corners."""
    arm = min(20, len(line) // 3)
    if len(line) < LEAST:
        return [line]
    before = line[arm:-arm] - line[: -2 * arm]
    after = line[2 * arm :] - line[arm:-arm]
    cross = before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0]
    turn = abs(np.degrees(np.arctan2(cross, (before * after).sum(axis=1))))
    peak = (turn >= ndimage.maximum_filter1d(turn, 2 * arm + 1)) & (turn > CORNER)
    cuts = [0, *(np.flatnonzero(peak) + arm).tolist(), len(line) - 1]
    return [line[a : b + 1] for a, b in zip(cuts[:-1], cuts[1:], strict=True)]
