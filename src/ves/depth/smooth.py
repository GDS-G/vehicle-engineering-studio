"""Closed outlines without dents: smooth between the corners, and what leaves the course named.

An open line is compared with one smooth course along its whole length. A closed outline has corners
and rounded ends, so each piece between two corners is compared with a stiff curve of its own.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy import linalg, ndimage, spatial

from .snap import SMOOTH, SWERVE, Edges, Place, Swerve, normals, resample

STEP = 1.5  # Pixels between the points of the outline.
DENSE = 8.0  # Pixels that a point may still move.
SEEN = 0.5  # From what share of a clear edge a line counts as lying on it.
CLOSER_BY = 0.01  # Share of the ring that must then lie on the edge in addition.
GAP = 5  # Points in a row without an edge that make a gap.
DETOUR = 3.0  # Times as long as the gap the edge may be that goes round it.
PULL = 0.3  # What the farthest of them costs, against an edge of 1.
JUMP = 0.1  # What a move of one pixel from one point to the next costs.
ARM = 20  # Points on both sides that tell the direction at a corner.
CORNER = 45.0  # Degrees between the two arms, or more.
STIFF = (3e6, 1e6, 3e5)  # The first that follows the roundings bridges dents of 60 pixels.
FOLLOWS = 0.8  # Share of a piece that its smooth course must follow.
SOFT = 30.0  # Evens out only the wobble from point to point.
BACK = 30.0  # Degrees that a swerve turns back at least.
AGAIN = 0.1  # Share of the change at the line that a second change farther out has at least.
LAST = 0.3  # Share of the steepest change out there that the farthest one has at least.
THICK = 3.0  # Pixels; what lies nearer is the other side of a drawn line.
SURE = 1.0  # Pixels that a second edge lies nearer to the mark on average, to count instead.
WHOLE = 0.8  # Share of the course that must lie on an edge to lay a swerve back.
SHARE = 0.25  # Of the whole change of brightness, that lies at the smooth course itself.
REACH = 10.0  # Pixels from the line within which an edge at the mark is looked for.
BESIDE_MARK = 3.5  # Pixels from the mark at least, on average, for a line to give way to an edge
AT_MARK = 1.5  # that lies no farther from the mark than this, on average.
CLOSE = 0.25  # What each pixel from the mark costs, against an edge of 1.
STEADY = 0.6  # What a move of one pixel from one point to the next costs there.
LEAST = 24  # Points; a shorter piece cannot tell a swerve from its shape.


def steady_ring(edges: Edges, place: Place, marked: np.ndarray, at_mark: bool = False) -> Place:
    """The outline with its swerves laid back where an edge lies on the smooth course too.

    `marked` is the line that a person drew. With `at_mark` the edge nearest to it counts.
    """
    ring = resample(place.points, True, STEP)
    if len(ring) < 2 * LEAST:  # Too short for a smooth course, but it may lie on a seal as well.
        ring, swerves = off_seals(edges, ring, marked) if len(ring) >= LEAST else (ring, [])
        return replace(place, points=ring, swerves=tuple(swerves)) if swerves else place
    # A long outline was fitted with points far apart, which cut corners and short steps.
    ring = resample(closely(edges, smooth_ring(ring)), True, STEP)
    rounded = round_corners(edges, ring)
    again = resample(closely(edges, smooth_ring(rounded)), True, STEP)
    # Once more only where that brings it closer to the edge: it may go over to a seal as well.
    if rounded is not ring or lying(edges, again) > lying(edges, ring) + CLOSER_BY:
        ring = again
    ring, swerves = off_seals(edges, ring, marked)
    lines = []
    for piece, lap in pieces(ring):
        line, found = steady_piece(edges, piece)
        lines.append(line[lap : len(line) - lap] if lap else line[:-1])
        for first, swerve in found:
            if not lap or lap <= first < len(piece) - lap:
                swerves.append(swerve)
    place = replace(place, points=np.vstack(lines), swerves=tuple(swerves))
    moved = to_mark(edges, place, marked, THICK, at_mark)
    if moved is not place:
        # The ends of a stretch once more, now that the directions across the line are right.
        moved = replace(to_mark(edges, moved, marked, THICK / 3, at_mark), swerves=moved.swerves)
    ring = moved.points
    if at_mark:
        moved = replace(moved, swerves=(*moved.swerves, *off_mark(ring, marked)))
    return replace(moved, hidden=tuple(ring[gap[[0, -1]]] for gap in unseen(edges, ring)))


def off_mark(ring: np.ndarray, marked: np.ndarray) -> list[Swerve]:
    """Where the outline does not run along the mark, although a person said that it should.

    Only the marked points count: between two of them the mark may cut a corner.
    """
    away, at = spatial.cKDTree(ring).query(marked)
    if away.max() <= THICK:
        return []
    k = int(away.argmax())
    ends = ring[[at[k - 1], at[(k + 1) % len(at)]]]
    return [Swerve(ends, float(away[k]), False, ring[at[k]])]


def to_mark(
    edges: Edges, place: Place, marked: np.ndarray, least: float, trusted: bool = False
) -> Place:
    """The outline with stretches moved to an edge that runs along the mark, however faint it is.

    A far stronger edge beside a faint one draws the line over to it, and back again where it ends.
    A stretch moves only if it then turns to and fro less: a rough mark that cuts a curve may
    come near to another edge as well. If the mark is `trusted`, it is enough that the stretch
    keeps close to it all along.
    """
    ring = resample(place.points, True, STEP)
    out, size = outward(ring), len(ring)
    line = resample(marked, True, STEP / 3)
    near = line[spatial.cKDTree(line).query(ring)[1]]
    mark = ndimage.gaussian_filter1d(((near - ring) * out).sum(axis=1), 2, mode="wrap")
    offsets = np.arange(-REACH, REACH + 0.1, 0.25)
    grid = ring + offsets[:, None, None] * out
    where = [grid[..., 1], grid[..., 0]]
    seen = ndimage.map_coordinates(edges.picture, where, order=1, mode="nearest")
    seen = ndimage.gaussian_filter(seen, (2, 3), mode=("nearest", "wrap"))
    slope = abs(np.gradient(seen, 0.25, axis=0))
    top = (slope >= ndimage.maximum_filter1d(slope, 5, axis=0)) & (slope > edges.unlike / 4)
    top = ndimage.maximum_filter1d(top.astype(float), 5, axis=0)  # Half a pixel beside it too.
    cost = CLOSE * np.minimum(abs(offsets[:, None] - mark), 6) - top
    chosen = cheapest(cost, STEADY * (offsets[:, None] - offsets) ** 2)
    off, edge = offsets[chosen], top[chosen, np.arange(size)]
    soft = ndimage.gaussian_filter1d(off, 1.5, mode="wrap")[:, None] * out
    # The border of white paper is the edge itself, whatever runs beside it.
    sides = (seen[abs(offsets - 5 * way).argmin()] for way in (1, -1))
    paper = np.maximum(*sides) > edges.paper - edges.unlike
    moves = abs(off) >= 0.5
    runs, count = ndimage.label(np.tile(moves, 3))
    points, found, gone = ring.copy(), [], np.zeros(size, bool)
    around_all = [(slice(size, 2 * size),)] if moves.all() else ndimage.find_objects(runs, count)
    for (run,) in around_all:
        if not size <= run.start < 2 * size or run.stop - run.start < 8:
            continue
        at = np.arange(run.start, run.stop) % size
        far = at[abs(off[at]) >= 0.75 * least]
        if abs(off[at]).max() < least or edge[at].mean() < WHOLE:
            continue
        if paper[at].mean() > 0.5 and not trusted:
            continue
        # A rough mark between two edges chooses neither, so the line stays on the stronger one.
        share, left = least / THICK, abs(off[far] - mark[far]).mean()
        beside = left + SURE if trusted else max(BESIDE_MARK * share, left + SURE)
        if abs(mark[far]).mean() < beside or (left > AT_MARK and not trusted):
            continue
        wide = np.arange(run.start - 4, run.stop + 4) % size
        around = np.arange(run.start - 12, run.start - 12 + min(len(at) + 24, size)) % size
        trial = ring.copy()
        trial[wide] += soft[wide]
        close = trusted and np.percentile(abs(off[at] - mark[at]), 90) <= THICK
        if not close and to_and_fro(trial[around]) >= to_and_fro(ring[around]):
            continue
        points[wide], gone[at] = trial[wide], True
        k = at[abs(off[at]).argmax()]
        found.append(Swerve(trial[at[[0, -1]]], float(abs(off[k])), True, ring[k]))
    if not found:
        return place
    # What was said about the line where it no longer runs is void.
    void = spatial.cKDTree(ring[gone])
    kept = [s for s in place.swerves if s.straightened or void.query(s.farthest)[0] > THICK]
    return replace(place, points=resample(points, True, STEP), swerves=(*kept, *found))


def cheapest(cost: np.ndarray, jump: np.ndarray) -> np.ndarray:
    """The row chosen for each column on the way round a ring that costs least."""
    count = cost.shape[1]
    cost = np.concatenate([cost, cost], axis=1)  # Twice round, so that the ends meet.
    total, back = cost[:, 0], []
    for column in cost.T[1:]:
        ways = total + jump
        back.append(ways.argmin(axis=1))
        total = ways.min(axis=1) + column
    path = [int(total.argmin())]
    for step in reversed(back):
        path.append(int(step[path[-1]]))
    return np.roll(np.array(path[::-1])[count // 2 : count // 2 + count], count // 2)


def pieces(ring: np.ndarray) -> list[tuple[np.ndarray, int]]:
    """The pieces of a ring between its corners, and by how many points each laps over."""
    at = corners(ring)
    if not len(at):  # Once round and a third more on both sides, so that the ends meet.
        lap = len(ring) // 3
        return [(np.vstack([ring[-lap:], ring, ring[:lap]]), lap)]
    ring = np.roll(ring, -at[0], axis=0)
    cuts = [*(at - at[0]), len(ring)]
    whole = np.vstack([ring, ring[:1]])
    return [(whole[a : b + 1], 0) for a, b in zip(cuts[:-1], cuts[1:], strict=True)]


def smooth_ring(ring: np.ndarray) -> np.ndarray:
    """The smooth course of every piece, where the piece follows one."""
    lines = []
    for piece, lap in pieces(ring):
        line = piece
        if len(piece) >= LEAST:
            course, off = smooth_course(piece)
            if np.mean(off <= SWERVE) >= FOLLOWS:
                line = course
                if not lap:  # At a corner nothing holds the course from the other side.
                    line[:ARM], line[-ARM:] = piece[:ARM], piece[-ARM:]
        lines.append(line[lap : len(line) - lap] if lap else line[:-1])
    return np.vstack(lines)


def closely(edges: Edges, ring: np.ndarray) -> np.ndarray:
    """Every point moved to the edge across the ring.

    A strong edge counts no more than a faint one: otherwise a dark seal within the outline draws
    it in. Of two edges the one that lies on the course of the ring counts.
    """
    across = normals(ring)
    offsets = np.arange(-DENSE, DENSE + 0.25, 0.5)
    grid = ring + offsets[:, None, None] * across
    wide = np.broadcast_to(across, grid.shape)
    strength = edges.strength(grid, wide)
    peak = strength / np.maximum(ndimage.maximum_filter1d(strength, 5, axis=0), 1e-9)
    cost = PULL * (offsets[:, None] / DENSE) ** 2 - edges.at(grid, wide) * peak**2
    chosen = cheapest(cost, JUMP * (offsets[:, None] - offsets) ** 2)
    return ring + offsets[chosen][:, None] * across


def lying(edges: Edges, ring: np.ndarray) -> float:
    """The share of a ring that lies in the middle of an edge, and not beside it."""
    across = normals(ring)
    offsets = np.arange(-4, 4.1, 0.5)
    grid = ring + offsets[:, None, None] * across
    strength = edges.strength(grid, np.broadcast_to(across, grid.shape))
    return float((abs(offsets[strength.argmax(axis=0)]) <= 1.5).mean())


def unseen(edges: Edges, ring: np.ndarray) -> list[np.ndarray]:
    """The stretches of a ring, as numbers of its points, under which there is no edge."""
    size = len(ring)
    seen = edges.at(ring, normals(ring))
    seen = ndimage.uniform_filter1d(seen, 5, mode="wrap") > SEEN
    if not seen.any():
        return []
    runs, count = ndimage.label(np.tile(~seen, 3))
    return [
        np.arange(run.start, run.stop) % size
        for (run,) in ndimage.find_objects(runs, count)
        if size <= run.start < 2 * size and run.stop - run.start >= GAP
    ]


def round_corners(edges: Edges, ring: np.ndarray) -> np.ndarray:
    """The ring along its edge where a mark cut a corner by more than a point may move.

    From where the ring still lies on the edge, that is followed until it comes back to the ring.
    """
    gaps = unseen(edges, ring)
    if not gaps:
        return ring
    size, lines, last = len(ring), [], 0
    # From the middle of the longest stretch between two gaps, so that none runs over the start.
    free = [(b[0] - a[-1]) % size or size for a, b in zip(gaps, gaps[1:] + gaps[:1], strict=True)]
    longest = int(np.argmax(free))
    start = (gaps[longest][-1] + free[longest] // 2) % size
    gaps = sorted(gaps, key=lambda gap: (gap[0] - start) % size)
    ring = np.roll(ring, -start, axis=0)
    for gap in gaps:
        first, end = (gap[0] - start) % size, (gap[-1] - start) % size
        most = round(DETOUR * (end - first) + 2 * GAP)
        way = followed(edges, ring[max(first - 16, 0) : max(first - 3, 1)], ring[end + 1 :], most)
        if way is None:
            back = ring[end + 4 : end + 17][::-1]
            way = followed(edges, back, ring[:first][::-1], most)
            if way is not None:
                line, met = way
                way = line[::-1], first - 1 - met
                lines += [ring[last : max(way[1], last)], way[0]]
                last = end + 5
            continue
        lines += [ring[last : max(first - 3, last)], way[0]]
        last = end + 1 + way[1]
    return resample(np.vstack([*lines, ring[last:]]), True, STEP)


def followed(edges: Edges, line: np.ndarray, goal: np.ndarray, most: int):
    """An edge followed on from a line until it meets another, and at which point of that.

    It has to meet it soon and in the same direction. Otherwise it went over to another edge and
    turned round, and the outline would lose what lies between.
    """
    goal = goal[:most]
    if len(line) < 8 or len(goal) < 8:
        return None
    tree, points = spatial.cKDTree(goal), list(line)
    offsets = np.arange(-2, 2.1, 0.25)
    for _ in range(most):
        near = np.array(points[-8:])
        early, late = near[3] - near[0], near[-1] - near[-4]
        turn = np.arctan2(early[0] * late[1] - early[1] * late[0], early @ late) / 2
        way = late / np.hypot(*late)  # It goes on turning as before.
        way = np.array([way[0] - way[1] * np.sin(turn / 2), way[1] + way[0] * np.sin(turn / 2)])
        way = way / np.hypot(*way)
        across = np.array([-way[1], way[0]])
        grid = points[-1] + STEP * way + offsets[:, None] * across
        seen = edges.at(grid, np.broadcast_to(across, grid.shape))
        strength = edges.strength(grid, np.broadcast_to(across, grid.shape))
        if seen.max() < SEEN:
            return None
        strength = strength * (1 - 0.1 * abs(offsets))
        points.append(points[-1] + STEP * way + offsets[strength.argmax()] * across)
        away, at = tree.query(points[-1])
        if away < STEP and (len(points) > len(line) + 4):
            ahead = goal[min(at + 3, len(goal) - 1)] - goal[max(at - 3, 0)]
            return (np.array(points[len(line) :]), int(at)) if late @ ahead > 0 else None
    return None


def off_seals(
    edges: Edges, ring: np.ndarray, marked: np.ndarray
) -> tuple[np.ndarray, list[Swerve]]:
    """The ring without the stretches that lie on a dark line within the outline, such as a seal.

    There the brightness changes once more, a few pixels farther out. A stretch moves out if it
    then runs on from both its sides, and is named. Of those that stay only the longest is named.
    If a second edge runs all around, within the ring or outside it, the mark chooses.
    """
    out, size = outward(ring), len(ring)
    for way in (1, -1):
        beside, far = second_edge(edges, ring, way * out)
        if beside.mean() <= 0.5:
            continue
        away = float(np.median(far[beside]))
        if away < THICK:
            continue
        # Where there is no second edge, the ring lies on the one in question already.
        other = ring + way * away * beside[:, None] * out
        # Marks that lie beside the outline here and there do so on both sides of it.
        nearer = abs(aside(other, marked)) + SURE < abs(aside(ring, marked))
        runs, count = ndimage.label(np.tile(beside, 3))
        found = []
        for (run,) in ndimage.find_objects(runs, count):
            if beside.all() or size <= run.start < 2 * size:
                at = np.arange(run.start, run.stop)[:size] % size
                ends = at[[0, len(at) // 2 if beside.all() else -1]]
                k = at[far[at].argmax()]
                found.append(Swerve(ring[ends], float(np.median(far[at])), nearer, ring[k]))
        return (other if nearer else ring), found
    beside, far = second_edge(edges, ring, out)
    beyond = (ring + 10 * out).T[::-1]
    paper = ndimage.map_coordinates(edges.picture, beyond, order=1, mode="nearest")
    paper = paper > edges.paper - edges.unlike
    runs, count = ndimage.label(np.tile(beside, 3))
    moved, found, stay = ring.copy(), [], []
    for (run,) in ndimage.find_objects(runs, count):
        # The ring is there three times, so that a stretch over its start is whole in the middle.
        if not size <= run.start < 2 * size:
            continue
        at = np.arange(run.start, run.stop) % size
        away = float(np.median(far[at]))
        new = ring.copy()
        new[at] = ring[at] + ndimage.median_filter(far[at], 9)[:, None] * out[at]
        around = np.arange(run.start - 12, run.stop + 12) % size
        better = to_and_fro(new[around]) < to_and_fro(ring[around])
        swerve = Swerve(new[at][[0, -1]], away, better, ring[at[far[at].argmax()]])
        if better:
            moved[at] = new[at]
            found.append(swerve)
        elif away >= THICK or not paper[at].mean() > 0.5:  # Else a line drawn on white paper.
            stay.append((len(at), swerve))
    if stay:  # One word is enough that a second edge runs beside the outline.
        found.append(max(stay, key=lambda pair: pair[0])[1])
    return moved, found


def outward(ring: np.ndarray) -> np.ndarray:
    """Unit directions across a ring, away from what it surrounds."""
    x, y = ring.T
    return normals(ring) * np.sign(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def aside(ring: np.ndarray, marked: np.ndarray) -> float:
    """How far a ring lies outside the marked line in the middle of all places, below 0 within."""
    line = resample(marked, True, STEP)
    near = line[spatial.cKDTree(line).query(ring)[1]]
    return float(((ring - near) * outward(ring)).sum(axis=1).mean())


def second_edge(edges: Edges, ring: np.ndarray, way: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """At which points the brightness changes once more in a direction, and how far away."""
    offsets, size = np.arange(0, 10.25, 0.25), len(ring)
    grid = ring + offsets[:, None, None] * way

    def shade(points):
        return ndimage.map_coordinates(
            edges.picture, [points[..., 1], points[..., 0]], order=1, mode="nearest"
        )

    seen = ndimage.gaussian_filter1d(shade(grid), 3, axis=1, mode="wrap")
    seen = ndimage.gaussian_filter1d(seen, 2, axis=0)
    beyond = abs(seen[-1] - seen[14])  # From 3.5 to 10 pixels.
    beside = beyond > np.maximum(edges.unlike, AGAIN * abs(seen[-1] - seen[0]))
    # The border of white paper is the edge itself, whatever runs beside it on the other side.
    beside &= shade(ring - 5 * way) < edges.paper - edges.unlike
    beside = ndimage.binary_closing(np.tile(beside, 3), np.ones(5))
    beside = ndimage.binary_opening(beside, np.ones(16))[size : 2 * size]
    slope = abs(np.gradient(seen, axis=0))[10:37]  # From 2.5 to 9 pixels.
    top = (slope[1:-1] >= slope[:-2]) & (slope[1:-1] > slope[2:])
    top &= slope[1:-1] > slope.max(axis=0) * LAST
    last = len(top) - 1 - top[::-1].argmax(axis=0)  # The farthest one, not the seal's own edge.
    return beside, offsets[11 + np.where(top.any(axis=0), last, slope[1:-1].argmax(axis=0))]


def smooth_course(line: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The stiffest curve that a line follows, and how far each point lies off it."""
    for stiffness in STIFF:
        weights = np.ones(len(line))
        for near in np.geomspace(8, 0.5, 30):  # A course that stretches off it hardly pull.
            course = curve(line, weights, stiffness)
            off = np.hypot(*(line - course).T)
            weights = 1 / (1 + (off / near) ** 2) ** 2
        if np.mean(off <= SWERVE) >= FOLLOWS:
            break
    return course, off


def steady_piece(edges: Edges, line: np.ndarray) -> tuple[np.ndarray, list[tuple[int, Swerve]]]:
    """A piece between two corners, and its swerves with the number of their first point."""
    if len(line) < LEAST:
        return line, []
    course, off = smooth_course(line)
    found, flat = [], line.copy()
    share = np.mean(off <= SWERVE)
    if share >= SMOOTH:  # One that follows it less well has swerves too, but none is laid back.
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
            there = share >= FOLLOWS and (
                on_edge(edges, course[run], across[run], away)
                or shade_ends(edges, course[run], line[run])
            )
            if away > edges.reported or not there:
                ends, k = course[[run.start, run.stop - 1]], run.start + int(off[run].argmax())
                found.append((run.start, Swerve(ends, away, there, line[k])))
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
    even = curve(line, np.ones(len(line)), 10 * SOFT)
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
