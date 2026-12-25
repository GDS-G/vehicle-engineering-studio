"""What two parts share, measured with lines. A look that does not depend on the kernel's cut.

The kernel at times finds nothing shared although two solids overlap, and reports no error. Here a
grid of lines runs through the triangles of both parts along X, Y and Z. Each line knows where it
is in the metal of one part and of the other, so the length in both is what they share there.
"""

from __future__ import annotations

from typing import NamedTuple

from .near import _across, _halved

STEP = 1.0  # Between two lines, in mm.
WIDE = 3.0  # On an overlap at least so wide a line of one of the three directions falls, in mm.
SHORTEST = 0.05  # A shorter stretch in both parts does not count, in mm.
WIDEST = 10.0  # Radius of the ball around a triangle, so that its box is not much larger than it.
CELLS = 4_000_000  # Places of the grid looked at in one go.


PIECE = 10.0  # Stretches in cubes of this size that touch hang together, in mm.


class Shared(NamedTuple):
    """`at` lies in the middle of each stretch in both parts; `sure` if no triangle can cause it."""

    at: object
    length: object
    sure: object
    pieces: list  # Volume in mm3 and a place in it of all that hangs together.
    depth: float  # An overlap this deep and at least WIDE wide cannot have been missed.
    lost: float  # Share of the lines that do not leave a part as often as they enter it.


def shared(one, two) -> Shared | None:
    """Both as `covered` gives them. None if that takes too many triangles."""
    import numpy

    cut = _halved(*one, WIDEST), _halved(*two, WIDEST)
    if None in cut:
        return None
    (a, off_a), (b, off_b) = cut
    low = numpy.maximum(a.min((0, 1)), b.min((0, 1)))
    high = numpy.minimum(a.max((0, 1)), b.max((0, 1)))
    # Only the triangles where both parts are can hide something.
    depth = SHORTEST
    for tris, off in ((a, off_a), (b, off_b)):
        own = ((tris.max(1) >= low - 1) & (tris.min(1) <= high + 1)).all(1)
        depth += float(off[own].max(initial=0.0))
    if (high <= low).any():
        empty = numpy.empty(0)
        return Shared(numpy.empty((0, 3)), empty, empty.astype(bool), [], depth, 0.0)
    found, lines, lost = [], 0, 0
    for axis in range(3):
        made = _along(axis, a, off_a, b, off_b, low, high)
        found.append(made[:3])
        lines, lost = lines + made[3], lost + made[4]
    at, length, sure = (numpy.concatenate(kind) for kind in zip(*found, strict=True))
    best = max(found, key=lambda made: len(made[1]))  # The more lines, the better the volume.
    lost = lost / lines if lines else 0.0
    return Shared(at, length, sure, _pieces(*best[:2]), depth, lost)


def _pieces(at, length) -> list[tuple[float, tuple[float, float, float]]]:
    """Volume of each piece that hangs together, and a place in its thickest part."""
    import numpy
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    if not len(at):
        return []
    cubes, own = numpy.unique((at / PIECE).round(), axis=0, return_inverse=True)
    pairs = cKDTree(cubes).query_pairs(1.8, output_type="ndarray")  # Also over a corner.
    links = coo_matrix((numpy.ones(len(pairs)), pairs.T), shape=(len(cubes), len(cubes)))
    piece = connected_components(links, directed=False)[1][own.ravel()]
    found = []
    for k in range(piece.max() + 1):
        mine = numpy.flatnonzero(piece == k)
        thickest = at[mine[length[mine].argmax()]]
        found.append((float(length[mine].sum()) * STEP**2, tuple(thickest.tolist())))
    return found


def _along(axis: int, a, off_a, b, off_b, low, high):
    """Middle, length and certainty of each stretch in both parts, and how many lines were used."""
    import numpy

    flat = [(axis + 1) % 3, (axis + 2) % 3]
    # Not on round numbers or on a diagonal, or a line can hit the side between two triangles.
    start = low[flat] + numpy.array([0.2718281828, 0.5772156649]) * STEP
    count = numpy.maximum(numpy.ceil((high[flat] - start) / STEP).astype(int), 0)
    if not count.all():
        return numpy.empty((0, 3)), numpy.empty(0), numpy.empty(0, bool), 0, 0
    seen = numpy.ones(count[0] * count[1], bool)
    for tris in (a, b):  # Only a line that meets both parts is of use.
        met = numpy.zeros_like(seen)
        for ray, *_ in _hits(tris, axis, flat, start, count, seen):
            met[ray] = True
        seen = met
    events = []
    for part, (tris, off) in enumerate(((a, off_a), (b, off_b))):
        for ray, height, way, own in _hits(tris, axis, flat, start, count, seen):
            events.append((ray, height, way, numpy.full(len(ray), part), off[own]))
    if not events:
        return numpy.empty((0, 3)), numpy.empty(0), numpy.empty(0, bool), 0, 0
    ray, height, way, part, off = (numpy.concatenate(e) for e in zip(*events, strict=True))
    order = numpy.lexsort((height, ray))
    ray, height, way, part, off = (e[order] for e in (ray, height, way, part, off))
    first = numpy.flatnonzero(numpy.diff(ray, prepend=-1))
    lengths = numpy.diff(numpy.append(first, len(ray)))
    inside, closed = [], numpy.ones(len(first), bool)
    for k in (0, 1):
        run = numpy.cumsum(numpy.where(part == k, way, 0))
        before = numpy.concatenate(([0], run))[first]
        inside.append(run - numpy.repeat(before, lengths))
        # Each line enters the metal and leaves it, in turn.
        closed &= inside[-1][first + lengths - 1] == 0
        closed &= numpy.minimum.reduceat(inside[-1], first) >= 0
        closed &= numpy.maximum.reduceat(inside[-1], first) <= 1
    good = numpy.repeat(closed, lengths)[:-1] & (ray[1:] == ray[:-1])
    good &= (inside[0][:-1] > 0) & (inside[1][:-1] > 0)
    size = height[1:] - height[:-1]
    good &= size > SHORTEST
    place = numpy.empty((good.sum(), 3))
    place[:, axis] = ((height[1:] + height[:-1]) / 2)[good]
    place[:, flat[0]] = start[0] + (ray[:-1][good] // count[1]) * STEP
    place[:, flat[1]] = start[1] + (ray[:-1][good] % count[1]) * STEP
    sure = size[good] > (off[1:] + off[:-1])[good] + SHORTEST
    return place, size[good], sure, len(first), int((~closed).sum())


def _hits(tris, axis: int, flat: list[int], start, count, seen):
    """In portions: line, height, +1 into the metal or -1 out of it, and triangle of each hit."""
    import numpy

    across = _across(tris)[:, axis]
    corners = (tris[:, :, flat] - start) / STEP
    least = numpy.maximum(numpy.ceil(corners.min(1)).astype(int), 0)
    most = numpy.minimum(numpy.floor(corners.max(1)).astype(int), count - 1)
    size = numpy.maximum(most - least + 1, 0)
    cells = size[:, 0] * size[:, 1]
    used = numpy.flatnonzero((cells > 0) & (across != 0))
    portion = numpy.cumsum(cells[used]) // CELLS
    for k in numpy.unique(portion):
        own = used[portion == k]
        which = numpy.repeat(own, cells[own])
        step = numpy.arange(len(which)) - numpy.repeat(
            numpy.cumsum(cells[own]) - cells[own], cells[own]
        )
        u = least[which, 0] + step // size[which, 1]
        v = least[which, 1] + step % size[which, 1]
        keep = seen[u * count[1] + v]
        which, u, v = which[keep], u[keep], v[keep]
        p = corners[which]
        x, y = p[:, :, 0] - u[:, None], p[:, :, 1] - v[:, None]
        # Twice the area of the three triangles between the line and each side.
        share = numpy.stack(
            [x[:, i] * y[:, j] - x[:, j] * y[:, i] for i, j in ((1, 2), (2, 0), (0, 1))], 1
        )
        whole = share.sum(1)
        inside = ((share >= 0).all(1) | (share <= 0).all(1)) & (whole != 0)
        which, share, whole = which[inside], share[inside], whole[inside]
        height = (share * tris[which][:, :, axis]).sum(1) / whole
        way = numpy.where(across[which] < 0, 1, -1)
        yield u[inside] * count[1] + v[inside], height, way, which
