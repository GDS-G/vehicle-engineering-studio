"""How thick the metal of a part is, at places spread evenly over its surface."""

from __future__ import annotations

import math

EVERY = 20.0  # Between two places, in mm.
FEWEST, MOST = 200, 4000  # Places on a part.
LEFT_OUT = 0.01  # Share of the places at each end that can lie where sheets meet.
TURNS, SLANT = 16, math.sqrt(0.5)  # Slanted lines all round, at 45 degrees.


def thicknesses(hits, tris, wanted: float) -> tuple[list[tuple], list[tuple], float]:
    """Thickness and place, rising, in two ways, and the distance between the places.

    `hits(start, way)` gives the distances at which a line meets the part. First straight through
    the metal. That is the width of the sheet on its rim, and the height of a wall at a corner, so
    places above `wanted` are also measured on slanted lines all round, as deep as these reach.
    Those come out too small beside an edge, so they show only what is too thick.
    """
    import numpy

    corners = numpy.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    size = numpy.linalg.norm(corners, axis=1)
    whole = size.sum() / 2
    count = int(numpy.clip(whole / EVERY**2, FEWEST, MOST))
    chosen = numpy.searchsorted(size.cumsum(), (numpy.arange(count) + 0.5) / count * size.sum())
    chosen = chosen.clip(0, len(tris) - 1)
    pick = numpy.random.default_rng(1).random((count, 2))
    pick = numpy.where(pick.sum(1, keepdims=True) > 1, 1 - pick, pick)
    a, b, c = tris[chosen].transpose(1, 0, 2)
    points = a + pick[:, :1] * (b - a) + pick[:, 1:] * (c - a)
    normals = corners[chosen] / size[chosen][:, None]
    reach = float(numpy.linalg.norm(tris.max((0, 1)) - tris.min((0, 1)))) + 10

    def metal(point, way) -> tuple[float, float] | None:
        """From where to where, seen from the point, the metal around or beside it reaches."""
        met = hits(tuple(point - way * reach), tuple(way))
        ends = [h - reach for i, h in enumerate(met) if i == 0 or h - met[i - 1] > 1e-6]
        if len(ends) % 2:
            return None  # The line ran along a face or exactly through an edge.
        pairs = list(zip(ends[::2], ends[1::2], strict=True))
        return min(pairs, key=lambda e: max(e[0], -e[1]), default=None)

    straight, slanted = [], []
    for point, normal in zip(points, normals, strict=True):
        own = metal(point, normal)
        if own is None:
            continue
        thick = own[1] - own[0]
        at = tuple(map(float, point))
        straight.append((float(thick), at))
        if thick > wanted:
            # A little below the surface, on the side where the metal is.
            way = normal if abs(own[0]) < abs(own[1]) else -normal
            below = point + way * min(wanted, thick) / 100
            first = numpy.cross(normal, numpy.eye(3)[abs(normal).argmin()])
            first /= numpy.linalg.norm(first)
            second = numpy.cross(normal, first)
            for i in range(TURNS):
                angle = 2 * math.pi * i / TURNS
                aside = math.cos(angle) * first + math.sin(angle) * second
                across = metal(below, (way + aside) * SLANT)
                if across and across[0] <= 0 <= across[1]:
                    thick = min(thick, across[1] * SLANT)
        slanted.append((float(thick), at))
    return sorted(straight), sorted(slanted), math.sqrt(whole / count)


def ends(straight: list[tuple], slanted: list[tuple]) -> tuple[tuple, tuple]:
    """The thinnest and the thickest place, without the few that lie where sheets meet."""
    skip = math.floor(LEFT_OUT * len(straight))
    return straight[skip], slanted[-1 - skip]
