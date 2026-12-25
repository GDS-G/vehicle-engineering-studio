"""What two parts share, measured with lines. A look that does not depend on the kernel's cut.

The kernel at times finds nothing shared although two solids overlap, and reports no error. Here a
grid of lines runs through the triangles of both parts along X, Y and Z. Each line knows where it
is in the metal of one part and of the other, so the length in both is what they share there.
"""

from __future__ import annotations

from typing import NamedTuple

from .near import _across, _halved, both_views, off_where_near

STEP = 1.0  # Between two lines, in mm.
WIDE = 3.0  # On an overlap at least so wide a line of one of the three directions falls, in mm.
TURN = 0.5536  # The grid is turned, in radians: a strip along it would get a row too many or few.
SHORTEST = 0.05  # A shorter stretch in both parts does not count, in mm.
WIDEST = 10.0  # Radius of the ball around a triangle, so that its box is not much larger than it.
CELLS = 4_000_000  # Places of the grid looked at in one go.
LINES = 300_000  # Lines whose hits are held at one time.

ASKED = 40  # Pieces about which the solids are asked. Each place takes a moment.
PLACES = 8  # Stretches of one piece about which they are asked.
PROBES = 200  # Places in one piece that show how much of its volume the solids confirm.
UNSEEN_MM = 1.0  # If an overlap this deep can be missed, nothing is said about the pair.
ALIKE = 0.1  # Volumes from both looks that differ by a larger share are given as "about".
LOST = 0.001  # The same if more than this share of the lines goes wrong.
PIECE = 10.0  # Stretches in cubes of this size that touch hang together, in mm.


class Piece(NamedTuple):
    """Stretches that hang together."""

    volume: float  # In mm3.
    places: list  # Some in it, first the thickest.
    sure: bool  # Whether one of them is.
    probes: list = []  # noqa: RUF012  # Spread evenly over all of it.


class Shared(NamedTuple):
    """`at` lies in the middle of each stretch in both parts; `sure` if no triangle can cause it.

    `thick` is its length measured across the surface, so that a line that grazes counts for little.
    """

    at: object
    thick: object
    sure: object
    pieces: list[Piece]  # The largest first.
    depth: float  # An overlap this deep and at least WIDE wide cannot have been missed.
    rough: float  # Share by which the volume can be off, as few lines meet a small overlap.
    lost: float  # Share of the lines that do not leave a part as often as they enter it.


class Look(NamedTuple):
    """What two parts share by lines. With a doubt the answer is open, and never a pass."""

    pieces: list  # Volume in mm3 and a place, for each. The solids confirm the place.
    rough: float
    depth: float
    doubt: str | None
    at: tuple | None = None  # The place of a doubt that has one.
    denied: float = 0.0  # What the solids do not confirm, in mm3.
    probes: list = []  # noqa: RUF012  # Places spread over each piece.


class Inside:
    """Whether a point lies in the metal of a shape. A solid says it itself, not its triangles."""

    def __init__(self, shape):
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier

        self.solids = [BRepClass3d_SolidClassifier(s.wrapped) for s in shape.solids()]

    def __call__(self, point) -> bool:
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_IN

        for one in self.solids:
            one.Perform(gp_Pnt(*point), 1e-6)
            if one.State() == TopAbs_IN:
                return True
        return False


def said(error: Exception) -> str:
    """Type and text of an error, for the log."""
    return " ".join(f"{type(error).__name__}: {error}".split())[:300]


def why_not(error: Exception) -> str:
    """The same in short, for a result."""
    if isinstance(error, MemoryError):
        return "there was not enough memory"
    return f"it stopped with {type(error).__name__}"


def second_look(one, two, limit: float) -> Look:
    """For two shapes of build123d of which the kernel finds less than `limit` mm3 shared, or none.

    The kernel's cut at times gives nothing where solids overlap, without an error. So nothing
    found by it is no answer yet. What two parts that touch share is an empty list without a doubt.
    """
    try:
        meshes = [(m := both_views(shape)) and m[1] for shape in (one, two)]
    except Exception as error:
        return Look([], 0.0, 0.0, f"A second look was not possible: {why_not(error)}")
    return second_look_with((one, two), meshes, [Inside(s) for s in (one, two)], limit)


def second_look_with(shapes, meshes, holds, limit: float, why=(), name: str = "pair") -> Look:
    """The same with the second view of `both_views` and with tests that are there already.

    `why` says why one is missing.

    The triangles only show where to look: that a place lies in both parts is said by the solids.
    What they do not confirm is never left out silently: it is a doubt, unless it is small or the
    distance between triangles and surface explains it.
    """
    try:
        seen = None if any(m is None for m in meshes) else shared(*meshes)
    except Exception as error:  # Then nothing is known, which must not read as a pass.
        print(f"{name}: no second look, {said(error)}", flush=True)
        seen, why = None, [why_not(error)]
    if seen is None:
        reason = "A second look at what they share was not possible"
        return Look([], 0.0, 0.0, ": ".join([reason, *why[:1]]))
    sure_of, open_ones, probes = [], [], []
    for k, piece in enumerate(seen.pieces):
        asked = piece.places if piece.volume > limit else piece.places[:3]
        asked = asked if k < ASKED else []
        at = next((p for p in asked if all(held(p) for held in holds)), None)
        if at is None:
            open_ones.append(piece)
        else:
            sure_of.append((piece.volume, tuple(at)))
            probes.append(piece.probes)
    denied = sum(p.volume for p in open_ones)
    room = 1 + ALIKE + seen.rough
    unclear = [p for p in open_ones if p.sure]
    volume, known = sum(p.volume for p in unclear), sum(p[0] for p in sure_of)
    # Small is only what is small with all that the lines find for this pair.
    if unclear and (volume + (known if known <= limit else 0)) * room > limit:
        doubt = f"Lines find about {volume:.0f} mm3 in both parts that the solids do not confirm"
        return Look(
            sure_of, seen.rough, seen.depth, doubt, tuple(unclear[0].places[0]), denied, probes
        )
    if known > limit:
        return Look(sure_of, seen.rough, seen.depth, None, None, denied, probes)
    print(
        f"{name}: little or no place in both; {len(seen.at)} stretches, "
        f"{int(seen.sure.sum())} sure, {sum(p.volume for p in seen.pieces):.1f} mm3, "
        f"{seen.depth:.2f} mm can hide, {seen.lost:.4f} lost",
        flush=True,
    )
    doubt = None
    if seen.depth > UNSEEN_MM:
        doubt = "The kernel finds no overlap, but a surface is too uneven to be sure"
    elif seen.lost > LOST:
        doubt = "The kernel finds no overlap, but a surface has a gap: lines enter and do not leave"
    elif not sure_of:
        for shape, held in zip(shapes, holds[::-1], strict=True):  # A small solid in the other.
            if any((c := s.vertices()) and held(tuple(c[0])) for s in shape.solids()):
                doubt = "The kernel finds no overlap, but a corner of one part lies in the other"
    # Lines also find a little where two uneven surfaces touch. Below the limit that is no doubt.
    if not doubt and not sure_of and denied * room <= limit:
        sure_of = [(p.volume, tuple(p.places[0])) for p in open_ones]
    return Look(sure_of, seen.rough, seen.depth, doubt, None, denied)


def confirmed(look: Look, holds, limit: float) -> list[tuple]:
    """The pieces with as much of their volume as the solids confirm.

    Where a surface has a dent that its triangles do not show, lines find too much. The share of
    places that lie in both parts tells how much. It only corrects a volume and never clears a
    piece: one that would fall to the limit stays as it is.
    """
    found = []
    for (volume, at), probes in zip(look.pieces, look.probes, strict=False):
        if volume > limit and probes:
            real = volume * sum(all(held(p) for held in holds) for p in probes) / len(probes)
            volume = real if real > limit else volume
        found.append((volume, at))
    return found + list(look.pieces[len(found) :])


def shared(one, two) -> Shared | None:
    """Both as the second view of `both_views`. None if that takes too many triangles."""
    import numpy

    cut = _halved(*one, WIDEST), _halved(*two, WIDEST)
    depth = off_where_near(one, two)
    if None in cut:
        return None
    (a, off_a), (b, off_b) = cut
    low = numpy.maximum(a.min((0, 1)), b.min((0, 1)))
    high = numpy.minimum(a.max((0, 1)), b.max((0, 1)))
    depth += SHORTEST
    if (high <= low).any():
        empty = numpy.empty(0)
        return Shared(numpy.empty((0, 3)), empty, empty.astype(bool), [], depth, 0.0, 0.0)
    found, lines, lost = [], 0, 0
    for axis in range(3):
        made = _along(axis, a, off_a, b, off_b, low, high)
        found.append(made[:4])
        lines, lost = lines + made[4], lost + made[5]
    at, _, thick, sure = (numpy.concatenate(kind) for kind in zip(*found, strict=True))
    best = max(found, key=lambda made: len(made[1]))  # The more lines, the better the volume.
    lost = lost / lines if lines else 0.0
    rough = 1 / max(len(best[1]), 1) ** 0.5
    return Shared(at, thick, sure, _pieces(found), depth, rough, lost)


def _pieces(found) -> list[Piece]:
    """What hangs together. Each piece is measured in the direction in which most lines meet it."""
    import numpy
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    at, length, thick, sure = (numpy.concatenate(kind) for kind in zip(*found, strict=True))
    axis = numpy.repeat(numpy.arange(3), [len(made[0]) for made in found])
    if not len(at):
        return []
    cubes, own = numpy.unique((at / PIECE).round(), axis=0, return_inverse=True)
    pairs = cKDTree(cubes).query_pairs(1.8, output_type="ndarray")  # Also over a corner.
    links = coo_matrix((numpy.ones(len(pairs)), pairs.T), shape=(len(cubes), len(cubes)))
    piece = connected_components(links, directed=False)[1][own.ravel()]
    order = piece.argsort(kind="stable")
    pieces = []
    for mine in numpy.split(order, numpy.flatnonzero(numpy.diff(piece[order])) + 1):
        best = numpy.bincount(axis[mine], minlength=3).argmax()
        some = mine[axis[mine] == best]
        some = some[(-thick[some]).argsort()]
        volume = float(length[some].sum()) * STEP**2
        # The thickest stretch in a hollow part just touches the inner surface, and its middle lies
        # on it. So others are asked too, and each beside its middle as well.
        few = some[numpy.linspace(0, len(some) - 1, min(PLACES, len(some))).astype(int)]
        places = numpy.repeat(at[few], 3, 0)
        places[:, best] += (length[few, None] * (0, 0.25, -0.25)).ravel()
        # Evenly along all stretches put one after the other, so a long one has more of them.
        ends = length[some].cumsum()
        along = (numpy.arange(PROBES) + 0.5) / PROBES * ends[-1]
        one = numpy.searchsorted(ends, along).clip(max=len(some) - 1)
        probes = at[some[one]].copy()
        probes[:, best] += along - ends[one] + length[some[one]] / 2
        pieces.append(Piece(volume, places.tolist(), bool(sure[mine].any()), probes.tolist()))
    return sorted(pieces, key=lambda p: -p.volume)


def _along(axis: int, a, off_a, b, off_b, low, high):
    """Middle, length, thickness and certainty of each stretch in both parts, and lines used."""
    import numpy

    flat = [(axis + 1) % 3, (axis + 2) % 3]
    # Not on round numbers or on a diagonal, or a line can hit the side between two triangles.
    box = numpy.array([(u, v) for u in (low, high) for v in (low, high)])
    box = numpy.array([(u[flat[0]], v[flat[1]]) for u, v in box]) @ _turn()
    start = box.min(0) + numpy.array([0.2718281828, 0.5772156649]) * STEP
    count = numpy.maximum(numpy.ceil((box.max(0) - start) / STEP).astype(int), 0)
    if not count.all():
        return numpy.empty((0, 3)), *[numpy.empty(0)] * 2, numpy.empty(0, bool), 0, 0
    # Only lines through the box of both, and only triangles that such a line can meet.
    grid = numpy.stack(numpy.meshgrid(*(numpy.arange(n) for n in count), indexing="ij"), 2)
    lines = (start + grid.reshape(-1, 2) * STEP) @ _turn().T
    seen = ((lines >= low[flat]) & (lines <= high[flat])).all(1)
    near = []
    for tris, off in ((a, off_a), (b, off_b)):
        side = tris[:, :, flat]
        own = ((side.max(1) >= low[flat]) & (side.min(1) <= high[flat])).all(1)
        near.append((tris[own], off[own]))
    (a, off_a), (b, off_b) = near
    for tris in (a, b):  # Only a line that meets both parts is of use.
        met = numpy.zeros_like(seen)
        for ray, *_ in _hits(tris, axis, flat, start, count, seen):
            met[ray] = True
        seen = met
    used = numpy.add.reduceat(seen, numpy.arange(0, len(seen), count[1]), dtype=int)
    share = numpy.cumsum(used) // LINES
    made = []
    for k in numpy.unique(share[used > 0]):
        rows = numpy.flatnonzero(share == k)[[0, -1]]
        both = (a, off_a), (b, off_b)
        made.append(_in_both(axis, flat, both, start, count, seen, rows))
    if not made:
        return numpy.empty((0, 3)), *[numpy.empty(0)] * 2, numpy.empty(0, bool), 0, 0
    *found, lines, lost = zip(*made, strict=True)
    return *(numpy.concatenate(kind) for kind in found), sum(lines), sum(lost)


def _in_both(axis: int, flat: list[int], both, start, count, seen, rows):
    """The same for the lines in some rows of the grid, so that their hits fit in the memory."""
    import numpy

    events = []
    for part, (tris, off) in enumerate(both):
        across = _across(tris)
        for ray, height, way, own in _hits(tris, axis, flat, start, count, seen, rows):
            slope = abs(across[own, axis]) / numpy.linalg.norm(across[own], axis=1)
            events.append((ray, height, way, numpy.full(len(ray), part), off[own] / slope, slope))
    if not events:
        return numpy.empty((0, 3)), *[numpy.empty(0)] * 2, numpy.empty(0, bool), 0, 0
    ray, height, way, part, off, slope = (numpy.concatenate(e) for e in zip(*events, strict=True))
    order = numpy.lexsort((height, ray))
    ray, height, way, part, off, slope = (e[order] for e in (ray, height, way, part, off, slope))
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
    line = ray[:-1][good]
    place[:, flat] = (
        start + numpy.stack([line // count[1], line % count[1]], 1) * STEP
    ) @ _turn().T
    # Twice, because a line that only grazes a round surface stays near it for so much longer.
    sure = size[good] > 2 * (off[1:] + off[:-1])[good] + SHORTEST
    thick = size[good] * numpy.minimum(slope[1:], slope[:-1])[good]
    return place, size[good], thick, sure, len(first), int((~closed).sum())


def _turn():
    import numpy

    c, s = numpy.cos(TURN), numpy.sin(TURN)
    return numpy.array([(c, -s), (s, c)])


def _hits(tris, axis: int, flat: list[int], start, count, seen, rows=None):
    """In portions: line, height, +1 into the metal or -1 out of it, and triangle of each hit."""
    import numpy

    across = _across(tris)[:, axis]
    corners = (tris[:, :, flat] @ _turn() - start) / STEP
    least = numpy.maximum(numpy.ceil(corners.min(1)).astype(int), 0)
    most = numpy.minimum(numpy.floor(corners.max(1)).astype(int), count - 1)
    if rows is not None:
        least[:, 0] = numpy.maximum(least[:, 0], rows[0])
        most[:, 0] = numpy.minimum(most[:, 0], rows[1])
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
