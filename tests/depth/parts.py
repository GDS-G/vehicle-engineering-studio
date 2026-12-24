"""Invented parts with known heights, and drawings of them.

The drawings come from the exact shape on a 1 mm grid, not from the code under test.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy import ndimage

from ves.depth.views import FRAMES, View

LENGTH, WIDTH, BASE = 1200, 800, 100  # Plate, top side at Z = BASE.
MARGIN = 60


@dataclass
class Part:
    z: np.ndarray  # Heights in mm, NaN where nothing is.
    faces: np.ndarray  # A number for each smooth face.
    flanks: list  # Numbers of the faces that slope.
    lines: list  # Middle, size, and height inside and outside of each line, for a flat plate.


def axes():
    x = np.arange(-LENGTH // 2 - MARGIN, LENGTH // 2 + MARGIN) + 0.5
    y = np.arange(-WIDTH // 2 - MARGIN, WIDTH // 2 + MARGIN) + 0.5
    return np.meshgrid(x, y)  # Row = Y, column = X.


def inside_box(x, y, cx, cy, length, width):
    """Distance to the nearest edge, positive inside."""
    return np.minimum(length / 2 - abs(x - cx), width / 2 - abs(y - cy))


def slope(distance, height, flank):
    """Height that grows from 0 at the edge to `height`, over `flank` mm."""
    return height * np.clip(distance / flank, 0, 1)


def shapes_of(kind):
    """Shapes as (middle, size, height, flank width or 0, round or not)."""
    shapes = []
    if kind in ("full", "slopes"):  # Tapered tower, box with sloped sides, recessed floor.
        shapes.append(((-380, 190), (260, 260), 180, 45, True))
        shapes.append(((420, 230), (220, 180), 70, 40, False))
        shapes.append(((20, 170), (340, 240), -60, 40, False))
    if kind in ("full", "upright"):  # Upright walls.
        shapes.append(((-420, -220), (140, 140), 120, 0, True))
        shapes.append(((430, -240), (160, 130), 50, 0, False))
    for cy, height in ((-60, 10), (-150, -10), (-240, 10), (-330, -10)):  # Ribs.
        shapes.append(((0, cy), (480, 44), height, 12, False))
    return shapes


def random_shapes(seed, count=9):
    """Shapes that do not touch, at random places."""
    random = np.random.default_rng(seed)
    shapes = []
    for _ in range(4000):
        if len(shapes) == count:
            break
        round_ = bool(random.random() < 0.4)
        size = random.integers(60, 280, 2)
        size = (int(size[0]), int(size[0] if round_ else size[1]))
        middle = (int(random.integers(-560, 560)), int(random.integers(-360, 360)))
        if any(abs(middle[i]) + size[i] / 2 > (570, 370)[i] for i in (0, 1)):
            continue
        if any(
            all(abs(middle[i] - m[i]) < (size[i] + s[i]) / 2 + 15 for i in (0, 1))
            for m, s, *_ in shapes
        ):
            continue
        height = int(random.choice([-60, -30, 20, 40, 70, 110, 160]))
        widest = min(size) // 2 - 15
        flank = int(random.integers(12, 40)) if height < 0 or random.random() < 0.6 else 0
        shapes.append((middle, size, height, min(flank, widest), round_))
    return shapes


def part(kind="full", crown=0.0, shapes=None):
    """An invented plate with towers, a recessed floor, ribs and holes."""
    x, y = axes()
    z = np.full(x.shape, float(BASE)) + crown * (1 - (x / 600) ** 2) * (1 - (y / 400) ** 2)
    faces = np.ones(x.shape, int)
    flanks = []
    lines = [((0, 0), (LENGTH, WIDTH), BASE, 0)]
    for middle, size, height, flank, round_ in shapes_of(kind) if shapes is None else shapes:
        distance = inside_box(x, y, *middle, *size)
        if round_:
            distance = size[0] / 2 - np.hypot(x - middle[0], y - middle[1])
        top = BASE + height
        lines.append((middle, size, BASE if flank else top, BASE))
        number = faces.max()
        if flank:
            flanks.append(number + 1)
            lines.append((middle, (size[0] - 2 * flank, size[1] - 2 * flank), top, top))
            z = z + slope(distance, height, flank)
            faces[(distance > 0) & (distance < flank)] = number + 1
        else:
            z = z + np.where(distance > 0, height, 0)
        faces[(distance > 0) & (distance >= flank)] = number + 2
    if shapes is None:
        for cx, cy in ((-560, 0), (560, 0), (-300, -20), (300, -20), (20, 170)):
            z[np.hypot(x - cx, y - cy) < 18] = np.nan
    z[inside_box(x, y, 0, 0, LENGTH, WIDTH) < 0] = np.nan
    return Part(z, faces, flanks, lines)


def light(azimuth=135.0, elevation=50.0):
    a, e = np.radians([azimuth, elevation])
    return np.array([np.cos(a) * np.cos(e), np.sin(a) * np.cos(e), np.sin(e)])


def seen(z, name):
    """Depth toward the viewer, and the place (row, column of z), for each 1 mm of the picture."""
    if name == "top":
        rows, columns = np.indices(z.shape)
        return z[::-1], rows[::-1], columns[::-1]
    (axis, sign), _, (depth_axis, depth_sign) = FRAMES[name]
    solid = np.where(np.isnan(z), -1.0, z)
    grid = solid if axis == 0 else solid.T  # Row = into the picture, column = across.
    order = slice(None, None, -1) if depth_sign > 0 else slice(None)
    reach = np.maximum.accumulate(grid[order], axis=0)
    tall = int(np.nanmax(z)) + 2 * MARGIN
    levels = np.arange(tall) - MARGIN + 0.5
    first = np.empty((tall, grid.shape[1]), int)
    for column in range(grid.shape[1]):
        first[:, column] = np.searchsorted(reach[:, column], levels)
    first[levels < 0] = grid.shape[0]
    hit = first < grid.shape[0]
    at = np.where(hit, first, 0)
    if depth_sign > 0:
        at = grid.shape[0] - 1 - at
    columns = np.broadcast_to(np.arange(grid.shape[1]), at.shape)
    place = axes()[1][:, 0] if axis == 0 else axes()[0][0]
    depth = np.where(hit, depth_sign * place[at], np.nan)
    rows, cols = (at, columns) if axis == 0 else (columns, at)
    flip = (slice(None, None, -1), slice(None, None, sign))
    return depth[flip], rows[flip], cols[flip]


def draw(
    shape, name, pixels=600, lit=None, ambient=0.25, strength=0.6, line=1.4, noise=0.0, blur=0.0,
    paint=None, shift=(0.0, 0.0), stretch=(1.0, 1.0), seed=0, painted=False,
):  # fmt: skip
    """Shaded drawing with dark lines. `pixels` is the length of the plate in the picture.

    `lit` points to the lamp: right, up and toward the viewer, as seen in the picture.
    `painted` paints instead of drawing: no dark lines, but bright strips of changing strength along
    the edges, uneven shading, soft borders and the traces of a JPEG file.
    """
    lit = light() if lit is None else lit
    right, up, toward = np.zeros((3, 3))
    for vector, (axis, sign) in zip((right, up, toward), FRAMES[name], strict=True):
        vector[axis] = sign
    lit = lit[0] * right + lit[1] * up + lit[2] * toward  # The lamp stands beside the viewer.
    z = shape.z
    filled = np.where(np.isnan(z), 0.0, z)
    by, bx = np.gradient(filled)
    normal = np.stack([-bx, -by, np.ones_like(z)], -1)
    # The 1 mm grid turns an upright round wall into stairs; its direction comes from around it.
    sy, sx = np.gradient(ndimage.gaussian_filter(filled, 3))
    steep = np.hypot(bx, by) > 8
    normal[steep] = np.stack([-sx, -sy, 0.001 * np.ones_like(z)], -1)[steep]
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    depth, rows, cols = seen(z, name)
    n = normal[rows, cols].copy()
    if name != "top":  # An upright wall faces outward; the grid leaves a tiny slope.
        n[(n @ toward) <= 0] = toward
    shade = ambient + strength * np.clip(n @ lit, 0, None)
    if paint is not None:
        shade = shade * paint[rows, cols]
    solid = ~np.isnan(depth)
    shade = np.where(solid, shade, 1.0)
    d = np.where(solid, depth, -1e4)
    edge, fold = np.zeros(d.shape, bool), np.zeros(d.shape, bool)
    kinds = np.where(solid, shape.faces[rows, cols], 0)
    if name != "top":  # The rim of the plate and upright walls are faces of their own.
        level = (d.shape[0] - MARGIN - 0.5) - np.arange(d.shape[0])[:, None]
        # Below the height of its cell the picture shows the side of the step in front of it.
        ahead = np.zeros(2, int)
        ahead[0 if FRAMES[name][2][0] == 1 else 1] = FRAMES[name][2][1]
        last = np.array(z.shape) - 1
        front = tuple(
            np.clip(v + d, 0, m) for v, d, m in zip((rows, cols), ahead, last, strict=True)
        )
        own, before = shape.faces[rows, cols], shape.faces[front]
        side = solid & (level < z[rows, cols] - 1)
        flank = np.isin(own, shape.flanks)
        kinds = np.where(side & ~flank, np.where(before == own - 1, before, -own), kinds)
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (0, 1)
        if name == "top":
            m = np.stack([ndimage.uniform_filter(n[..., i], 3) for i in range(3)], -1)
            step = np.roll(m, -3, axis) - np.roll(m, 3, axis)
            fold |= (np.linalg.norm(step, axis=-1) > 0.35) & solid
            edge |= np.pad(abs(np.diff(d, axis=axis)) > 8, pad)
        else:
            edge |= np.pad(np.diff(kinds, axis=axis) != 0, pad)
    edge |= thin(fold & ~ndimage.binary_dilation(edge, iterations=8))
    size = LENGTH / pixels  # mm per pixel.
    distance = ndimage.distance_transform_edt(~edge)
    random = np.random.default_rng(seed + 1000 * list(FRAMES).index(name))
    if painted:
        uneven = 1 + 0.12 * cloud(random, shade.shape, 150)
        shade = np.where(solid, np.clip(shade * uneven, 0, 0.93), 1.0)
        strip = np.clip(3.5 * size / 2 + 0.5 - distance, 0, 1)
        strip = strip * np.clip(0.45 + 0.35 * cloud(random, shade.shape, 60), 0, 0.9)
        shade = np.where(solid, shade * (1 - strip) + 0.95 * strip, 1.0)  # A rim lies on the part.
        shade = ndimage.gaussian_filter(shade, 1.1 * size)
    else:
        ink = np.clip(line * size / 2 + 0.5 - distance, 0, 1)
        shade = shade * (1 - ink) + 0.08 * ink
    out = (int(shade.shape[0] / size), int(shade.shape[1] / size))
    r = (np.arange(out[0]) - (out[0] - 1) / 2) * size + (shade.shape[0] - 1) / 2
    c = (np.arange(out[1]) - (out[1] - 1) / 2) * size + (shade.shape[1] - 1) / 2
    middle = ((shade.shape[0] - 1) / 2, (shade.shape[1] - 1) / 2)
    r = (r - middle[0]) / stretch[1] + middle[0] + shift[1]
    c = (c - middle[1]) / stretch[0] + middle[1] - shift[0]
    soft = ndimage.gaussian_filter(shade, 0.45 * size)
    picture = ndimage.map_coordinates(soft, np.meshgrid(r, c, indexing="ij"), order=1, cval=1.0)
    if blur:
        picture = ndimage.gaussian_filter(picture, blur)
    if noise:
        picture = picture + np.random.default_rng(seed).normal(0, noise, picture.shape)
    if painted:
        picture = jpeg(np.clip(picture + random.normal(0, 0.01, picture.shape), 0, 1))
    centre = (0.0, 0.0) if name == "top" else (0.0, shade.shape[0] / 2 - MARGIN)
    return View(name, np.clip(picture, 0, 1), size, centre)


def cloud(random, shape, size):
    """Smooth random values around 0 with a spread of 1, changing over about `size` mm."""
    small = random.normal(size=tuple(int(n / size) + 4 for n in shape))
    grid = np.meshgrid(*(np.arange(n) / size + 1 for n in shape), indexing="ij")
    return ndimage.map_coordinates(small, grid, order=3)


def jpeg(picture, quality=75):
    """What is left of a picture after saving it as a JPEG file."""
    file = io.BytesIO()
    Image.fromarray((picture * 255).round().astype(np.uint8)).save(file, "JPEG", quality=quality)
    return np.asarray(Image.open(file), float) / 255


def thin(edge):
    """Middle line of a band of marked places."""
    distance = ndimage.distance_transform_edt(edge)
    return edge & (distance >= ndimage.maximum_filter(distance, 3) - 0.8)


def truth_at(z, x, y):
    """Exact height at project coordinates, NaN outside."""
    column = np.clip(np.floor(np.asarray(x) + LENGTH / 2 + MARGIN).astype(int), 0, z.shape[1] - 1)
    row = np.clip(np.floor(np.asarray(y) + WIDTH / 2 + MARGIN).astype(int), 0, z.shape[0] - 1)
    return z[row, column]


def body(shapes, crown=0.0, pixels=985, seed=0):
    """Top, left and front pictures of an invented vehicle body with steps in both its sides.

    The left side is a plate that stands upright: its length runs along X, its width up from Z = 0,
    and its height is the distance from the middle plane. The right side is its mirror image.
    """
    shape = part(shapes=shapes, crown=crown)
    size = LENGTH / pixels

    def picture(name):
        return draw(shape, name, pixels=pixels, painted=True, seed=seed).picture

    margin = MARGIN / size
    end = picture("front").T[::-1, ::-1]  # Up is Z, to the right is the distance from the middle.
    top = picture("left")[:, ::-1]
    half = end[:, int(round(margin)) :]
    over = top[: top.shape[0] - int(round(margin))]
    return shape, [
        View("top", np.vstack([over, over[::-1]]), size, (0.0, 0.0)),
        View("left", picture("top")[:, ::-1], size, (0.0, WIDTH / 2)),
        View("front", np.hstack([half[:, ::-1], half]), size, (0.0, WIDTH / 2)),
    ]


def scene(boxes, tilt=None, size=2.0, seed=0, names=("top", "left", "front")):
    """Painted pictures of upright boxes (x, y and z ranges, brightness), without perspective.

    `tilt` gives for a view how many degrees it looks down, as art that is not quite straight does.
    Each box shows the face toward the viewer and its top or underside.
    """
    low, high = (np.array([[r[i] for r in b[:3]] for b in boxes]) for i in (0, 1))
    views = []
    for name in names:
        (across, sign), (up, _), (depth, toward) = FRAMES[name]
        angle = np.radians((tilt or {}).get(name, 0.0))
        cos, sin = np.cos(angle), np.sin(angle)
        near = np.maximum(toward * low[:, depth], toward * high[:, depth])
        far = np.minimum(toward * low[:, depth], toward * high[:, depth])
        middle = float(low[:, up].min() + high[:, up].max()) / 2
        width = int(np.ptp([low[:, across].min(), high[:, across].max()])) + 4 * MARGIN
        height = int(np.ptp([low[:, up].min(), high[:, up].max()])) + 6 * MARGIN
        shade, edge = np.ones((height, width)), np.zeros((height, width), bool)
        solid = np.zeros((height, width), bool)

        def paint(columns, levels, tone, shade=shade, edge=edge, solid=solid, middle=middle):
            columns = sorted(round(sign * c + shade.shape[1] / 2) for c in columns)  # noqa: B023
            rows = sorted(round(shade.shape[0] / 2 - (v - middle)) for v in levels)
            place = slice(*rows), slice(*columns)
            if rows[0] == rows[1]:
                return
            shade[place], solid[place], edge[place] = tone, True, False
            edge[rows[0] : rows[1], [columns[0], columns[1] - 1]] = True
            edge[[rows[0], rows[1] - 1], columns[0] : columns[1]] = True

        for i in np.argsort(near):
            columns = low[i, across], high[i, across]
            ends = low[i, up] * cos, high[i, up] * cos
            shown = ends[1] if sin > 0 else ends[0]
            tone = boxes[i][3]
            paint(columns, (shown - near[i] * sin, shown - far[i] * sin), min(1.25 * tone, 0.85))
            paint(columns, [v - near[i] * sin for v in ends], tone)
        random = np.random.default_rng(seed + 1000 * list(FRAMES).index(name))
        shade = np.where(
            solid, np.clip(shade * (1 + 0.08 * cloud(random, shade.shape, 150)), 0, 0.9), 1.0
        )
        strip = np.clip(1.75 * size + 0.5 - ndimage.distance_transform_edt(~edge), 0, 1)
        strip = strip * np.clip(0.5 + 0.25 * cloud(random, shade.shape, 60), 0.15, 0.9)
        shade = np.where(solid, shade * (1 - strip) + 0.95 * strip, 1.0)
        shade = ndimage.gaussian_filter(shade, 1.1 * size)
        out = [int(n / size) for n in shade.shape]
        grid = [
            (np.arange(n) - (n - 1) / 2) * size + (m - 1) / 2
            for n, m in zip(out, shade.shape, strict=True)
        ]
        picture = ndimage.map_coordinates(shade, np.meshgrid(*grid, indexing="ij"), order=1)
        picture = jpeg(np.clip(picture + random.normal(0, 0.01, picture.shape), 0, 1))
        views.append(View(name, picture, size, (0.0, middle)))
    return views


def rounded(plan, rise, size=2.0, seed=0, corner=2.0, glass=None):
    """Top, left and front pictures of a block whose nose curves both ways, with a lamp on it.

    The block is 1200 long, 800 wide and 500 high. The nose falls back by `plan` at the sides and by
    `rise` at the bottom and the top. `corner` 2 gives a sum of both, a large one that of a box.
    `glass` draws a lamp in the side view that ends so far behind the nose, and its brightness.
    Returns also the exact X of the nose at places Y and Z.
    """

    def nose(y, z):
        falls = np.abs(plan * (np.asarray(y) / 400) ** 2), np.abs(rise * (z / 250 - 1) ** 2)
        return 600 - (np.maximum(*falls) if corner > 2 else falls[0] + falls[1])

    def draw_(name, across, up, solid, lines=()):
        columns, rows = (np.arange(-r, r, size) + size / 2 for r in (across, up))
        c, r = np.meshgrid(columns, rows[::-1])
        solid = solid(c, r)
        shade = np.where(solid, 0.55, 1.0)
        inside = ndimage.distance_transform_edt(solid) * size
        shade[solid & (inside < 5)] = 0.2
        if glass and name == "left":
            behind = -c > nose(0, r + 250) - glass[0]
            lamp_ = solid & behind & (abs(r - 90) < 70)
            shade[lamp_ & (inside >= 5)] = glass[1]
            shade[lamp_ & (ndimage.distance_transform_edt(lamp_) * size < 5)] = 0.2
        for low, high in lines:
            box = (c > low[0]) & (c < high[0]) & (r > low[1]) & (r < high[1])
            shade[box ^ ndimage.binary_erosion(box, iterations=2)] = 0.2
        picture = ndimage.gaussian_filter(shade, 0.8)
        picture += np.random.default_rng(seed).normal(0, 0.01, picture.shape)
        middle = (0.0, 0.0) if name == "top" else (0.0, 250.0)
        return View(name, np.clip(picture, 0, 1), size, middle)

    lamp = ((200, 50), (340, 130))  # Y from 200 to 340, Z from 300 to 380.
    return nose, [
        draw_("top", 700, 500, lambda x, y: (abs(y) < 400) & (x > -600) & (x < nose(y, 250))),
        draw_(
            "left", 700, 350, lambda x, z: (abs(z) < 250) & (-x > -600) & (-x < nose(0, z + 250))
        ),
        draw_("front", 500, 350, lambda y, z: (abs(y) < 400) & (abs(z) < 250), [lamp]),
    ]
