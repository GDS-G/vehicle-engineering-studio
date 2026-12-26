"""Measures finished parts for the rules, in a process of its own. See `check.py`."""

from __future__ import annotations

import functools
import itertools
import math
import time
from pathlib import Path

from ves.generators.measure import SLACK_MM, _boxes_apart, work

from .lines import ALIKE, Inside, Look, confirmed, said, second_look_with, why_not
from .near import both_views, box_of, surfaces_apart
from .report import MOST_PARTS, NEAR_MM
from .shares import whole_answer
from .subject import STEP_FILES
from .thickness import area, thicknesses

MOST_SHOWN = 20  # Wrong faces of one part, each as a finding of its own.
TOUCH_MM = 0.05  # Parts this near touch.
BESIDE = 0.05  # Lines this far beside one that met nothing have to meet nothing either.
LONGEST = 20_000  # Lines for one place. Beyond that they stand further apart, and it says so.
FAR = 1e5


def _box(shape) -> list[tuple[float, float]]:
    """A box that surely holds the shape. Endless where that is not known."""
    return [(float(low), float(high)) for low, high in zip(*box_of(shape), strict=True)]


def above(parts: Parts, names) -> float:
    """A height over all these parts, from which lines look down. They reach as far as `FAR`."""
    return min(max((parts.boxes[n][2][1] for n in names), default=0.0) + 1, FAR / 2)


class Parts:
    """The parts that could be read, and why the others could not."""

    def __init__(self, entries: list[dict], missing: list[str] = ()):
        from build123d import import_brep, import_step

        self.shapes, self.wrong, self.roles, self.boxes = {}, {}, {}, {}
        self.missing = set(missing)
        self.finders: dict = {}
        self.insides: dict = {}
        self.seams: dict = {}
        self.meshes: dict = {}
        self.unmeshed: dict = {}  # Why a part has no triangles.
        for entry in entries:
            name = entry["name"]
            self.roles[name] = entry["role"]
            if entry["wrong"]:
                self.wrong[name] = entry["wrong"]
                continue
            try:
                path = Path(entry["file"])
                read = import_step if path.suffix.lower() in STEP_FILES else import_brep
                shape = read(path)
                if shape is None or not shape.faces():
                    raise ValueError("no faces")
                self.shapes[name], self.boxes[name] = shape, _box(shape)
            except Exception as error:  # The kernel raises many unrelated types.
                self.wrong[name] = f"The kernel cannot read it: {type(error).__name__}"

    def hits(self, name: str, start, direction) -> list[float]:
        """Distances from the start at which a line meets the surface of a part, rising."""
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

        if name not in self.finders:
            self.finders[name] = IntCurvesFace_ShapeIntersector()
            self.finders[name].Load(self.shapes[name].wrapped, 1e-6)
        finder = self.finders[name]
        finder.Perform(gp_Lin(gp_Pnt(*start), gp_Dir(*direction)), 0, FAR)
        return sorted(finder.WParameter(i) for i in range(1, finder.NbPnt() + 1))

    def struck(self, name: str, start, direction, reach: float):
        """The first surface that a line meets: how far away, and how far it faces the start.

        1 is a surface square to the line, 0 one along it. Below 0 the line started in the metal.
        None if there is none within the reach.
        """
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Vec
        from OCP.TopAbs import TopAbs_REVERSED

        ends = [[s, s + reach * d] for s, d in zip(start, direction, strict=True)]
        if any(
            max(e) < low or min(e) > high
            for e, (low, high) in zip(ends, self.boxes[name], strict=True)
        ):
            return None
        self.hits(name, start, direction)  # Makes the finder.
        finder = self.finders[name]
        finder.Perform(gp_Lin(gp_Pnt(*start), gp_Dir(*direction)), 0, reach)
        if not finder.NbPnt():
            return None
        i = min(range(1, finder.NbPnt() + 1), key=finder.WParameter)
        face, at, u, v = finder.Face(i), gp_Pnt(), gp_Vec(), gp_Vec()
        surface = BRepAdaptor_Surface(face)
        surface.D1(finder.UParameter(i), finder.VParameter(i), at, u, v)
        normal = u.Crossed(v)
        if normal.Magnitude() < 1e-12:
            return finder.WParameter(i), 0.0
        facing = -normal.Dot(gp_Vec(*direction)) / normal.Magnitude()
        if face.Orientation() == TopAbs_REVERSED:
            facing = -facing
        return finder.WParameter(i), facing

    def normals(self, name: str, start, direction) -> list[tuple[float, tuple | None]]:
        """The same as `hits`, each with the unit normal of the surface, up to its sign."""
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.gp import gp_Pnt, gp_Vec

        self.hits(name, start, direction)
        finder, found = self.finders[name], []
        for i in range(1, finder.NbPnt() + 1):
            at, u, v = gp_Pnt(), gp_Vec(), gp_Vec()
            surface = BRepAdaptor_Surface(finder.Face(i))
            surface.D1(finder.UParameter(i), finder.VParameter(i), at, u, v)
            normal = u.Crossed(v)
            size = normal.Magnitude()
            way = (
                (normal.X() / size, normal.Y() / size, normal.Z() / size) if size > 1e-12 else None
            )
            found.append((finder.WParameter(i), way))
        return found

    def holds(self, name: str, point) -> bool:
        """Whether a point lies in the metal of a part."""
        if name not in self.insides:
            self.insides[name] = Inside(self.shapes[name])
        return self.insides[name](point)

    def within(self, name: str):
        """The same as a test for this part alone."""
        return functools.partial(self.holds, name)

    def mesh(self, name: str):
        """Its surface as triangles, see `both_views` in `near.py`, or None."""
        if name not in self.meshes:
            self.meshes[name] = None  # So that a part that fails is not tried for each pair.
            try:
                self.meshes[name] = both_views(self.shapes[name])
            except Exception as error:
                print(f"{name}: no triangles, {said(error)}", flush=True)
                self.unmeshed[name] = why_not(error)
        return self.meshes[name]

    def apart(self, a: str, b: str) -> bool:
        """Whether two parts certainly share nothing. False means that the kernel has to look."""
        if None in [self.mesh(name) for name in (a, b)]:
            return False
        if not surfaces_apart(self.meshes[a][0], self.meshes[b][0]):
            return False
        # Their surfaces never meet, so each solid lies wholly inside the other part or outside.
        for one, other in ((a, b), (b, a)):
            for solid in self.shapes[one].solids():
                corners = solid.vertices()
                if not corners or self.holds(other, tuple(corners[0])):
                    return False
        return True


def first(items):
    return items[0]


def unread(parts: Parts, names) -> list[dict]:
    return [
        {"status": "not_checked", "parts": [n], "reason": parts.wrong[n]}
        for n in names
        if n in parts.wrong
    ]


def valid_solid(parts: Parts, names: list[str], check: dict, places) -> list[dict]:
    found = unread(parts, names)
    for finding in found:
        if finding["parts"][0] in parts.missing:
            finding["status"] = "not_met"  # What is not there is no valid solid.
    for name in (n for n in names if n in parts.shapes):
        shape = parts.shapes[name]
        solids = shape.solids()
        loose = len(shape.faces()) - sum(len(s.faces()) for s in solids)
        why, spots = None, [None]
        if len(solids) != 1:
            why = f"It has {len(solids)} solids instead of one"
        elif loose:
            why = f"{loose} faces belong to no solid"
        elif not solids[0].is_valid:
            why = "The kernel calls the solid invalid"
            if bad := bad_faces(solids[0]):
                why = f"{why}: {len(bad)} of its {len(solids[0].faces())} faces are wrong"
                if len(bad) > MOST_SHOWN:
                    why = f"{why}; {MOST_SHOWN} of them are shown"
                spots = bad[:MOST_SHOWN]
                if len(bad) > MOST_SHOWN:  # Without a place, so it is not accepted with them.
                    spots.append(None)
        elif not all(shell.wrapped.Closed() for shell in solids[0].shells()):
            why = "The solid is not closed"
        elif solids[0].volume <= 0:
            why = "The solid is inside out"
        same = {"status": "not_met" if why else "met", "parts": [name], "reason": why}
        found += [same | {"at_mm": at} for at in spots]
    return found


def bad_faces(solid) -> list[tuple[float, float, float]]:
    """A place on each face that the kernel calls wrong. None if only the whole is wrong.

    The faces come in the order of the file, so the same part gives the same places each time.
    """
    from OCP.BRepCheck import BRepCheck_Analyzer

    def on(face):
        try:
            return tuple(face.edges()[0].position_at(0.5))
        except Exception:  # So broken that not even its edge can be read.
            return tuple(face.bounding_box().center())

    looked = BRepCheck_Analyzer(solid.wrapped)
    return [on(f) for f in solid.faces() if not looked.IsValid(f.wrapped)]


def no_shared_volume(parts: Parts, names: list[str], check: dict, places) -> list[dict]:
    """One finding for each place where two parts share more than the limit."""
    found, tally = shared_volumes(parts, names, check)
    return whole_answer(found, [tally], check)


def shared_volumes(parts: Parts, names: list[str], check: dict, share=(0, 1), about=None):
    """The findings of every n-th pair, and what `whole_answer` needs to know of the others.

    `about` names the parts of which each pair has at least one. Without it all pairs count.
    """
    number, count = share
    found, most, unseen, denied = unread(parts, names), 0.0, 0.0, 0.0
    limit, compared, apart = check["noise_mm3"], 0, 0
    solids = {}
    for name in (n for n in names if n in parts.shapes):
        own = parts.shapes[name].solids()
        if own and all(s.volume > 0 for s in own):
            solids[name] = own
            continue
        reason = "Its solid is inside out" if own else "It has no solid"
        found.append({"status": "not_checked", "parts": [name], "reason": reason})
    if number:
        found = []  # What concerns one part alone is said by the first share.
    pairs = [
        pair for pair in itertools.combinations(solids, 2) if about is None or {*pair} & {*about}
    ]
    for a, b in pairs[number::count]:
        if _boxes_apart(parts.boxes[a], parts.boxes[b]) > 0:
            continue
        start = time.perf_counter()
        try:
            if parts.apart(a, b):
                apart += 1
                print(f"{a} / {b}: apart, {time.perf_counter() - start:.1f} s", flush=True)
                continue
            shared = [p for x in solids[a] for y in solids[b] for p in shared_pieces(x, y)]
        except Exception as error:
            print(f"{a} / {b}: stopped, {said(error)}", flush=True)
            reason = f"The look for a shared volume gave nothing: {why_not(error)}"
            found.append({"status": "not_checked", "parts": [a, b], "reason": reason})
            continue
        compared += 1
        volume, took = sum(p[0] for p in shared), time.perf_counter() - start
        look = second_look(parts, a, b, limit)
        by_lines, seen = look.pieces, sum(p[0] for p in look.pieces)
        print(
            f"{a} / {b}: {volume:.0f} mm3, {took:.1f} s; by lines {seen:.0f} mm3, "
            f"{time.perf_counter() - start - took:.1f} s",
            flush=True,
        )
        open_place = {"status": "not_checked", "parts": [a, b], "reason": look.doubt}
        if volume > limit >= seen and (at := _wrongly_whole(parts, a, b, shared, solids)):
            reason = (
                "The kernel says that a whole solid of one part lies in the other, but neither "
            )
            reason += "lines through both nor its corners confirm that"
            found.append(open_place | {"reason": reason, "at_mm": at})
            continue
        how = None
        differ = abs(volume - seen) > (ALIKE + look.rough) * max(volume, seen)
        more = sum(p[0] > limit for p in by_lines) > len(shared)  # The kernel lost a place.
        if max(volume, seen) > limit and (differ or more):
            # Where both answer and differ, the kernel was the one in error. But if the
            # solids deny a part of it, the lines only count if they still find more.
            wins = seen > (volume if look.doubt or look.denied > limit else limit)
            if wins and seen > volume > limit:  # The overlap is certain, only its size is not.
                by_lines = confirmed(look, [parts.within(n) for n in (a, b)], limit)
                seen = sum(p[0] for p in by_lines)
                wins = more or seen > volume
            how = f"About; the kernel finds {volume:.0f} mm3, lines through both parts {seen:.0f}"
            if wins:
                shared, volume = by_lines, seen
        if look.doubt and (look.at or volume <= limit):
            found.append(open_place | ({"at_mm": look.at} if look.at else {}))
        if volume <= limit:
            if not look.doubt:
                most = max(most, min(max(volume, seen), limit))
                unseen = max(unseen, look.depth)
                denied = max(denied, look.denied)
            continue
        groups = by_place(shared)
        large = [(value, at, how) for value, at in groups if value > limit]
        small = [g for g in groups if g[0] <= limit]
        if (rest := sum(g[0] for g in small)) > limit:
            large.append((rest, small[0][1], f"{len(small)} small places together"))
        found += [
            {
                "status": "not_met",
                "parts": [a, b],
                "value": value,
                "unit": "mm3",
                "limit": limit,
                "at_mm": at,
                "reason": reason,
            }
            for value, at, reason in large
        ]
    tally = {"pairs": len(pairs), "compared": compared, "apart": apart, "most": most}
    return found, tally | {"unseen": unseen, "denied": denied}


def _wrongly_whole(parts: Parts, a: str, b: str, shared, solids):
    """The place, if the kernel names a whole solid of one part, but not all its corners are inside.

    That happens with free surfaces: a small plate with one corner in a bump came back in whole.
    """
    for one, other in ((a, b), (b, a)):
        for solid in solids[one]:
            at = next(
                (at for v, at in shared if abs(v - solid.volume) <= 1e-3 * solid.volume), None
            )
            corners = [tuple(c) for c in solid.vertices()]
            if at and corners and not all(parts.holds(other, c) for c in corners):
                return at
    return None


def second_look(parts: Parts, a: str, b: str, limit: float) -> Look:
    """The look of `lines.py`, with what is known of both parts already."""
    names = (a, b)
    why = [f"{n} could not be measured, {parts.unmeshed[n]}" for n in names if n in parts.unmeshed]
    return second_look_with(
        [parts.shapes[n] for n in names],
        [(m := parts.meshes[n]) and m[1] for n in names],
        [parts.within(n) for n in names],
        limit,
        why,
        f"{a} / {b}",
    )


def shared_pieces(a, b) -> list[tuple[float, tuple[float, float, float]]]:
    """Volume and middle of each piece that lies in both solids."""
    from build123d import Shape
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.collections import List_TopoDS_Shape

    # The kernel at times finds nothing where solids overlap. With a small tolerance it does.
    for slack in (0.0, SLACK_MM):
        call = BRepAlgoAPI_Common()
        for shape, use in ((a, call.SetArguments), (b, call.SetTools)):
            shapes = List_TopoDS_Shape()
            shapes.Append(shape.wrapped)
            use(shapes)
        call.SetFuzzyValue(slack)
        call.SetNonDestructive(True)
        call.SetRunParallel(True)
        call.Build()
        if not call.IsDone():
            raise RuntimeError("The kernel could not intersect the parts")
        shared = Shape.cast(call.Shape())
        pieces = [(abs(p.volume), tuple(p.center())) for p in (shared.solids() if shared else [])]
        if pieces := [p for p in pieces if p[0] > 0]:
            return pieces
    return []


def by_place(pieces: list) -> list:
    """Pieces near a larger one count as one place with it. The largest place comes first."""
    left, groups = sorted(pieces, reverse=True), []
    while left:
        at = left[0][1]
        near = [p for p in left if math.dist(p[1], at) <= NEAR_MM]
        left = [p for p in left if math.dist(p[1], at) > NEAR_MM]
        groups.append((sum(p[0] for p in near), at))
    return sorted(groups, reverse=True)


def grid(outline: list, spacing: float, margin: float) -> tuple[list[tuple[float, float]], float]:
    """Places inside a closed line, further than the margin from it, and their spacing."""
    low = [min(p[i] for p in outline) for i in (0, 1)]
    high = [max(p[i] for p in outline) for i in (0, 1)]
    size = [b - a for a, b in zip(low, high, strict=True)]
    spacing = max(spacing, math.sqrt(size[0] * size[1] / LONGEST))
    counts = [max(1, math.ceil(s / spacing)) for s in size]
    steps = [s / c for s, c in zip(size, counts, strict=True)]
    places = []
    for i, j in itertools.product(*(range(c) for c in counts)):
        p = low[0] + (i + 0.5) * steps[0], low[1] + (j + 0.5) * steps[1]
        if inside(p, outline) and edge_distance(p, outline) > margin:
            places.append(p)
    return places, max(steps)


def pieces(outline: list):
    return zip(outline, [*outline[1:], outline[0]], strict=True)


def inside(p, outline: list) -> bool:
    crossed = False
    for a, b in pieces(outline):
        if (a[1] > p[1]) != (b[1] > p[1]):
            crossed ^= p[0] < a[0] + (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1])
    return crossed


def edge_distance(p, outline: list) -> float:
    least = math.inf
    for a, b in pieces(outline):
        run = b[0] - a[0], b[1] - a[1]
        length = run[0] ** 2 + run[1] ** 2
        t = ((p[0] - a[0]) * run[0] + (p[1] - a[1]) * run[1]) / length if length else 0.0
        t = min(max(t, 0.0), 1.0)
        least = min(least, math.dist(p, (a[0] + t * run[0], a[1] + t * run[1])))
    return least


def free_opening(parts: Parts, names: list[str], check: dict, places: list[dict]) -> list[dict]:
    counted = [n for n in names if parts.roles[n] not in check["closed_by"]]
    found = unread(parts, counted)
    known = [n for n in counted if n in parts.shapes]
    top = above(parts, known)
    for place in places:
        spots, spacing = grid(place["outline"], check["spacing_mm"], check["margin_mm"])
        common = {"place": place["name"], "spacing_mm": spacing}
        if not spots:
            reason = "The opening is smaller than the margin beside its edge"
            found.append(common | {"status": "not_checked", "reason": reason})
            continue
        # A look that meets nothing at any depth says that the opening is stated beside the metal,
        # or that nothing closes it below.
        if not any(
            _under(parts.boxes[n], x, y) and parts.hits(n, (x, y, top), (0, 0, -1))
            for n in known
            for x, y in spots
        ):
            reason = "No line down through the opening meets a part at any depth"
            found.append(common | {"status": "not_checked", "reason": reason})
            continue
        floor, highest, blocked, by = place["free_down_to_mm"], None, 0, {}
        for x, y in spots:
            first = None
            for name in known:
                if not (_under(parts.boxes[name], x, y) and parts.boxes[name][2][1] > floor):
                    continue
                hits = parts.hits(name, (x, y, top), (0, 0, -1))
                if hits and top - hits[0] > floor and (first is None or top - hits[0] > first[2]):
                    first = x, y, top - hits[0]
                    met = name
            if first:
                blocked += 1
                by[met] = max(by.get(met, first[2]), first[2])
                if highest is None or first[2] > highest[2]:
                    highest = first
        reason = f"{blocked} of {len(spots)} lines meet a part" if blocked else None
        if len(by) > MOST_PARTS:
            reason += f"; {len(by)} parts, the highest {MOST_PARTS} are named"
        named = sorted(by, key=by.get, reverse=True)[:MOST_PARTS]
        found.append(
            common
            | {
                "status": "not_met" if blocked else "met",
                "parts": sorted(named),
                "value": 100 * blocked / len(spots),
                "unit": "percent",
                "limit": 0,
                "at_mm": highest,
                "reason": reason,
            }
        )
    return found


def _under(box, x: float, y: float) -> bool:
    """Whether a line straight down meets the box."""
    return box[0][0] <= x <= box[0][1] and box[1][0] <= y <= box[1][1]


def no_way_through(parts: Parts, names: list[str], check: dict, places: list[dict]) -> list[dict]:
    found = []
    for place in places:
        if bad := unread(parts, place["parts"]):
            found += [f | {"place": place["name"]} for f in bad]
            continue
        spots, spacing = grid(place["outline"], check["spacing_mm"], 0.0)
        low, high = place["across_mm"]

        def closed(x, z, place=place, low=low, high=high) -> bool:
            for name in place["parts"]:
                hits = parts.hits(name, (x, low, z), (0, 1, 0))
                # Without a surface on the way, the line lies all in the metal or all outside.
                if any(h <= high - low for h in hits) or parts.holds(name, (x, low, z)):
                    return True
            return False

        holes = []
        for x, z in spots:
            # A line that runs exactly along the edge between two faces can miss both.
            around = [(0, 0), *itertools.product((-BESIDE, BESIDE), repeat=2)]
            if not any(closed(x + a, z + b) for a, b in around):
                holes.append((x, z))
        worst = biggest(holes, spacing)
        found.append(
            {
                "place": place["name"],
                "parts": place["parts"],
                "spacing_mm": spacing,
                "status": "not_met" if holes else "met",
                "value": 100 * len(holes) / len(spots),
                "unit": "percent",
                "limit": 0,
                "at_mm": (worst[0], (low + high) / 2, worst[1]) if worst else None,
                "reason": f"{len(holes)} of {len(spots)} lines go through" if holes else None,
            }  # fmt: skip
        ) if spots else found.append(
            {"place": place["name"], "status": "not_checked", "reason": "The pillar has no area"}
        )
    return found


def biggest(places: list, spacing: float):
    """The middle place of the largest group of neighbours."""
    left, best = set(places), []
    while left:
        group, todo = [], [left.pop()]
        while todo:
            p = todo.pop()
            group.append(p)
            near = {q for q in left if math.dist(p, q) < 1.5 * spacing}
            left -= near
            todo += near
        best = max(best, group, key=len)
    if not best:
        return None
    middle = [sum(p[i] for p in best) / len(best) for i in (0, 1)]
    return min(best, key=lambda p: math.dist(p, middle))


@functools.cache
def _seam_kernel():
    from ves.cad.worker import load_kernel

    load_kernel()
    from ves.cad import fit_kernel

    return fit_kernel


def seam_line(parts: Parts, place: dict) -> dict:
    """The whole edge of a part, measured once for all rules, or the reason why not."""
    if place["name"] not in parts.seams:
        from ves.cad.fit import SeamLine
        from ves.cad.report import CadError

        own, *others = place["parts"]
        rule = SeamLine(
            faces_b=place["skin"],
            depth_mm=place["depth_mm"],
            corners=place["corners"],
            inward_bends=place["inward_bends"],
        )
        try:
            around = [s for n in others for s in parts.shapes[n].solids()]
            found = _seam_kernel().read_line(around, list(parts.shapes[own].solids()), rule)
        except CadError as error:
            found = {"reason": f"The edge could not be measured: {error}"}
        parts.seams[place["name"]] = found
    return parts.seams[place["name"]]


def _of_places(measured):
    """A check that looks at each stated place whose parts could all be read."""

    def check_places(parts: Parts, names: list[str], check: dict, places: list[dict]) -> list[dict]:
        found = []
        for place in places:
            made = unread(parts, place["parts"]) or measured(parts, check, place)
            found += [{"parts": place["parts"], "place": place["name"]} | f for f in made]
        return found

    return check_places


# What the measurement of an edge can report. The first are for `seam_width`, the second for
# `smooth_edge`; the others need a limit that the rules do not pass on.
NOT_MEASURED = {
    "no_wall": "the edge has no wall at this depth",
    "no_neighbour": "no other part lies beside the edge",
    "in_round": "the edge is still round at this depth",
    "no_skin": "there is no skin beside the edge",
}
NOT_SMOOTH = {"dent", "kink", "corners", "inward_bends", "uneven_round"}
OF_OTHERS = {"overlap", "gap_too_small", "gap_too_large", "not_flush"}


WHOLE_EDGE = 0.99  # Share of the outline of the skin that has to be measured.


def left_open(seen: dict) -> list[dict]:
    """What keeps every rule about this edge from being met: a part of the edge that was not
    measured, or a kind of fault that no rule knows. Left out, it would read as a good edge."""
    known = {*NOT_MEASURED, *NOT_SMOOTH, *OF_OTHERS}
    found = [f for f in seen["line"]["faults"] if f["kind"] not in known]
    found += [k for k in seen["kinks"] if k["kind"] not in ("kink", "corner")]
    found += [d for d in seen["dents"] if d["kind"] not in ("dent", "inward_bend", "long_curve")]
    found += [r for r in seen.get("rounds", ()) if r["kind"] != "uneven_round"]
    reason = "The measurement reports a fault that this rule does not know: "
    made = [
        {"status": "not_checked", "reason": reason + f["kind"], "at_mm": tuple(f["at_mm"])}
        for f in found
    ]
    outline = seen.get("outline", {"share": 1})
    if not outline["share"] >= WHOLE_EDGE:
        reason = f"Only {outline['read_mm']:.0f} of {outline['expected_mm']:.0f} mm of the edge "
        reason += "were measured. The skin falls apart into separate pieces"
        made.append({"status": "not_checked", "reason": reason})
    return made


@_of_places
def seam_width(parts: Parts, check: dict, place: dict) -> list[dict]:
    """The gap along the whole edge, each stretch against what counts beside the part there."""
    seen = seam_line(parts, place)
    if "reason" in seen:
        return [{"status": "not_checked", "reason": seen["reason"]}]
    line, found = seen["line"], []
    gaps = [(p["gap_mm"], tuple(p["at_mm"]), p["length_mm"]) for p in seen["places"]]
    groups: list[tuple[dict, list[str]]] = []  # What counts, and beside which parts.
    for name in place["parts"][1:]:
        target = place.get("targets", {}).get(name, check)
        same = next((names for known, names in groups if known == target), None)
        if same is None:
            groups.append((target, [name]))
        else:
            same.append(name)
    if len(groups) == 1:
        beside = [{0}] * len(gaps)
    else:
        beside = lies_beside(parts, place, gaps, [names for _, names in groups])
    for number, (target, names) in enumerate(groups):
        own = [g if b == {number} else (None, *g[1:]) for g, b in zip(gaps, beside, strict=True)]
        if all(g[0] is None for g in own):
            continue
        about = {} if len(groups) == 1 else {"parts": [place["parts"][0], *names]}
        if "words" in target:
            about["reason"] = f"What counts here is {target['words']}"
        for way, name in ((-1, "gap_smallest"), (1, "gap_largest")):
            worst = line[name] if len(groups) == 1 else worst_of(own, gaps, line[name], way)
            for one in too_far(own, worst, way, target, line["spacing_mm"]):
                others = next_to(one.pop("run", ()), beside, number)
                words = [about["reason"]] if "reason" in about else []
                for other in sorted({groups[n][0]["gap_mm"] for n in others} - {target["gap_mm"]}):
                    words.append(
                        f"The width changes here: {target['gap_mm']:g} mm count on this stretch "
                        f"and {other:g} mm on the next"
                    )
                found.append(about | one | ({"reason": ". ".join(words)} if words else {}))
    unclear = []
    for (gap, at, length), numbers in zip(gaps, beside, strict=True):
        able = [groups[n][0] for n in numbers]
        if len(able) > 1 and not all(abs(gap - t["gap_mm"]) <= t["tolerance_mm"] for t in able):
            unclear.append((at, length))
    for way, name in ((-1, "gap_smallest"), (1, "gap_largest")):
        # The kernel also looked between the places. Between two groups one of them has to fit.
        if len(groups) == 1 or line[name] is None:
            continue
        value, at = line[name]["value"], line[name]["at_mm"]
        if any(g[0] is not None and way * (value - g[0]) <= SAME_GAP for g in gaps):
            continue  # That is a measured place, which was judged above.
        near = sorted(range(len(gaps)), key=lambda i: math.dist(gaps[i][1], at))[:2]
        able = [groups[n][0] for n in set().union(*(beside[i] for i in near))]
        if len(able) > 1 and not any(
            way * (value - t["gap_mm"]) <= t["tolerance_mm"] for t in able
        ):
            unclear.append((at, line["spacing_mm"]))
    if unclear:
        reason = (
            f"Along {sum(u[1] for u in unclear):.0f} mm it is not clear which part lies beside "
        )
        reason += "the edge, and so which width counts"
        found.append({"status": "not_checked", "reason": reason, "at_mm": unclear[0][0]})
    for fault in line["faults"]:
        if why := NOT_MEASURED.get(fault["kind"]):
            reason = f"At {fault['count']} of {line['points']} places {why}"
            found.append({"status": "not_checked", "reason": reason, "at_mm": fault["at_mm"]})
    return found + left_open(seen)


SAME_GAP = 1e-6  # mm. The same line meets the same wall.


def lies_beside(parts: Parts, place: dict, gaps: list, groups: list[list[str]]) -> list[set[int]]:
    """For each place on the edge, which of these groups of parts can be the one beside it.

    The edge is measured again with each group alone. Where that gives the same gap, the wall
    belongs to it. Where none does, or where it could not be measured, every group stays possible.
    """
    found: list[set[int]] = [set() for _ in gaps]
    for number, names in enumerate(groups):
        alone = seam_line(
            parts,
            place
            | {"name": f"{place['name']}|{'|'.join(names)}", "parts": [place["parts"][0], *names]},
        )
        again = alone.get("places", [])
        fits = [tuple(p["at_mm"]) for p in again] == [g[1] for g in gaps]
        for i, (gap, *_) in enumerate(gaps):
            if gap is None:
                continue
            other = again[i]["gap_mm"] if fits else gap
            if other is not None and abs(other - gap) <= SAME_GAP:
                found[i].add(number)
    whole = set(range(len(groups)))
    return [b or (whole if g[0] is not None else b) for b, g in zip(found, gaps, strict=True)]


def next_to(run, beside: list[set[int]], number: int) -> set[int]:
    """The other groups that lie at an end of this run of places. Unread places are passed over."""
    found: set[int] = set()
    for start, way in ((run[0], -1), (run[-1], 1)) if run else ():
        for step in range(1, len(beside)):
            if there := beside[(start + way * step) % len(beside)]:
                found |= there - {number}
                break
    return found


def worst_of(own: list[tuple], gaps: list[tuple], searched: dict | None, way: int) -> dict:
    """The worst gap of some places of an edge. `searched` is that of the whole edge, for which
    the kernel also looked between the places. It counts for them if both places beside it do."""
    value, at, _ = max((g for g in own if g[0] is not None), key=lambda g: way * g[0])
    if searched is not None and way * (searched["value"] - value) > 0:
        near = sorted(range(len(gaps)), key=lambda i: math.dist(gaps[i][1], searched["at_mm"]))[:2]
        if all(own[i][0] is not None for i in near):
            return searched
    return {"value": value, "at_mm": at}


def too_far(gaps: list[tuple], worst: dict | None, way: int, target: dict, spacing: float):
    """The worst gap to one side, or each stretch on which it is too narrow (-1) or wide (1)."""
    if worst is None:
        return []
    limit = target["gap_mm"] + way * target["tolerance_mm"]
    common = {"unit": "mm", "limit": limit, "worse": "higher" if way > 0 else "lower"}
    common["spacing_mm"] = spacing
    if way * (worst["value"] - limit) <= 0:
        return [common | worst | {"status": "met"}]
    wrong = stretches([g[0] is not None and way * (g[0] - limit) > 0 for g in gaps])
    faults = [stretch(gaps, run, way) | {"run": run} for run in wrong]
    # The worst place was also searched between the measured ones. It belongs to its stretch.
    near = sorted(range(len(gaps)), key=lambda i: math.dist(gaps[i][1], worst["at_mm"]))[:2]
    own = next((n for i in near for n, run in enumerate(wrong) if i in run), None)
    if own is None:
        faults.append(worst | {"middle_mm": worst["at_mm"], "length_mm": spacing})
    else:
        faults[own] |= worst
    faults.sort(key=lambda f: -way * f["value"])
    return [common | f | {"status": "not_met"} for f in faults]


@_of_places
def flush_seam(parts: Parts, check: dict, place: dict) -> list[dict]:
    """Height and slope of the skin across the gap, against this part's skin carried on to there."""
    seen = seam_line(parts, place)
    if "reason" in seen:
        return [{"status": "not_checked", "reason": seen["reason"]}]
    line, places, found = seen["line"], seen["places"], []
    # The highest and the lowest place were also searched between the measured ones.
    ends = [line[name] for name in ("flush_lowest", "flush_highest") if line[name]]
    if missing := [p for p in places if None in (p["flush_mm"], p["slope_degrees"])]:
        length, at = sum(p["length_mm"] for p in missing), tuple(missing[0]["at_mm"])
        reason = f"Height and slope of both skins are not known along {length:.0f} mm of the edge"
        found.append({"status": "not_checked", "reason": reason, "at_mm": at})
    for name, limit, unit, words, between in (
        ("flush_mm", check["step_mm"], "mm", ("lies lower", "stands higher"), ends),
        ("slope_degrees", check["slope_degrees"], "degrees", ("falls off", "rises"), []),
    ):
        known = [(p[name], tuple(p["at_mm"]), p["length_mm"]) for p in places]
        worst = [(b["value"], tuple(b["at_mm"]), 0.0) for b in between]
        worst += [k for k in known if k[0] is not None]
        if not worst:
            continue
        common = {"unit": unit, "limit": limit, "spacing_mm": line["spacing_mm"]}
        value, at, _ = max(worst, key=lambda k: abs(k[0]))
        if abs(value) <= limit:
            found.append(common | {"status": "met", "value": abs(value), "at_mm": at})
            continue
        faults = []
        for way in (-1, 1):  # Higher and lower are two faults, also where they lie side by side.
            runs = stretches([k[0] is not None and way * k[0] > limit for k in known])
            own = [stretch(known, run, way) for run in runs]
            for top, spot, _ in (w for w in worst[: len(between)] if way * w[0] > limit):
                near = min(range(len(known)), key=lambda i: math.dist(known[i][1], spot))
                same = next((n for n, run in enumerate(runs) if near in run), None)
                if same is None:
                    length = line["spacing_mm"]
                    own.append(
                        {"value": top, "at_mm": spot, "middle_mm": spot, "length_mm": length}
                    )
                elif way * top > way * own[same]["value"]:
                    own[same] |= {"value": top, "at_mm": spot}
            reason = f"The skin beside this part {words[way > 0]}"
            faults += [common | f | {"value": abs(f["value"]), "reason": reason} for f in own]
        faults.sort(key=lambda f: -f["value"])
        found += [f | {"status": "not_met"} for f in faults]
    return found + left_open(seen)


OVER = 1.0  # mm over the skin, where a line into a seam starts.
LOOK_MM = 50.0  # So deep one looks into a seam, or three times the limit.
FACES, FLAT = 0.7, 0.9  # Surfaces that face the one who looks in: within 45 and 25 degrees.


@_of_places
def seam_depth(parts: Parts, check: dict, place: dict) -> list[dict]:
    """How deep the first surface lies below the skin, seen straight into the gap."""
    seen = seam_line(parts, place)
    if "reason" in seen:
        return [{"status": "not_checked", "reason": seen["reason"]}]
    limit, own, found = check["clear_mm"], place["parts"][0], []
    counts = [n for n, role in parts.roles.items() if role not in check["may_fill"]]
    for name in sorted(n for n in counts if n in parts.wrong and n not in place["parts"]):
        reason = f"It could lie behind this seam. {parts.wrong[name]}"
        found.append({"status": "not_checked", "parts": [own, name], "reason": reason})
    behind = [n for n in counts if n in parts.shapes]
    depths, hidden, blind = [], [], []
    for one in seen["places"]:
        at, length = tuple(one["at_mm"]), one["length_mm"]
        if None in (one.get("middle_mm"), one.get("up"), one.get("out"), one["gap_mm"]):
            blind.append((at, length))
            depths.append((None, at, length, None))
            continue
        depth, name, leans = _into(parts, behind, one, place["depth_mm"], max(LOOK_MM, 3 * limit))
        if leans and depth < limit:
            hidden.append((depth, at, length))
            depth = None
        depths.append((depth, at, length, name))
    if blind:
        reason = f"Along {sum(b[1] for b in blind):.0f} mm there is no gap to look into, or it "
        reason += "could not be measured"
        found.append({"status": "not_checked", "reason": reason, "at_mm": blind[0][0]})
    if hidden:
        depth, at, _ = min(hidden)
        reason = f"Along {sum(h[2] for h in hidden):.0f} mm a wall of the gap leans across it, "
        reason += f"{depth:.1f} mm deep here, so what lies behind could not be seen"
        found.append({"status": "not_checked", "reason": reason, "at_mm": at})
    common = {"unit": "mm", "limit": limit, "worse": "lower"}
    common["spacing_mm"] = seen["line"]["spacing_mm"]
    runs = stretches([d[0] is not None and d[0] < limit for d in depths])
    for run in runs:
        name = min((depths[i] for i in run), key=lambda d: d[0])[3]
        reason = f"{name} lies too close behind the skin in this seam"
        more = {"status": "not_met", "parts": list(dict.fromkeys((own, name))), "reason": reason}
        found.append(common | more | stretch([d[:3] for d in depths], run, -1))
    known = [d for d in depths if d[0] is not None]
    if known and not runs:
        depth, at, _, name = min(known, key=lambda d: d[0])
        if math.isinf(depth):
            reason = f"Nothing lies within {max(LOOK_MM, 3 * limit):g} mm behind the skin"
            found.append({"status": "met", "reason": reason, "spacing_mm": common["spacing_mm"]})
        else:
            reason = f"The first surface is one of {name}"
            found.append(common | {"status": "met", "value": depth, "at_mm": at, "reason": reason})
    return found + left_open(seen)


def _into(parts: Parts, behind: list[str], one: dict, below: float, reach: float):
    """Depth below the skin of the first surface in the gap, its part, and whether it is a wall
    that leans across the gap instead of something that lies behind it."""
    down = [-u for u in one["up"]]
    start = [m - (below + OVER) * d for m, d in zip(one["middle_mm"], down, strict=True)]

    def first_of(aside: float):
        at = [s + aside * o for s, o in zip(start, one["out"], strict=True)]
        met = [(parts.struck(n, at, down, reach + OVER), n) for n in behind]
        return min(((h[0] - OVER, h[1], n) for h, n in met if h), default=(math.inf, 1.0, None))

    depth, faces, name = first_of(0)
    if faces < 0:  # Something fills the gap from above the skin on.
        return 0.0, name, False
    for aside in (-0.25, 0.25):  # A flange can cover half of the gap. Its walls do not count here.
        other = first_of(aside * one["gap_mm"])
        if other[1] >= FLAT and other[0] < depth:
            depth, faces, name = other
    return depth, name, faces < FACES


def stretches(wrong: list[bool]) -> list[list[int]]:
    """Runs of neighbours on a closed line, so the last place lies beside the first."""
    if all(wrong):
        return [list(range(len(wrong)))] if wrong else []
    first = wrong.index(False)
    order = [(first + i) % len(wrong) for i in range(len(wrong))]
    return [list(g) for bad, g in itertools.groupby(order, key=lambda i: wrong[i]) if bad]


def stretch(gaps: list[tuple], run: list[int], way: int) -> dict:
    """The worst gap of a run of pieces, its middle and its length."""
    value, at, _ = max((gaps[i] for i in run), key=lambda g: way * g[0])
    length, before = sum(gaps[i][2] for i in run), 0.0
    for i in run:
        before += gaps[i][2]
        if before >= length / 2:
            break
    return {"value": value, "at_mm": at, "middle_mm": gaps[i][1], "length_mm": length}


JOINT_STEP, JOINT_REACH = 10.0, 10.0  # Between two places on a joint, and how far a part may lie.


def nearest(shape, point) -> tuple[float, tuple[float, float, float]] | None:
    """How far a part is from a point, and its nearest place. 0 if the point lies in the metal."""
    from build123d import Vertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    asked = BRepExtrema_DistShapeShape(Vertex(*point).wrapped, shape.wrapped)
    if not asked.IsDone() or not asked.NbSolution():
        return None
    at = asked.PointOnShape2(1)
    return asked.Value(), (at.X(), at.Y(), at.Z())


@_of_places
def joint_width(parts: Parts, check: dict, place: dict) -> list[dict]:
    """The gap between two parts along a stated line. Parts that touch have none."""
    one, other = (parts.shapes[name] for name in place["parts"])
    points = place["points"]
    ends = [0.0, *itertools.accumulate(math.dist(a, b) for a, b in itertools.pairwise(points))]
    count = max(1, math.ceil(ends[-1] / JOINT_STEP))
    step, gaps, i = ends[-1] / count, [], 0
    for k in range(count + 1):
        way = min(k * step, ends[-1])
        while i < len(points) - 2 and ends[i + 1] < way:
            i += 1
        share = (way - ends[i]) / (ends[i + 1] - ends[i])
        at = tuple(a + share * (b - a) for a, b in zip(points[i], points[i + 1], strict=True))
        # The line need not lie on the parts, so the gap is taken between the parts themselves.
        beside = [nearest(shape, at) for shape in (one, other)]
        gap = None
        if None not in beside and max(far for far, _ in beside) <= JOINT_REACH:
            across = nearest(other, beside[0][1]), nearest(one, beside[1][1])
            gap = min((far for far, _ in filter(None, across)), default=None)
        gaps.append((gap, at, step if 0 < k < count else step / 2))
    found, known = [], [g for g in gaps if g[0] is not None]
    if missing := len(gaps) - len(known):
        at = next(g[1] for g in gaps if g[0] is None)
        reason = f"At {missing} of {len(gaps)} places the two parts do not lie beside the line"
        found.append({"status": "not_checked", "reason": reason, "at_mm": at})
    if check["may_touch"] and known:
        apart = [g for g in known if g[0] > TOUCH_MM]
        if len(apart) < len(known):
            reason = f"The parts touch at {len(known) - len(apart)} of {len(gaps)} places"
            found.append({"status": "met", "reason": reason})
        known = apart
    for way in (-1, 1) if known else ():
        limit = check["gap_mm"] + way * check["tolerance_mm"]
        common = {"unit": "mm", "limit": limit, "worse": "higher" if way > 0 else "lower"}
        common["spacing_mm"] = step

        def wrong(gap, way=way, limit=limit) -> bool:
            touching = check["may_touch"] and gap is not None and gap <= TOUCH_MM
            return gap is not None and not touching and way * (gap - limit) > 0

        # The last entry keeps the two ends of the line apart.
        runs = stretches([*(wrong(g[0]) for g in gaps), False])
        faults = [common | stretch(gaps, run, way) | {"status": "not_met"} for run in runs]
        worst = max(known, key=lambda g: way * g[0])
        met = common | {"status": "met", "value": worst[0], "at_mm": worst[1]}
        found += sorted(faults, key=lambda f: -way * f["value"]) or [met]
    return found


def worst_by_place(faults: list) -> list:
    """The worst of each place. Those within 50 mm of a worse one belong to it."""
    left, worst = sorted(faults, key=first, reverse=True), []
    while left:
        worst.append(left[0])
        left = [f for f in left if math.dist(f[1], left[0][1]) > NEAR_MM]
    return worst


def _smooth(dents: list, kinks: list, check: dict, spacing: float) -> list[dict]:
    """Of each kind every place over the limit, or the largest value if there is none."""
    found = []
    for faults, limit, unit in (
        (dents, check["dent_mm"], "mm"),
        (kinks, check["kink_degrees"], "degrees"),
    ):
        wrong = worst_by_place([f for f in faults if f[0] > limit])
        for value, at in wrong or [max(faults, key=first, default=(0.0, None))]:
            found.append(
                {
                    "status": "not_met" if value > limit else "met",
                    "value": value,
                    "unit": unit,
                    "limit": limit,
                    "at_mm": at,
                    "spacing_mm": spacing,
                }  # fmt: skip
            )
    return found


@_of_places
def smooth_edge(parts: Parts, check: dict, place: dict) -> list[dict]:
    seen = seam_line(parts, place)
    if "reason" in seen:
        return [{"status": "not_checked", "reason": seen["reason"]}]
    kinks = [(k["value"], tuple(k["at_mm"])) for k in seen["kinks"] if k["kind"] == "kink"]
    limit, dents, unclear = check["dent_mm"], [], []
    for dent in (d for d in seen["dents"] if d["kind"] == "dent"):
        # Without a wall the bend is seen from above the skin, where a straight cut can look bent.
        own = unclear if dent["no_wall"] and dent["value"] > limit else dents
        own.append((dent["value"], tuple(dent["at_mm"])))
    found = _smooth(dents, kinks, check, _seam_kernel().SMOOTH_STEP_MM)
    for value, at in worst_by_place(unclear):
        reason = "The edge bends here, but it has no wall that shows how it was cut"
        common = {"value": value, "unit": "mm", "limit": limit, "at_mm": at}
        found.append(common | {"status": "not_checked", "reason": reason})
    for fault in seen["line"]["faults"]:
        if fault["kind"] == "corners":
            reason = f"The edge has {fault['value']:g} sharp corners; the design has "
            reason += f"{fault['limit']:g}"
            found.append({"status": "not_met", "reason": reason, "at_mm": fault["at_mm"]})
        elif fault["kind"] == "uneven_round":
            uneven = [f for f in seen.get("rounds", ()) if f["kind"] == "uneven_round"] or [fault]
            for value, at in worst_by_place([(f["value"], tuple(f["at_mm"])) for f in uneven]):
                reason = "The round of the edge is uneven here"
                common = {"unit": "mm", "value": value, "limit": fault["limit"], "at_mm": at}
                found.append(common | {"status": "not_met", "reason": reason})
    found += inward_bends(seen, place.get("inward_bends", 0))
    return found + unread_rounds(seen) + left_open(seen)


NEAR_BORDER = 0.5  # Degrees. The plan and the finished edge can lie on two sides of a border.


def inward_bends(seen: dict, drawn: int) -> list[dict]:
    """The bends to the inside against those of the design.

    One turns by 10 degrees or more within 300 mm. The plan of the build counts in the same way. If
    the turn lies right at that border, it is open what it is. If the design has a bend for it, it
    is taken for that one.
    """
    border, sure, unclear = _seam_kernel().CORNER_DEGREES, [], []
    for bend in (d for d in seen["dents"] if d["kind"] == "inward_bend"):
        turn = bend["turn_within_300_degrees"]
        if abs(turn - border) <= NEAR_BORDER:
            unclear.append(bend)
        elif turn > border:
            sure.append(bend)
    if len(sure) + len(unclear) == drawn:
        return []
    if len(sure) <= drawn < len(sure) + len(unclear):
        gentle = max(unclear, key=lambda d: d["turn_within_300_degrees"])
        reason = f"The edge turns inward by {gentle['turn_within_300_degrees']:.1f} degrees within "
        reason += f"300 mm here. From {border:g} degrees on it is a bend, so it cannot be told "
        reason += "whether this is a gentle curve or a bend. Compare it with the drawing"
        return [{"status": "not_checked", "reason": reason, "at_mm": tuple(gentle["at_mm"])}]
    reason = f"The edge has {len(sure)} bends to the inside; the design has {drawn}"
    at = [f["at_mm"] for f in seen["line"]["faults"] if f["kind"] == "inward_bends"]
    at += [d["at_mm"] for d in sure]
    return [{"status": "not_met", "reason": reason, "at_mm": tuple(at[0]) if at else None}]


def unread_rounds(seen: dict) -> list[dict]:
    """Where the round of an edge could not be read, nothing is known about it.

    Such a place is a doubt, however short, also the few millimetres beside a crease. Only an edge
    that is sharp all along has no round, and right at a sharp corner, where the wall of the other
    side begins, one single place is just a note.
    """
    why = {
        "no_wall": "the edge has no wall there",
        "unclear": "its shape is not clear",
        "sharp": "the edge is sharp there, and round elsewhere",
        "crease": "a crease crosses the edge there. The studio cannot read a round beside a crease "
        "yet, and no change to the design cures that",
    }
    corners = [k["at_mm"] for k in seen["kinks"] if k["kind"] == "corner"]

    def at_corner(one: dict) -> bool:
        near = min((math.dist(one["at_mm"], at) for at in corners), default=math.inf)
        single = one["points"] == 1 and one["reason"] in ("no_wall", "unclear")
        return single and near <= 1.01 * one["length_mm"]

    by_reason: dict = {}
    for one in seen.get("unread_rounds", ()):
        if one["reason"] != "sharp" or seen["line"].get("round_mm") != 0:
            by_reason.setdefault((one["reason"], at_corner(one)), []).append(one)
    found = []
    for (name, corner), group in by_reason.items():
        length = sum(one["length_mm"] for one in group)
        longest = max(group, key=lambda one: one["length_mm"])
        reason = f"The round of the edge could not be read along {length:.0f} mm: "
        reason += why.get(name, name)
        if corner:
            reason += f", right at a sharp corner ({len(group)} places)"
        status = "met" if corner else "not_checked"
        found.append({"status": status, "reason": reason, "at_mm": tuple(longest["at_mm"])})
    return found


STEP = 2.0  # Between two places along an edge.
FINER = 4  # Places in each step where kinks are measured, so that short facets show too.
AROUND = 10  # Places to each side that show how much the edge turns without a kink.


def along(points: list, step: float) -> list[tuple[float, float]]:
    """Places at equal distances on a line of points, both ends included."""
    lengths = [math.dist(a, b) for a, b in itertools.pairwise(points)]
    count = max(1, math.ceil(sum(lengths) / step))
    places, piece, before = [], 0, 0.0
    for i in range(count + 1):
        at = sum(lengths) * i / count
        while piece < len(lengths) - 1 and at > before + lengths[piece]:
            before += lengths[piece]
            piece += 1
        share = min(1.0, (at - before) / lengths[piece]) if lengths[piece] else 0.0
        a, b = points[piece], points[piece + 1]
        places.append((a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1])))
    return places


def bends(points: list) -> tuple[list, list]:
    """Stretches that bend against the rest, and kinks: how much, and where.

    The points stand STEP / FINER apart.
    """
    import numpy

    fine = numpy.array(points)

    def turns(p, span: int):
        """How far the line turns at each place, in radians, over chords of this many steps."""
        before, after = p[span:-span] - p[: -2 * span], p[2 * span :] - p[span:-span]
        cross = before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0]
        return numpy.arctan2(cross, (before * after).sum(1))

    p = fine[::FINER]
    slow, dents = turns(p, 2), []
    main = 1 if slow.sum() >= 0 else -1
    for wrong, group in itertools.groupby(range(len(slow)), key=lambda i: slow[i] * main < 0):
        group = list(group)
        if not wrong:
            continue
        run = p[group[0] : group[-1] + 5]  # From chord to chord.
        chord = run[-1] - run[0]
        length = math.hypot(*chord)
        if length < 1e-9:
            continue
        off = numpy.abs((run - run[0]) @ numpy.array([-chord[1], chord[0]]) / length)
        dents.append((float(off.max()), tuple(run[int(off.argmax())].tolist())))
    quick = numpy.degrees(turns(fine, 1))
    both = quick[:-1] + quick[1:]  # A kink between two places is shared by both.
    kinks = []
    for i in range(len(both)):
        # The middle value of those around it is what the edge turns there anyway.
        own = both[i] - numpy.median(both[max(0, i - AROUND) : i + AROUND + 1])
        kinks.append((float(abs(own)), tuple(fine[i + 1].tolist())))
    return dents, kinks


@_of_places
def bends_one_way(parts: Parts, check: dict, place: dict) -> list[dict]:
    size = math.hypot(*place["toward"])
    way, reach = [v / size for v in place["toward"]], place["reach_mm"]
    top = above(parts, place["parts"])

    def height(at, far: float) -> float | None:
        start = at[0] + far * way[0], at[1] + far * way[1], top
        hits = [h for n in place["parts"] for h in parts.hits(n, start, (0, 0, -1))[:1]]
        return top - min(hits) if hits else None

    points, heights, wrong, last = [], [], [], None
    steps = [-reach + i * reach / math.ceil(reach) for i in range(2 * math.ceil(reach) + 1)]
    for number, at in enumerate(along(place["guide"], STEP / FINER)):
        low, high = (last - 0.5, last + 0.5) if last is not None and number % FINER else (0, 0)
        # Between the steps the edge lies near the place before. If not, or at a step, look anew.
        if low == high or height(at, low) is not None or height(at, high) is None:
            start = next((i for i, far in enumerate(steps) if height(at, far) is not None), None)
            if not start:  # Nothing there, or no free side.
                wrong.append(at)
                last = None
                continue
            low, high = steps[start - 1], steps[start]
        while high - low > 1e-5:
            middle = (low + high) / 2
            low, high = (low, middle) if height(at, middle) is not None else (middle, high)
        last = high
        points.append((at[0] + high * way[0], at[1] + high * way[1]))
        heights.append(height(at, high))
    if wrong:
        reason = f"No edge within {reach:g} mm of the line at {len(wrong)} places"
        at = (*wrong[0], top - 1)
        return [{"status": "not_checked", "reason": reason, "at_mm": at}]
    if len(points) < 12 * FINER:
        return [{"status": "not_checked", "reason": "The line is too short"}]
    level = dict(zip(points, heights, strict=True))
    dents, kinks = ([(v, (*at, level[at])) for v, at in found] for found in bends(points))
    return _smooth(dents, kinks, check, STEP / FINER)


def _no_limit(value: float, unit: str, what: str, **more) -> dict:
    reason = f"{what}. No limit is decided"
    return {"status": "not_checked", "value": value, "unit": unit, "reason": reason, **more}


RISE = 0.05  # Less than this is not a rise.
ANGLE_OVER = 10  # Steps of STEP over which the flattest stretch is measured.


@_of_places
def falls_between(parts: Parts, check: dict, place: dict) -> list[dict]:
    top = above(parts, place["parts"])
    rises, longest, flattest = [], (0.0, None), (math.inf, None)
    for line in place["lines"]:
        profile = []
        for x, y in along(line, STEP):
            hits = [h for n in place["parts"] for h in parts.hits(n, (x, y, top), (0, 0, -1))[:1]]
            if not hits:
                reason = "The panel does not reach all the way below a line"
                return [{"status": "not_checked", "reason": reason, "at_mm": (x, y, top - 1)}]
            profile.append((x, y, top - min(hits)))
        lowest, rise = profile[0][2], (0.0, profile[0])
        for p in profile:
            lowest = min(lowest, p[2])
            if p[2] - lowest > rise[0]:
                rise = p[2] - lowest, p
        rises.append(rise)
        middle = profile[len(profile) // 2]
        length = sum(math.dist(a, b) for a, b in itertools.pairwise(profile))
        if length > longest[0]:
            longest = length, middle
        over = min(ANGLE_OVER, len(profile) - 1)
        for a, b in zip(profile, profile[over:], strict=False):
            angle = math.degrees(math.atan2(a[2] - b[2], math.dist(a[:2], b[:2])))
            if angle < flattest[0]:
                flattest = angle, a
    common = {"spacing_mm": STEP}
    found = [
        {
            "status": "not_met" if value > RISE else "met",
            "value": value,
            "unit": "mm",
            "limit": RISE,
            "at_mm": at,
            "reason": "The panel rises toward the firewall" if value > RISE else None,
        }  # fmt: skip
        for value, at in worst_by_place([r for r in rises if r[0] > RISE])
        or [max(rises, key=first)]
    ]
    for (value, at), limit, unit, worse, what in (
        (longest, check["longest_mm"], "mm", "higher", "Length from the glass to the firewall"),
        (flattest, check["flattest_degrees"], "degrees", "lower", "Slope where it is flattest"),
    ):
        if limit is None:
            found.append(_no_limit(value, unit, what, at_mm=at, worse=worse))
            continue
        bad = value > limit if worse == "higher" else value < limit
        found.append(
            {
                "status": "not_met" if bad else "met",
                "value": value,
                "unit": unit,
                "limit": limit,
                "worse": worse,
                "at_mm": at,
                "reason": what,
            }  # fmt: skip
        )
    return [common | f for f in found]


LEDGE_STEP, LEDGE_REACH = 0.5, 200.0  # Along a cut; the edge has to come before the reach.
LEDGE_TURN = 1.0  # The ledge ends where the metal lies this far off its line.


@_of_places
def ledge_width(parts: Parts, check: dict, place: dict) -> list[dict]:
    size = math.hypot(*place["down"])
    down = [v / size for v in place["down"]]
    widest, missing = (0.0, None), 0
    deepest = LEDGE_REACH + place["within_mm"]
    for start, way in place["cuts"]:
        size = math.hypot(*way)
        way = [v / size for v in way]
        profile = []  # How far out, and how deep below the cut.
        for i in range(int(LEDGE_REACH / LEDGE_STEP)):
            far = i * LEDGE_STEP
            # From above the cut, so that skin that stands higher is met too.
            at = [s + far * w - LEDGE_REACH * d for s, w, d in zip(start, way, down, strict=True)]
            hits = [h for n in place["parts"] for h in parts.hits(n, at, down)[:1]]
            if not hits or min(hits) > deepest:
                if profile:
                    break
                continue
            depth = min(hits)
            if len(profile) >= 4:
                # The line of the ledge, from its own first places.
                (a, da), (b, db) = profile[0], profile[min(len(profile) - 1, 8)]
                if abs(da + (db - da) * (far - a) / (b - a) - depth) > LEDGE_TURN:
                    break
            profile.append((far, depth))
        if len(profile) < 2 or profile[0][0] == 0:
            missing += 1
            continue
        width = profile[-1][0] - profile[0][0]
        if width > widest[0]:
            far, depth = profile[0]
            widest = (
                width,
                tuple(
                    s + far * w + (depth - LEDGE_REACH) * d
                    for s, w, d in zip(start, way, down, strict=True)
                ),
            )
    found = []
    if missing:
        reason = f"{missing} of {len(place['cuts'])} cuts do not run from free space onto a ledge"
        found.append({"status": "not_checked", "reason": reason})
    if widest[1] is None:
        return found
    more = {"at_mm": widest[1], "spacing_mm": LEDGE_STEP}
    limit = check["widest_mm"]
    if limit is None:
        return [*found, _no_limit(widest[0], "mm", "Widest place of the ledge", **more)]
    status = "not_met" if widest[0] > limit else "met"
    return [*found, {"status": status, "value": widest[0], "unit": "mm", "limit": limit} | more]


READ = 0.98  # Share of the surface that the triangles must have, or it says how much is missing.


def sheet_thickness(parts: Parts, names: list[str], check: dict, places) -> list[dict]:
    known = {*check["sheets"], *check["thicker"], *check["no_metal"]}
    names = [n for n in names if parts.roles[n] not in check["no_metal"]]
    found = unread(parts, names)
    for name in (n for n in names if n in parts.shapes):
        if parts.roles[name] not in known:
            reason = f"The rule does not say whether a part of the kind {parts.roles[name]} is a"
            found.append({"status": "not_checked", "parts": [name], "reason": f"{reason} sheet"})
            continue
        tris = parts.mesh(name) and parts.mesh(name)[1][0]  # What lines through the part can see.
        if tris is None or not len(tris := tris[(tris.max(1) > tris.min(1)).any(1)]):
            reason = "Its surface could not be read"
            found.append({"status": "not_checked", "parts": [name], "reason": reason})
            continue
        # A face without triangles has only balls that hold it. Nobody would look there.
        share = area(tris) / parts.shapes[name].area
        if share < READ:
            reason = f"{100 - 100 * share:.0f} percent of its surface could not be read"
            found.append({"status": "not_checked", "parts": [name], "reason": reason})
        seen = thicknesses(
            lambda start, way, name=name: parts.hits(name, start, way),
            tris,
            check["thick_mm"],
            check["tolerance_mm"],
            parts.roles[name] in check["thicker"],
            lambda start, way, name=name: parts.normals(name, start, way),
        )
        found += [
            {"parts": [name], **f, "reason": _in_words(name, parts.roles[name], f)} for f in seen
        ]
    return found


# Kinds of part that the vehicle generator cannot make as thin sheet yet. The page of the rules says
# the same, and a test keeps both together.
NOT_THIN_YET = {"body"}


def _in_words(name: str, role: str, finding: dict) -> str:
    """A list of reasons has neither the part nor the value, so a reason of S4 names them itself."""
    if finding["status"] != "not_met":
        return finding["reason"]
    value, (x, y, z) = finding["value"], finding["at_mm"]
    text = f"{name}: {finding['reason']}. The worst has {beyond(value, finding['limit'])} mm, at "
    text += f"X {x:.0f}, Y {y:.0f}, Z {z:.0f}"
    if finding["worse"] == "higher" and role in NOT_THIN_YET:
        text += (
            ". The vehicle generator of the studio cannot make this kind of part as thin sheet "
            "yet. If it made this one, that is a limit of the program and no fault of the design"
        )
    return text


def beyond(value: float, limit: float) -> str:
    """The value with two digits, or as many as it takes to see that it is not at the limit."""
    for digits in range(2, 7):
        text = f"{value:.{digits}f}"
        if abs(float(text) - limit) > 1e-9:
            break
    return text


HOLLOW = {
    "skin": ("not_met", "The skin has a hollow here"),
    "outline": (
        "not_checked",
        "The outline of the whole vehicle bends inward here. Compare it with the drawing",
    ),
    "steps": (
        "not_checked",
        "The skin sinks here between steps or steep sides. It can be a groove, a pressed shape or "
        "an unwanted fold. Look at it",
    ),
}


def no_hollow(parts: Parts, names: list[str], check: dict, stated: dict) -> list[dict]:
    from .hollows import ROUND, STEP, hollows, wall_round

    named = [n for n in names if parts.roles[n] in check["skin"]]
    found, skins, others = unread(parts, named), {}, []
    for name in names:
        if parts.roles[name] not in {*check["skin"], *check["inside"]}:
            reason = f"The rule does not say whether a part of the kind {parts.roles[name]} is "
            found.append({"status": "not_checked", "parts": [name], "reason": f"{reason}skin"})
    partly = set()
    for name, shape in parts.shapes.items():
        tris = parts.mesh(name) and parts.mesh(name)[1][0]
        if tris is not None:
            tris = tris[(tris.max(1) > tris.min(1)).any(1)]
        whole = tris is not None and len(tris) and area(tris) >= READ * shape.area
        if not whole:
            reason = "Not all of its surface could be read"
            if name not in named:  # What lies behind it may look like outer skin.
                reason += ", so what it hides may be reported"
            found.append({"status": "not_checked", "parts": [name], "reason": reason})
            partly.add(name)
        if tris is None or not len(tris):
            continue
        if name in named:
            skins[name] = tris
        else:
            others.append(tris)
    if not skins:
        return found
    limit, reach = check["deepest_mm"], check["over_mm"]
    hollow, left, arches = set(), {}, []
    for arch in stated.get("arches", ()):
        there = {name: wall_round(skins[name], arch) for name in arch["parts"] if name in skins}
        if len(set().union(*there.values())) >= ROUND:
            arches.append(arch)
            there = {name: steps for name, steps in there.items() if not steps}
        for name in there:
            reason = (
                f"The wheel arch {arch['name']} is stated, but this part has no such wall there"
            )
            found.append({"status": "not_checked", "parts": [name], "reason": reason})
    stated = stated | {"arches": arches, "left": left}
    deep, visible = hollows(skins, others, limit, reach, **stated)
    for (name, arch), count in left.items():
        if count:
            reason = f"Left out as the inner wall of the wheel arch {arch}: {count} places "
            reason += f"{STEP:g} mm apart"
            found.append({"status": "met", "parts": [name], "reason": reason})
    inside = {}
    for one in deep:
        if one.way == "inside":
            inside.setdefault(one.part, []).append(one)
            continue
        (status, reason), (long, high) = HOLLOW[one.way], one.size
        reason += f": {one.depth:.1f} mm deep, about {long:.0f} x {high:.0f} mm, seen from "
        reason += {"top": "above", "front": "the front", "rear": "the rear"}.get(
            one.view, f"the {one.view}"
        )
        more = {"value": one.depth, "unit": "mm", "limit": limit} if status == "not_met" else {}
        found.append(
            {"status": status, "parts": [one.part], "at_mm": one.at, "reason": reason} | more
        )
        hollow.add(one.part)
    for name, there in inside.items():
        reason = f"Places that lie very deep, or where most ways out are blocked: {len(there)}, "
        reason += "the deepest one here. It can be an opening through which the inside shows, or a "
        reason += "deep fold. Look at it"
        common = {"status": "not_checked", "parts": [name], "reason": reason}
        found.append(common | {"at_mm": there[0].at})
        hollow.add(name)
    reason = f"No hollow deeper than {limit:g} mm under lines of {reach:g} mm, seen from five "
    reason += f"sides at places {STEP:g} mm apart. A narrower one can be missed"
    found += [
        {"status": "met", "parts": [n], "reason": reason, "spacing_mm": STEP}
        for n in skins
        if n in visible - hollow - partly
    ]
    reason = "Its skin was not looked at: other parts hide most of it from each side, or it is "
    reason += f"too small for a line across three places {STEP:g} mm apart"
    found += [
        {"status": "not_checked", "parts": [n], "reason": reason}
        for n in skins
        if n not in visible | hollow | partly
    ]
    return found


CHECKS = {
    "joint_width": joint_width,
    "sheet_thickness": sheet_thickness,
    "seam_width": seam_width,
    "flush_seam": flush_seam,
    "seam_depth": seam_depth,
    "smooth_edge": smooth_edge,
    "bends_one_way": bends_one_way,
    "falls_between": falls_between,
    "ledge_width": ledge_width,
    "valid_solid": valid_solid,
    "no_hollow": no_hollow,
    "no_shared_volume": no_shared_volume,
    "free_opening": free_opening,
    "no_way_through": no_way_through,
}


def run(request: dict) -> dict:
    """One answer for each piece that is asked, see `shares.py`."""
    parts, answers = Parts(request["parts"], request["missing"]), []
    for asked in request["asked"]:
        check, names, tally = asked["check"], asked["parts"], None
        try:
            if "share" in asked:
                found, tally = shared_volumes(
                    parts, names, check, asked["share"], asked.get("about")
                )
            else:
                places = asked["places"]
                if check["kind"] == "no_hollow":
                    places = {"ridges": asked["ridges"], "arches": asked["arches"]}
                found = CHECKS[check["kind"]](parts, names, check, places)
        except Exception as error:  # One check that fails must not lose the others.
            print(f"{asked['rule_id']}: stopped, {said(error)}", flush=True)
            reason = f"The check failed: {type(error).__name__}"
            found = [{"status": "not_checked", "reason": reason}]
        answers.append({"piece": asked["piece"], "findings": found, "tally": tally})
    return {"answers": answers}


if __name__ == "__main__":
    raise SystemExit(work("rules", run))
