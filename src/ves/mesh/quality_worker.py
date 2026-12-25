"""Mesh scan for ves.mesh.quality. Runs inside Blender's own Python and changes nothing.

It uses Blender only for its fast nearest-point, crossing and ray searches. Units are millimetres.
"""

import argparse
import json
import math
import os
import random
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

SIGHT_POINTS = 150
PARITY_RAYS = 5


def directions(count):
    """Evenly spread unit vectors, none along an axis, where rays would run along flat faces."""
    turn = math.pi * (3 - math.sqrt(5))
    found = []
    for i in range(count):
        z = 1 - (2 * i + 1) / count
        r = math.sqrt(1 - z * z)
        found.append(Vector((r * math.cos(turn * i + 0.3), r * math.sin(turn * i + 0.3), z)))
    return found


SIGHT = directions(64)


class Body:
    def __init__(self, item, part, pose):
        self.name = item["instance_id"]
        self.part = item["part_id"], item["part_revision"]
        x, y, z, w = pose["rotation_xyzw"]
        points, axis = np.array(part["positions_mm"], float).reshape(-1, 3), np.array((x, y, z))
        turn = 2 * np.cross(axis, points)
        self.points = points + w * turn + np.cross(axis, turn) + np.array(pose["translation_mm"])
        self.triangles = np.array(part["triangles"], int).reshape(-1, 3)
        self.low, self.high = self.points.min(axis=0), self.points.max(axis=0)
        self.corners = self.points[self.triangles]
        cross = np.cross(
            self.corners[:, 1] - self.corners[:, 0], self.corners[:, 2] - self.corners[:, 0]
        )
        length = np.linalg.norm(cross, axis=1)
        self.area = length / 2
        self.normals = cross / np.maximum(length, 1e-12)[:, None]
        self.tree = BVHTree.FromPolygons(self.points.tolist(), self.triangles.tolist())
        ends = np.sort(self.triangles[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
        self.edges = np.unique(ends, axis=0)

    def near_box(self, other, reach):
        """Triangles whose box comes within reach of the box of the other body."""
        low, high = self.corners.min(axis=1), self.corners.max(axis=1)
        return ((low <= other.high + reach) & (high >= other.low - reach)).all(axis=1)


def edge_points(body, other, reach, step):
    """Points at most step apart on the edges, as far as they are near the other body."""
    a, b = body.points[body.edges[:, 0]], body.points[body.edges[:, 1]]
    low, high = other.low - reach, other.high + reach
    near = ((np.minimum(a, b) <= high) & (np.maximum(a, b) >= low)).all(axis=1)
    a, b = a[near], b[near]
    if not len(a):
        return np.empty((0, 3))
    # Cut each edge to the box first, so that a long edge costs no more than its near part.
    way = np.where(np.abs(b - a) < 1e-12, 1e-12, b - a)
    one, two = (low - a) / way, (high - a) / way
    start = np.clip(np.minimum(one, two).max(axis=1), 0, 1)
    stop = np.clip(np.maximum(one, two).min(axis=1), 0, 1)
    keep = stop >= start
    a, b = a[keep] + (b - a)[keep] * start[keep, None], a[keep] + (b - a)[keep] * stop[keep, None]
    count = np.ceil(np.linalg.norm(b - a, axis=1) / step).astype(int) + 1
    which = np.repeat(np.arange(len(a)), count)
    first = np.repeat(np.cumsum(count) - count, count)
    share = (np.arange(count.sum()) - first) / np.maximum(count[which] - 1, 1)
    return a[which] + (b - a)[which] * share[:, None]


def least_gap(a, b, reach, stop, step=None):
    """Least distance between two meshes that do not cross, or None beyond reach.

    The closest places are a corner over a face or two crossing edges. Edges are sampled at half of
    reach, which finds any gap to within a few percent of reach. A smaller step is more exact. It
    ends early below stop.
    """
    best = None
    for one, other in ((a, b), (b, a)):
        for point in edge_points(one, other, reach, step or reach / 2):
            distance = other.tree.find_nearest(point.tolist(), reach * 1.04)[3]
            if distance is not None and (best is None or distance < best):
                best = distance
                if best <= stop:
                    return best
    return best


def nearest(group, others):
    """The body nearest to a group of bodies that touches none of them, and its distance."""
    boxes = [
        (np.linalg.norm(np.maximum(np.maximum(b.low - a.high, a.low - b.high), 0)), i, j)
        for i, a in enumerate(group)
        for j, b in enumerate(others)
    ]
    # Some corner of one body is at least this near to the other, so nothing further matters.
    _, i, j = min(boxes)
    best, name = others[j].tree.find_nearest(group[i].points[0].tolist())[3], others[j].name
    for room, i, j in sorted(boxes):
        if room >= best:
            break
        a, b, reach = group[i], others[j], max(room * 1.1, 1.0)
        while (gap := least_gap(a, b, min(reach, best), 0)) is None and reach < best:
            reach *= 2
        if gap is not None:  # Now with steps that are small beside the gap.
            gap = min(gap, least_gap(a, b, gap, 0, max(gap / 5, 0.1)) or gap)
            if gap < best:
                best, name = gap, b.name
    return {"instance": name, "gap_mm": best}


def inside(body, point):
    """Whether the point is in the material: most rays leave through an odd number of skins."""
    odd = 0
    for direction in SIGHT[:: len(SIGHT) // PARITY_RAYS][:PARITY_RAYS]:
        origin, hits = Vector(point), 0
        while True:
            place = body.tree.ray_cast(origin, direction)[0]
            if place is None:
                break
            hits += 1
            origin = place + direction * 1e-2
        odd += hits % 2
    return odd * 2 > PARITY_RAYS


def any_inside(a, b):
    """Whether a corner of a is in the material of b, tried at places spread over a."""
    if (a.low > b.high).any() or (a.high < b.low).any():
        return False
    return any(inside(b, p) for p in a.points[:: max(1, len(a.points) // 12)].tolist())


def clip(polygon, triangle):
    """Part of a polygon inside a counterclockwise triangle, both in one plane (2D)."""
    for i in range(3):
        (x0, y0), (x1, y1) = triangle[i], triangle[(i + 1) % 3]
        side = [(x1 - x0) * (y - y0) - (y1 - y0) * (x - x0) for x, y in polygon]
        kept = []
        for j, (p, s) in enumerate(zip(polygon, side, strict=True)):
            q, t = polygon[j - 1], side[j - 1]
            if (s >= 0) != (t >= 0):
                share = t / (t - s)
                kept.append((q[0] + (p[0] - q[0]) * share, q[1] + (p[1] - q[1]) * share))
            if s >= 0:
                kept.append(p)
        polygon = kept
        if len(polygon) < 3:
            return []
    return polygon


def shared_area(a, b, limit):
    """Area in which faces of a and b lie within limit of each other: same way and face to face.

    Also returns the corners of the shared places that look the same way.

    It is computed from the triangles and not sampled, so a small contact between large
    triangles counts too.
    """
    keep_a, keep_b = (np.flatnonzero(x.near_box(y, limit)) for x, y in ((a, b), (b, a)))
    total, places = {True: 0.0, False: 0.0}, []
    corners_b, normals_b = b.corners[keep_b], b.normals[keep_b]
    low_b, high_b = corners_b.min(axis=1) - limit, corners_b.max(axis=1) + limit
    for index in keep_a:
        if a.area[index] < 1e-9:
            continue
        corners, normal = a.corners[index], a.normals[index]
        facing = normals_b @ normal
        near = (np.abs(facing) > 0.9998) & (low_b <= corners.max(axis=0)).all(axis=1)
        near &= (high_b >= corners.min(axis=0)).all(axis=1)
        for other in np.flatnonzero(near):
            height = (corners_b[other] - corners[0]) @ normal
            if height.min() > limit or height.max() < -limit:
                continue
            u = (corners[1] - corners[0]) / np.linalg.norm(corners[1] - corners[0])
            v = np.cross(normal, u)
            flat = [((p - corners[0]) @ u, (p - corners[0]) @ v) for p in corners]
            polygon = clip(
                [((p - corners[0]) @ u, (p - corners[0]) @ v) for p in corners_b[other]], flat
            )
            if not polygon:
                continue
            # Height of the other plane at each corner of the shared polygon.
            n = normals_b[other]
            base = (corners_b[other][0] - corners[0]) @ n
            rise = [(base - x * (u @ n) - y * (v @ n)) / (normal @ n) for x, y in polygon]
            if max(map(abs, rise)) > limit:
                continue
            area = 0.5 * sum(
                p[0] * q[1] - q[0] * p[1]
                for p, q in zip(polygon, polygon[1:] + polygon[:1], strict=True)
            )
            total[bool(facing[other] > 0)] += abs(area)
            if facing[other] > 0:
                places += [corners[0] + x * u + y * v for x, y in polygon]
    return total[True], total[False], places


def sees_outside(body, everything, rng):
    """Whether a straight line leads from some point of the body to the outside."""
    usable = np.flatnonzero(body.area > 1e-9)
    if not len(usable):
        return True
    chosen = rng.choices(usable.tolist(), weights=body.area[usable].tolist(), k=SIGHT_POINTS)
    for index in chosen:
        r, s = rng.random(), rng.random()
        if r + s > 1:
            r, s = 1 - r, 1 - s
        p, q, t = body.corners[index]
        normal = Vector(body.normals[index])
        start = Vector(p + r * (q - p) + s * (t - p)) + normal * 1e-2
        for direction in SIGHT:
            if direction.dot(normal) > 0.05 and everything.ray_cast(start, direction)[0] is None:
                return True
    return False


def box(points):
    """Bounds in the vehicle frame."""
    points = np.asarray(points)
    low, high = points.min(axis=0), points.max(axis=0)
    return {"minimum_mm": low.tolist(), "maximum_mm": high.tolist()}


def meeting(a, b):
    """Box around the places where two meshes cross, or else around what their boxes share."""
    pairs = np.array(a.tree.overlap(b.tree), int).reshape(-1, 2)
    if not len(pairs):
        ends = np.sort([np.maximum(a.low, b.low), np.minimum(a.high, b.high)], axis=0)
        return box(ends)
    one, two = a.corners[pairs[:, 0]], b.corners[pairs[:, 1]]
    low = np.maximum(one.min(axis=1), two.min(axis=1))
    return box(np.concatenate([low, np.minimum(one.max(axis=1), two.max(axis=1))]))


def scan(job, settings):
    parts = {(p["part_id"], p["revision"]): p for p in job["parts"]}
    bodies = [
        Body(i, parts[i["part_id"], i["part_revision"]], settings["poses"][i["instance_id"]])
        for i in job["instances"]
        if i["instance_id"] in settings["poses"]
    ]
    reach, near, limit = (settings[k] for k in ("floating_mm", "near_mm", "coincident_mm"))
    far = max(reach, near)
    group = list(range(len(bodies)))

    def root(i):
        while group[i] != i:
            i = group[i]
        return i

    low, high = np.array([b.low for b in bodies]), np.array([b.high for b in bodies])
    candidates, coincident = [], []
    for i, a in enumerate(bodies):
        room = np.maximum(np.maximum(low[i + 1 :] - a.high, a.low - high[i + 1 :]), 0)
        for j in np.flatnonzero((room**2).sum(axis=1) <= far**2) + i + 1:
            b = bodies[j]
            crossing = bool(a.tree.overlap(b.tree))
            within = not crossing and (any_inside(a, b) or any_inside(b, a))
            gap = 0.0 if crossing or within else least_gap(a, b, far, min(near, reach) / 4)
            if gap is None:
                continue
            pair = [a.name, b.name]
            if gap <= reach * 1.04:
                group[root(i)] = root(int(j))
            if gap <= near:
                candidates.append({"instances": pair, "place": meeting(a, b)})
                same, facing, places = shared_area(a, b, limit)
                if same or facing:
                    found = {"instances": pair, "same_way_mm2": same, "facing_mm2": facing}
                    coincident.append(found | ({"place": box(places)} if places else {}))
    groups = {}
    for i in range(len(bodies)):
        groups.setdefault(root(i), []).append(i)
    ranked = sorted(groups.values(), key=lambda g: (-sum(bodies[i].area.sum() for i in g), g))
    rng, offset, points, faces = random.Random(1), 0, [], []
    for body in bodies:
        points += body.points.tolist()
        faces += (body.triangles + offset).tolist()
        offset += len(body.points)
    everything = BVHTree.FromPolygons(points, faces)
    small = settings["zero_area_mm2"]
    zero = []
    for part in job["parts"]:
        key = part["part_id"], part["revision"]
        placed = [b for b in bodies if b.part == key]
        if placed and (bad := placed[0].area < small).any():
            found = {"part_id": key[0], "triangles": int(bad.sum())}
            found["instances"] = [b.name for b in placed]
            zero.append(found | {"place": box(placed[0].corners[bad].reshape(-1, 3))})
    return {
        "candidates": candidates,
        "coincident": coincident,
        "floating": [
            {
                "instances": [bodies[i].name for i in g],
                "place": box([p for i in g for p in (bodies[i].low, bodies[i].high)]),
                "nearest": nearest(
                    [bodies[i] for i in g], [b for i, b in enumerate(bodies) if i not in g]
                ),
            }
            for g in ranked[1:]
        ],
        "not_visible": [
            {"instance": b.name, "place": box([b.low, b.high])}
            for b in bodies
            if not sees_outside(b, everything, rng)
        ],
        "zero_area": zero,
    }


def main():
    parser = argparse.ArgumentParser()
    for name in ("--job", "--output", "--settings"):
        parser.add_argument(name, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    if os.path.exists(args.output):
        raise SystemExit("Output already exists")
    with open(args.job, encoding="utf-8") as stream:
        job = json.load(stream)
    with open(args.settings, encoding="utf-8") as stream:
        settings = json.load(stream)
    if job.get("schema_version") != "ves.mesh-job.v1" or job.get("units") != "mm":
        raise SystemExit("Unsupported mesh job")
    if settings.get("schema_version") != "ves.quality-settings.v1":
        raise SystemExit("Unsupported settings")
    found = scan(job, settings)
    with open(args.output, "x", encoding="utf-8") as stream:
        json.dump(found, stream, allow_nan=False)
    print("VES_BLENDER_VERSION " + bpy.app.version_string)


if __name__ == "__main__":
    main()
