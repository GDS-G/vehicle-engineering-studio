"""How thick the metal of a part is, at places spread evenly over its surface."""

from __future__ import annotations

import math

EVERY = 20.0  # Between two places, in mm.
FEWEST, MOST = 200, 20_000  # Places on a part.
PATCH = 3  # So many wrong places have to lie together. A single one can be where sheets meet.
BESIDE = 2.0  # Two places lie together up to this many times the distance between places.
SURE = 10.0  # With so many places on an area, chance leaves fewer than PATCH once in 350 times.
ENOUGH = 200  # Wrong places after which a part is certainly wrong and nobody needs more.
OPEN = 0.01  # Share of the places that can stay without an answer.
SQUARE = 15.0  # Degrees. Where the faces of a sheet lean more, there is a rim, a nick or a fold.
ROUND, LOOKS = (4.0, 8.0), 120  # So far from there, and in so many directions, metal is looked for.
CLOSE, STEP = 10.0, 2.5  # How far round a single thin place to look again, and how closely.
AGAIN = 50  # So many single places are looked at again, the thinnest first.
TURNS, SLANT = 16, math.sqrt(0.5)  # Slanted lines all round, at 45 degrees.


def thicknesses(hits, tris, wanted: float, tolerance: float, thicker: bool = False) -> list[dict]:
    """What a part does about the thickness of its metal, as findings.

    `hits(start, way)` gives the distances at which a line meets the part. First straight through
    the metal. That is the width of the sheet on its rim, and the height of a wall at a corner, so
    places that are too thick are also measured on slanted lines all round, as deep as these reach.
    Those come out too small beside an edge, so they show only what is too thick.

    A line that comes out through a slanted rim cuts off a corner. That is no thin sheet, so such
    places are left out and counted. At a nick the metal goes on behind it, so that counts.
    Around a single thin place more lines are measured, because a narrow strip has room for one.
    """
    import numpy

    points, normals, spacing = _spread(tris)
    metal = _Metal(hits, float(numpy.linalg.norm(tris.max((0, 1)) - tris.min((0, 1)))) + 10)
    own = [metal(point, normal) for point, normal in zip(points, normals, strict=True)]
    thick = numpy.array([math.nan if e is None else e[1] - e[0] for e in own])
    unknown = int(numpy.isnan(thick).sum())
    common = {"unit": "mm", "spacing_mm": spacing}
    sure = math.sqrt(SURE) * spacing
    found = []
    if unknown > OPEN * len(points):
        reason = f"At {unknown} of {len(points)} places the thickness could not be measured"
        found.append({"status": "not_checked", "reason": reason})
    if unknown == len(points):
        return found

    def thinnest(limit) -> list[dict]:
        thin = numpy.flatnonzero(thick < limit - 1e-9)
        rim = [i for i in thin if metal.at_rim(tris, points[i], normals[i], own[i])]
        least = thick.copy()
        least[rim] = math.nan
        one = judged(least, limit, -1, len(points) - unknown - len(rim))
        single = numpy.flatnonzero(least < limit - 1e-9)
        if one["status"] == "not_met":
            single = single[least[single] < one["value"] - 1e-9]
        for i in single[least[single].argsort()][:AGAIN]:
            near = metal.around(tris, points[i], normals[i], limit - 1e-9)
            if near is not None and (one["status"] != "not_met" or near[0] < one["value"]):
                reason = f"A narrow place is thinner than {limit:g} mm"
                if one["status"] == "not_met":  # There is more of it than this place.
                    reason = one["reason"]
                here = {"value": near[0], "at_mm": near[1], "reason": reason}
                one = common | {"limit": limit, "worse": "lower", "status": "not_met"} | here
                break
        if rim:
            text = f"Places left out at a slanted rim: {len(rim)}"
            one["reason"] += f". {text}"
            if len(rim) > OPEN * len(points):
                return [{"status": "not_checked", "reason": f"{text}, too many to be sure"}, one]
        return [one]

    def judged(values, limit, way, looked) -> dict:
        """The worst place of those that lie together, or the worst that is right."""
        wrong = numpy.flatnonzero(way * (values - limit) > 1e-9)
        alone = wrong[~_together(points[wrong], BESIDE * spacing)]
        wrong = numpy.setdiff1d(wrong, alone)
        same = common | {"limit": limit, "worse": "higher" if way > 0 else "lower"}
        if len(wrong):
            # The worst that so many places together share. One alone can lie on a rim.
            order = wrong[(-way * values[wrong]).argsort()]
            low, high = PATCH, len(order)
            while low < high:
                some = (low + high) // 2
                if _together(points[order[:some]], BESIDE * spacing).any():
                    high = some
                else:
                    low = some + 1
            worst = order[low - 1]
            what = "thicker" if way > 0 else "thinner"
            reason = f"{len(wrong) + len(alone)} of {looked} places are {what} than {limit:g} mm"
            status = "not_met"
        else:
            right = numpy.flatnonzero(way * (values - limit) <= 1e-9)
            worst = right[(way * values[right]).argmax()] if len(right) else None
            reason = f"An area up to about {sure:.0f} x {sure:.0f} mm can be missed"
            if len(alone):
                reason += f"; {len(alone)} single places beyond it were left out"
            status = "met"
            if worst is None:
                return {"status": "not_checked", "reason": "No place could be measured"}
        value = float(values[worst])
        if status == "met":
            value = min(value, limit) if way > 0 else max(value, limit)
        at = tuple(map(float, points[worst]))
        return same | {"status": status, "value": value, "at_mm": at, "reason": reason}

    if thicker:
        return [*found, *thinnest(wanted + tolerance)]
    found += thinnest(wanted - tolerance)
    # In a mixed order, so that a part that is too thick everywhere is known after a few.
    high, over = wanted + tolerance, 0
    asked = numpy.flatnonzero(thick > high + 1e-9)
    asked = numpy.random.default_rng(2).permutation(asked)
    least = numpy.where(thick > high, math.nan, thick)
    for k, i in enumerate(asked):
        least[i] = metal.slanted(points[i], normals[i], own[i], wanted, high)
        over += least[i] > high
        if over >= ENOUGH and k + 1 < len(asked):
            wrong = numpy.flatnonzero(least > high)
            if _together(points[wrong], BESIDE * spacing).any():
                break
    looked = int((~numpy.isnan(least)).sum())
    return [*found, judged(least, high, 1, looked)]


def area(tris) -> float:
    import numpy

    corners = numpy.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    return float(numpy.linalg.norm(corners, axis=1).sum() / 2)


def _spread(tris):
    """Places on the surface, the same number on each part of it, with the way out of it."""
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
    return points, corners[chosen] / size[chosen][:, None], math.sqrt(whole / count)


def _together(points, reach: float):
    """Which places belong to a group of at least PATCH."""
    import numpy
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    if not len(points):
        return numpy.zeros(0, bool)
    pairs = cKDTree(points).query_pairs(reach, output_type="ndarray")
    links = coo_matrix((numpy.ones(len(pairs)), pairs.T), shape=(len(points), len(points)))
    group = connected_components(links, directed=False)[1]
    return numpy.bincount(group)[group] >= PATCH


class _Metal:
    def __init__(self, hits, reach: float):
        self.hits, self.reach = hits, reach

    def __call__(self, point, way) -> tuple[float, float] | None:
        """From where to where, seen from the point, the metal around or beside it reaches."""
        met = self.hits(tuple(point - way * self.reach), tuple(way))
        ends = [h - self.reach for i, h in enumerate(met) if i == 0 or h - met[i - 1] > 1e-6]
        if len(ends) % 2:
            return None  # The line ran along a face or exactly through an edge.
        pairs = list(zip(ends[::2], ends[1::2], strict=True))
        return min(pairs, key=lambda e: max(e[0], -e[1]), default=None)

    def at_rim(self, tris, point, way, ends) -> bool:
        """Whether the line cuts off the corner of a slanted rim, where the sheet ends."""
        import numpy

        a, b, c = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
        across = numpy.cross(way, c)
        size = numpy.einsum("ij,ij->i", b, across)
        start = point - a
        turned = numpy.cross(start, b)
        with numpy.errstate(divide="ignore", invalid="ignore"):
            s = numpy.einsum("ij,ij->i", start, across) / size
            t = turned @ way / size
            far = numpy.einsum("ij,ij->i", c, turned) / size
            met = (abs(size) > 1e-12) & (s >= -1e-6) & (t >= -1e-6) & (s + t <= 1 + 1e-6)
        met = numpy.flatnonzero(met)
        if not len(met):
            return False  # Nothing says that it is a rim, so the place counts.
        both = []
        for end in ends:
            one = met[abs(far[met] - end).argmin()]
            normal = numpy.cross(b[one], c[one])
            both.append(normal / numpy.linalg.norm(normal))
        if min(abs(n @ way) for n in both) >= math.cos(math.radians(SQUARE)):
            return False
        along = numpy.cross(*both)  # The two faces meet in this direction.
        if numpy.linalg.norm(along) < math.sin(math.radians(SQUARE / 2)):
            return False
        along /= numpy.linalg.norm(along)
        middle = point + way * (ends[0] + ends[1]) / 2
        return all(self.sides(middle, along, far) < 2 for far in ROUND)

    def sides(self, middle, along, far: float) -> int:
        """On how many sides, seen in this direction, the metal goes on from here.

        One at a rim, two at a nick or a fold.
        """
        import numpy

        first = numpy.cross(along, numpy.eye(3)[abs(along).argmin()])
        first /= numpy.linalg.norm(first)
        second = numpy.cross(along, first)
        inside = []
        for i in range(LOOKS):
            angle = 2 * math.pi * i / LOOKS
            aside = math.cos(angle) * first + math.sin(angle) * second
            ends = self(middle + far * aside, along)
            inside.append(ends is not None and ends[0] <= 0 <= ends[1])
        return sum(
            now and not before for now, before in zip(inside, [inside[-1], *inside], strict=False)
        )

    def around(self, tris, point, normal, limit: float):
        """The least that PATCH places near this one share, if they are all under the limit."""
        import numpy

        first = numpy.cross(normal, numpy.eye(3)[abs(normal).argmin()])
        first /= numpy.linalg.norm(first)
        second = numpy.cross(normal, first)
        steps, thin, at = numpy.arange(-CLOSE, CLOSE + STEP / 2, STEP), [], []
        for u in steps:
            for v in steps:
                spot = point + u * first + v * second
                ends = self(spot, normal)
                # Beside the sheet the line meets other metal, or none.
                if ends is None or min(map(abs, ends)) > 1 or ends[1] - ends[0] >= limit:
                    continue
                if not self.at_rim(tris, spot, normal, ends):
                    thin.append(ends[1] - ends[0])
                    at.append(spot + normal * ends[1])
        order = numpy.argsort(thin)
        for count in range(PATCH, len(order) + 1):
            if _together(numpy.array(at)[order[:count]], BESIDE * STEP).any():
                return float(thin[order[count - 1]]), tuple(map(float, at[order[count - 1]]))
        return None

    def slanted(self, point, normal, own, wanted: float, enough: float) -> float:
        """The least depth on slanted lines all round. Below `enough` it need not be exact."""
        import numpy

        thick = own[1] - own[0]
        # A little below the surface, on the side where the metal is.
        way = normal if abs(own[0]) < abs(own[1]) else -normal
        below = point + way * min(wanted, thick) / 100
        first = numpy.cross(normal, numpy.eye(3)[abs(normal).argmin()])
        first /= numpy.linalg.norm(first)
        second = numpy.cross(normal, first)
        for i in range(TURNS):
            angle = 2 * math.pi * (i * 7 % TURNS) / TURNS  # Far from the last one each time.
            aside = math.cos(angle) * first + math.sin(angle) * second
            across = self(below, (way + aside) * SLANT)
            if across and across[0] <= 0 <= across[1]:
                thick = min(thick, across[1] * SLANT)
            if thick <= enough:
                break
        return float(thick)
