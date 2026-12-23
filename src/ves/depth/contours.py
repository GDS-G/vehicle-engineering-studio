"""Closed lines of the top picture, and the edges of side and end pictures."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .regions import SMALLEST, Face, border
from .views import View

Range = tuple[float, float]
THIN = 8.0  # Pixels; a lower face in a side picture gives no edge, as its lean cannot be seen.
MOST_POINTS = 200  # Of an outline; the generators take no more.
CLOSEST_MM = 1.0
STEEPEST = 0.7  # Rise over run of a curved top edge.


@dataclass
class Contour:
    """A closed line of the top picture."""

    mask: np.ndarray  # Everything inside the middle of the line.
    x: Range
    y: Range
    hole: bool  # Shows the background.
    partial: bool = False  # Not a line of one height: a piece of a flank, or not closed.


@dataclass(frozen=True)
class Edge:
    """A level edge of a side face: what a line of the top picture looks like from the side."""

    face: int
    side: str  # Whether the height is that inside or outside the line of the top picture.
    range: Range
    level: float
    lower: bool = False  # Something in front may hide the real lower edge.


def whole(view: View, faces: list[Face]) -> np.ndarray:
    """All faces of the largest connected part of the picture."""
    solid = np.zeros(view.picture.shape, bool)
    for face in faces:
        if not face.background:
            solid[face.box] |= face.mask
    labels, count = ndimage.label(ndimage.binary_dilation(solid, iterations=3))
    if count:
        solid &= labels == 1 + int(np.argmax(np.bincount(labels.ravel())[1:]))
    return solid


def skyline(view: View, faces: list[Face]) -> tuple[np.ndarray, np.ndarray]:
    """Places across, and the greatest height that the picture shows at each of them."""
    solid = whole(view, faces)
    columns = np.flatnonzero(solid.any(axis=0))
    return view.across(columns), view.upward(solid[:, columns].argmax(axis=0) - 1.0)


def extent(view: View, faces: list[Face], dark: np.ndarray) -> tuple[Range, Range] | None:
    """Range of the whole part across and upward, measured at the middle of its outer line."""
    solid = whole(view, faces)
    if not solid.any():
        return None
    box = ndimage.find_objects(solid.astype(int))[0]
    ends = []
    for axis, place in ((1, view.across), (0, view.upward)):
        both = sorted(float(place(border(dark, solid[box], box, axis, e))) for e in (-1, 1))
        ends.append((both[0], both[1]))
    return ends[0], ends[1]


def group_border(dark, mask, box, axis, end) -> float:
    """Like `border`, for a mask that includes the line itself."""
    k = box[axis].start if end < 0 else box[axis].stop - 1
    local, across = (dark, mask) if axis == 0 else (dark.T, mask.T)
    places = np.flatnonzero(across[k])
    places = places[len(places) // 4 : max(len(places) - len(places) // 4, 1)]
    steps = k - end * np.arange(-1, 5)
    steps = steps[(steps >= 0) & (steps < local.shape[0])]
    profile = local[np.ix_(steps, places)].mean(axis=1)
    i = int(np.argmax(profile))
    near = slice(max(i - 1, 0), i + 2)
    return float(np.average(steps[near], weights=profile[near] + 1e-9))


def find_contours(view: View, faces: list[Face], dark: np.ndarray) -> list[Contour]:
    """Outer lines of faces, and lines around groups of faces that stand in another face."""
    shape = view.picture.shape
    found: list[Contour] = []

    def add(mask, hole, box, group):
        measure = group_border if group else lambda d, m, b, a, e: border(d, m[b], b, a, e)
        ends = []
        for axis, place in ((1, view.across), (0, view.upward)):
            both = sorted(float(place(measure(dark, mask, box, axis, e))) for e in (-1, 1))
            ends.append((both[0], both[1]))
        full = ndimage.binary_fill_holes(mask)
        full = ndimage.binary_erosion(full) if group else ndimage.binary_dilation(full)
        labels, _ = ndimage.label(full)
        if np.bincount(labels.ravel())[1:].max(initial=0) < SMALLEST:
            return  # A stretch of line, not an area.
        near = 3.5 * view.mm_per_pixel  # A face gives its line better than a group does.
        for other in found:
            pairs = zip((*ends[0], *ends[1]), (*other.x, *other.y), strict=True)
            if max(abs(a - b) for a, b in pairs) <= near:
                other.hole |= hole
                other.mask = ndimage.binary_fill_holes(other.mask | full)
                return
        found.append(Contour(full, ends[0], ends[1], hole))

    for face in faces:
        rows, columns = face.box
        inside = min(rows.start, columns.start) > 0
        if inside and rows.stop < shape[0] and columns.stop < shape[1]:
            add(face.full(shape), face.background, face.box, False)
    for face in faces:
        if face.background:
            continue
        mask = face.full(shape)
        inner = ndimage.binary_fill_holes(mask) & ~mask
        labels, _ = ndimage.label(inner, np.ones((3, 3)))
        for i, box in enumerate(ndimage.find_objects(labels), start=1):
            group = labels == i
            if group.sum() >= 40:
                add(group, False, box, True)
    near = 2.5 * view.mm_per_pixel
    for one in found:
        for other in found:
            if one is other or not contains(other, one, near):
                continue
            ends = zip((*one.x, *one.y), (*other.x, *other.y), strict=True)
            one.partial |= any(abs(a - b) <= near for a, b in ends)
            # Something inside the range but outside the line: the line is not closed there.
            other.partial |= bool((one.mask & ~other.mask).sum() > 0.5 * one.mask.sum())
    for face in faces:
        if face.background or face.mask.sum() < 400:
            continue
        mask = face.full(shape)
        filled = ndimage.binary_fill_holes(mask)
        for one in found:
            size = one.mask.sum()
            if one.partial or size >= filled.sum() or (one.mask & filled).sum() < 0.9 * size:
                continue
            # A face around a level line touches all of it. Around a piece of a flank it does not.
            wide = ndimage.binary_dilation(one.mask, iterations=4)
            ring = wide & ~ndimage.binary_dilation(one.mask, iterations=2)
            one.partial |= bool(0.1 < (ring & mask).sum() / ring.sum() < 0.75)
    return found


def contains(outer: Contour, inner: Contour, near: float) -> bool:
    """Whether the range of one contour lies in that of a larger one."""
    size, other = ((c.x[1] - c.x[0]) * (c.y[1] - c.y[0]) for c in (outer, inner))
    return size > other and all(
        a[0] <= b[0] + near and a[1] >= b[1] - near
        for a, b in ((outer.x, inner.x), (outer.y, inner.y))
    )


def form(face: Face, near: float) -> str:
    """Say "upright" or "leaning" if both sides of a side face are straight, else "other".

    A face that something hides in part, or that runs into its neighbour, has a bent side.
    """
    left = face.mask.argmax(axis=1)
    right = face.mask.shape[1] - 1 - face.mask[:, ::-1].argmax(axis=1)
    cut = slice(2, -2) if len(left) > 8 else slice(None)
    left, right = left[cut], right[cut]  # The corners are often cut or drawn out.
    rows = np.arange(len(left))
    if max(np.ptp(left), np.ptp(right)) <= near:
        return "upright"
    for side, way in ((left, -1), (right, 1)):
        straight = np.interp(rows, (0, rows[-1]), (side[0], side[-1]))
        if abs(side - straight).max() > near or way * (side[-1] - side[0]) < 0:
            return "other"
    return "leaning"


def find_edges(view: View, faces: list[Face]) -> list[Edge]:
    """Edges of side faces that a line of one height in the top picture may have drawn.

    The highest edge of a face gives the height inside the line, and the lowest edge the height
    outside it. If the face leans, each of them is a fold with the same height on both sides.
    """
    found = []
    for face in faces:
        low, high = face.upward
        if face.background or high - low < THIN * view.mm_per_pixel:
            continue
        kind = form(face, 2.5)
        found.append(Edge(face.index, "inside", face.top_edge, high))
        if kind == "leaning":
            found.append(Edge(face.index, "outside", face.top_edge, high))
            found.append(Edge(face.index, "inside", face.bottom_edge, low, True))
        if kind != "other":
            found.append(Edge(face.index, "outside", face.bottom_edge, low, True))
        elif curved := curved_top(view, face):
            found.append(curved)
            found.append(Edge(face.index, "outside", face.bottom_edge, low, True))
    return found


def curved_top(view: View, face: Face) -> Edge | None:
    """The middle height of an upright face's curved top: its ends lie far above its foot."""
    near = 2.5 * view.mm_per_pixel
    low, high = face.upward
    first = face.mask.argmax(axis=0)
    ends = int(max(first[2:4].max(), first[-4:-2].max())) if len(first) >= 12 else len(face.mask)
    if ends > 0.6 * len(face.mask):
        return None
    below = face.mask[ends + 1 :]
    upright = below[:, :3].any(axis=1).all() and below[:, -3:].any(axis=1).all()
    full = max(abs(a - b) for a, b in zip(face.bottom_edge, face.across, strict=True)) <= near
    bend = abs(np.diff(ndimage.gaussian_filter1d(first.astype(float), 2))).max()
    if not (upright and full) or bend >= STEEPEST:
        return None
    middle = float(np.median(view.upward(first + face.box[0].start - 1.0)))
    return Edge(face.index, "inside", face.across, middle)


def polygon(contour: Contour) -> list[tuple[float, float]]:
    """The line as corner points (x, y), scaled to its measured range."""
    corners = trace(contour.mask)
    line = (corners + np.roll(corners, -1, axis=0)) / 2  # The middles do not follow the stairs.
    low, high = line.min(axis=0), line.max(axis=0)

    def place(points):
        x = np.interp(points[:, 1], (low[1], high[1]), contour.x)
        y = np.interp(points[:, 0], (low[0], high[0]), contour.y[::-1])
        return np.column_stack([x, y])

    return tidy(line, place)


def tidy(line: np.ndarray, place) -> list[tuple[float, float]]:
    """Corner points of a closed line in pixels, counter-clockwise in mm as `place` gives them.

    A recipe takes at most `MOST_POINTS`, no two neighbours closer than `CLOSEST_MM`, and no
    crossing. The line is simplified until it fits; if it never does, there are no points.
    """
    for tolerance in 0.7 * 1.5 ** np.arange(8):
        ring = apart(place(simplify(line, tolerance)))
        if 3 <= len(ring) <= MOST_POINTS and not crosses(ring):
            x, y = ring.T
            turn = np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)
            return [(float(a), float(b)) for a, b in (ring if turn > 0 else ring[::-1])]
    return []


def apart(ring: np.ndarray) -> np.ndarray:
    """Leave out points that lie too close to the one before them."""
    kept = [ring[0]]
    for point in ring[1:]:
        if np.hypot(*(point - kept[-1])) >= CLOSEST_MM:
            kept.append(point)
    while len(kept) > 1 and np.hypot(*(kept[-1] - kept[0])) < CLOSEST_MM:
        kept.pop()
    return np.array(kept)


def crosses(ring: np.ndarray) -> bool:
    """Whether two sides of a closed line that are not neighbours cross or touch."""
    a, b = ring, np.roll(ring, -1, axis=0)

    def side(p, q, r):
        u, v = q - p, r - p
        return np.sign(np.round(u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0], 6))

    p, q, r, s = a[:, None], b[:, None], a[None], b[None]
    reach = [
        np.maximum(np.minimum(p, q), np.minimum(r, s)),
        np.minimum(np.maximum(p, q), np.maximum(r, s)),
    ]
    meet = (side(p, q, r) * side(p, q, s) <= 0) & (side(r, s, p) * side(r, s, q) <= 0)
    meet &= (reach[0] <= reach[1]).all(axis=-1)
    count = len(ring)
    step = (np.arange(count)[:, None] - np.arange(count)[None]) % count
    return bool((meet & (step > 1) & (step < count - 1)).any())


def trace(mask: np.ndarray) -> np.ndarray:
    """Pixel corners (row, column) around the longest border of a mask."""
    padded = np.pad(mask, 1)
    ahead: dict[tuple[int, int], list[tuple[int, int]]] = {}
    # Each side of a marked pixel that has an unmarked neighbour, with the pixel on its right.
    for (dr, dc), (a, b) in {
        (-1, 0): ((0, 0), (0, 1)),
        (0, 1): ((0, 1), (1, 1)),
        (1, 0): ((1, 1), (1, 0)),
        (0, -1): ((1, 0), (0, 0)),
    }.items():
        open_ = padded[1:-1, 1:-1] & ~np.roll(padded, (-dr, -dc), (0, 1))[1:-1, 1:-1]
        for r, c in np.argwhere(open_).tolist():
            ahead.setdefault((r + a[0], c + a[1]), []).append((r + b[0], c + b[1]))
    longest: list[tuple[int, int]] = []
    while ahead:
        start = here = next(iter(ahead))
        loop = []
        while True:
            loop.append(here)
            following = ahead[here].pop()
            if not ahead[here]:
                del ahead[here]
            here = following
            if here == start:
                break
        longest = max(longest, loop, key=len)
    return np.array(longest, float)


def simplify(line: np.ndarray, tolerance: float) -> np.ndarray:
    """Leave out points that lie within `tolerance` of the line between their neighbours."""
    count = len(line)
    far = int(np.argmax(np.sum((line - line[0]) ** 2, axis=1)))
    ring = np.vstack([line, line[:1]])
    keep, open_ = {0, far}, [(0, far), (far, count)]
    while open_:
        a, b = open_.pop()
        if b - a < 2:
            continue
        run = ring[b] - ring[a]
        off = ring[a + 1 : b] - ring[a]
        length = float(np.hypot(*run))
        distance = (
            abs(run[0] * off[:, 1] - run[1] * off[:, 0]) / length if length else np.hypot(*off.T)
        )
        i = int(np.argmax(distance))
        if distance[i] > tolerance:
            keep.add(a + 1 + i)
            open_ += [(a, a + 1 + i), (a + 1 + i, b)]
    return line[sorted(keep)]
