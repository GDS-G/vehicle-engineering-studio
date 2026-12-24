"""Measures finished parts for the rules, in a process of its own. See `check.py`."""

from __future__ import annotations

import itertools
import math
from pathlib import Path

from ves.generators.measure import SLACK_MM, _box, _boxes_apart, work

from .report import MOST_PARTS, NEAR_MM
from .subject import STEP_FILES

BESIDE = 0.05  # Lines this far beside one that met nothing have to meet nothing either.
LONGEST = 20_000  # Lines for one place. Beyond that they stand further apart, and it says so.
FAR = 1e5


class Parts:
    """The parts that could be read, and why the others could not."""

    def __init__(self, entries: list[dict]):
        from build123d import import_brep, import_step

        self.shapes, self.wrong, self.roles, self.boxes = {}, {}, {}, {}
        self.finders: dict = {}
        self.insides: dict = {}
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

    def holds(self, name: str, point) -> bool:
        """Whether a point lies in the metal of a part."""
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_IN

        if name not in self.insides:
            solids = self.shapes[name].solids()
            self.insides[name] = [BRepClass3d_SolidClassifier(s.wrapped) for s in solids]
        for one in self.insides[name]:
            one.Perform(gp_Pnt(*point), 1e-6)
            if one.State() == TopAbs_IN:
                return True
        return False


def unread(parts: Parts, names) -> list[dict]:
    return [
        {"status": "not_checked", "parts": [n], "reason": parts.wrong[n]}
        for n in names
        if n in parts.wrong
    ]


def valid_solid(parts: Parts, names: list[str], check: dict, places) -> list[dict]:
    found = unread(parts, names)
    for name in (n for n in names if n in parts.shapes):
        shape = parts.shapes[name]
        solids = shape.solids()
        loose = len(shape.faces()) - sum(len(s.faces()) for s in solids)
        why = None
        if len(solids) != 1:
            why = f"It has {len(solids)} solids instead of one"
        elif loose:
            why = f"{loose} faces belong to no solid"
        elif not solids[0].is_valid:
            why = "The kernel calls the solid invalid"
        elif not all(shell.wrapped.Closed() for shell in solids[0].shells()):
            why = "The solid is not closed"
        elif solids[0].volume <= 0:
            why = "The solid is inside out"
        found.append({"status": "not_met" if why else "met", "parts": [name], "reason": why})
    return found


def no_shared_volume(parts: Parts, names: list[str], check: dict, places) -> list[dict]:
    """One finding for each place where two parts share more than the limit."""
    found, most = unread(parts, names), 0.0
    limit, compared = check["noise_mm3"], 0
    solids = {}
    for name in (n for n in names if n in parts.shapes):
        own = parts.shapes[name].solids()
        if own and all(s.volume > 0 for s in own):
            solids[name] = own
            continue
        reason = "Its solid is inside out" if own else "It has no solid"
        found.append({"status": "not_checked", "parts": [name], "reason": reason})
    for a, b in itertools.combinations(solids, 2):
        if _boxes_apart(parts.boxes[a], parts.boxes[b]) > 0:
            continue
        try:
            shared = [p for x in solids[a] for y in solids[b] for p in shared_pieces(x, y)]
        except Exception:
            reason = "The kernel could not intersect them"
            found.append({"status": "not_checked", "parts": [a, b], "reason": reason})
            continue
        compared += 1
        volume = sum(p[0] for p in shared)
        if volume <= limit:
            most = max(most, volume)
            continue
        groups = by_place(shared)
        large = [(value, at, None) for value, at in groups if value > limit]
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
    if len(solids) > 1 or not found:
        reason = f"{compared} pairs lie close enough to share volume; none of the others can"
        found.append(
            {"status": "met", "reason": reason, "value": most, "unit": "mm3", "limit": limit}
        )
    return found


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
    top = max((parts.boxes[n][2][1] for n in known), default=0.0) + 1
    for place in places:
        spots, spacing = grid(place["outline"], check["spacing_mm"], check["margin_mm"])
        common = {"place": place["name"], "spacing_mm": spacing}
        if not spots:
            reason = "The opening is smaller than the margin beside its edge"
            found.append(common | {"status": "not_checked", "reason": reason})
            continue
        floor, highest, blocked, by = place["free_down_to_mm"], None, 0, {}
        for x, y in spots:
            first = None
            for name in known:
                (x0, x1), (y0, y1), (_, z1) = parts.boxes[name]
                if not (x0 <= x <= x1 and y0 <= y <= y1 and z1 > floor):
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


CHECKS = {
    "valid_solid": valid_solid,
    "no_shared_volume": no_shared_volume,
    "free_opening": free_opening,
    "no_way_through": no_way_through,
}


def run(request: dict) -> dict:
    parts, found = Parts(request["parts"]), {}
    for asked in request["asked"]:
        check = asked["check"]
        try:
            made = CHECKS[check["kind"]](parts, asked["parts"], check, asked["places"])
        except Exception as error:  # One check that fails must not lose the others.
            reason = f"The check failed: {type(error).__name__}"
            made = [{"status": "not_checked", "reason": reason}]
        none = [{"status": "not_checked", "reason": "The build has no part of this kind"}]
        found[asked["rule_id"]] = made or none
    return {"findings": found}


if __name__ == "__main__":
    raise SystemExit(work("rules", run))
