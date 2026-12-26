"""Plain pictures of a built vehicle, drawn from the GLB file of the build.

They show the shape, its parts and the lines between surfaces. No Blender is needed. Straight views
have one scale for the whole picture, so they can be compared with a drawing.
"""

from __future__ import annotations

import colorsys
import hashlib
import io
import json
import math
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass

from ves.outline import curve

VIEWS = ("left", "front", "rear", "top", "three_quarter")
WIDTH, HEIGHT, MARGIN = 1200, 800, 60
TOP = 160  # For the words, so that they never cover the car. The scale stays the same with them.
MARK = (225, 85, 0)
LEAST_MARK = 24  # Pixels.
FINER = 2  # Drawn larger and made smaller, for smooth edges.
MAX_TRIANGLES = 400_000
COLOURS = {"frame": (120, 125, 132), "body": (196, 204, 214)}


class Unreadable(ValueError):
    """The file is not a GLB file that VES wrote."""


@dataclass
class Part:
    name: str
    faces: list  # One array (triangles, 3 corners, xyz) in project millimetres for each surface.


def read(data: bytes) -> list[Part]:
    """The parts of a build's GLB file in the project frame: X forward, Y left, Z up, in mm."""
    import numpy as np

    try:
        if data[:4] != b"glTF" or data[16:20] != b"JSON":
            raise Unreadable("Not a GLB file")
        end = 20 + int.from_bytes(data[12:16], "little")
        scene, blob = json.loads(data[20:end]), data[end + 8 :]

        def values(index, kind, width):
            entry = scene["accessors"][index]
            part = scene["bufferViews"][entry["bufferView"]]
            if part.get("byteStride", kind.itemsize * width) != kind.itemsize * width:
                raise Unreadable("Interleaved data")
            start = part.get("byteOffset", 0) + entry.get("byteOffset", 0)
            return np.frombuffer(blob, kind, entry["count"] * width, start).reshape(-1, width)

        found = []
        for node in scene["nodes"]:
            if "mesh" not in node:
                continue
            faces = []
            for piece in scene["meshes"][node["mesh"]]["primitives"]:
                places = values(piece["attributes"]["POSITION"], np.dtype("<f4"), 3)
                size = {5121: "<u1", 5123: "<u2", 5125: "<u4"}
                kind = np.dtype(size[scene["accessors"][piece["indices"]]["componentType"]])
                corners = values(piece["indices"], kind, 1).reshape(-1, 3)
                faces.append(places[corners].astype(float) * 1000)
            found.append(Part(str(node.get("name", "part")), faces))
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise Unreadable(str(error)) from error
    faces = [f for p in found for f in p.faces]
    if sum(map(len, faces)) > MAX_TRIANGLES:
        raise Unreadable("Too many triangles")
    if not all(np.isfinite(f).all() for f in faces):
        raise Unreadable("A place is not a number")
    return found


def axes(view: str):
    """Right, up and towards the viewer, in the project frame."""
    import numpy as np

    if view == "three_quarter":  # From the front left and above.
        turn, down = math.radians(35), math.radians(18)
        near = np.array([math.cos(turn), math.sin(turn), 0]) * math.cos(down)
        near[2] = math.sin(down)
        right = np.cross([0, 0, 1], near)
        right /= np.linalg.norm(right)
        return right, np.cross(near, right), near
    straight = {
        "left": ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
        "front": ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
        "rear": ((0, -1, 0), (0, 0, 1), (-1, 0, 0)),
        "top": ((-1, 0, 0), (0, -1, 0), (0, 0, 1)),
    }
    return tuple(np.array(a, float) for a in straight[view])


@dataclass
class Mark:
    """The place of a concern: a box, or lines of places in the project frame. And words for it."""

    words: str
    box: tuple[float, ...] | None = None  # The low corner, then the high one.
    lines: Sequence[Sequence[tuple[float, float, float]]] = ()


def mark_of(box, outline, view: str) -> Mark:
    """What a picture can show of a concern with this box or with this Outline of the design."""
    if box is not None:
        return Mark("The place is marked in orange.", box=tuple(box))
    if outline is None:
        return Mark("The build gives no place for it, so nothing is marked.")
    home = {"side": "left", "plan": "top"}.get(outline.view, outline.view)
    if view != home:
        return Mark(f"Its line {outline.slug} is drawn in the view {home}. It is not marked here.")
    place = {
        "side": lambda a, b: (a, 0.0, b),
        "plan": lambda a, b: (a, b, 0.0),
    }.get(outline.view, lambda a, b: (0.0, a, b))
    line = curve(outline.points, outline.closed, outline.corners)  # As the build has it.
    lines = [[place(a, b) for a, b in line]]
    if outline.view != "side" and outline.use != "opening":  # Only the left half is drawn.
        lines.append([(x, -y, z) for x, y, z in lines[0]])
    return Mark(f"Its line {outline.slug} is marked in orange.", lines=lines)


def draw(
    parts: list[Part],
    view: str,
    missing: Sequence[str] = (),
    about: str = "",
    mark: Mark | None = None,
    unbuilt: Sequence[str] = (),
) -> bytes:
    """One PNG picture: shaded parts, lines between surfaces, a name for each colour.

    `missing` names the parts that the build could not make. The picture says so.
    `about` is a rule or a concern in words, written below the title, and `mark` its place.
    `unbuilt` names what no build makes yet, such as wheels. The picture says so.
    """
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    right, up, near = axes(view)
    light = near + 0.5 * up - 0.35 * right
    light /= np.linalg.norm(light)
    size = np.array([WIDTH, HEIGHT]) * FINER
    colours = colours_of([p.name for p in parts])
    faces = [(p.name, f) for p in parts for f in p.faces if len(f)]
    if not faces:
        raise Unreadable("The build has no parts to show")
    every = np.concatenate([f.reshape(-1, 3) for _, f in faces])
    flat = np.stack([every @ right, -(every @ up)], 1)
    low, top = flat.min(0), flat.max(0)
    room = size - np.array([2 * MARGIN, TOP + MARGIN]) * FINER
    scale = float((room / np.maximum(top - low, 1)).min())
    shift = np.array([MARGIN, TOP]) * FINER + room / 2 - (low + top) / 2 * scale
    canvas = np.full((size[1], size[0], 3), 255, np.uint8)
    depth = np.full((size[1], size[0]), -np.inf)
    surface = np.zeros((size[1], size[0]), np.int32)
    for number, (name, face) in enumerate(faces, 1):
        normals = np.cross(face[:, 1] - face[:, 0], face[:, 2] - face[:, 0])
        length = np.linalg.norm(normals, axis=1)
        shade = 0.45 + 0.55 * np.abs(normals @ light) / np.maximum(length, 1e-12)
        x = face @ right * scale + shift[0]
        y = -(face @ up) * scale + shift[1]
        z = face @ near
        for i in range(len(face)):
            tone = np.array(colours[name]) * shade[i]
            fill(canvas, depth, surface, x[i], y[i], z[i], tone, number)
    edge = np.zeros(surface.shape, bool)
    edge[1:] |= surface[1:] != surface[:-1]
    edge[:, 1:] |= surface[:, 1:] != surface[:, :-1]
    canvas[edge] = (45, 48, 54)
    picture = Image.fromarray(canvas).resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    pen, font, left = ImageDraw.Draw(picture), ImageFont.load_default(16), 20
    title = view.replace("_", " ")
    if view != "three_quarter":
        title += f", {FINER / scale:.2f} mm per pixel"
    pen.text((left, 14), title, "black", font)
    if missing:
        names = ", ".join(missing)[:100]
        pen.text((left, 38), f"Missing, not built: {names}", (190, 20, 20), font)
    if unbuilt:
        pen.text((left, 62), f"Not built yet: {', '.join(unbuilt)[:100]}", "black", font)
    if about:
        for n, line in enumerate(textwrap.wrap(about, 130, max_lines=2, placeholder=" ...")):
            pen.text((left, 86 + 22 * n), line, "black", font)
    if mark:

        def seen(places):
            flat = np.array(places, float)
            spots = np.stack([flat @ right, -(flat @ up)], 1) * scale + shift
            return spots / FINER

        words = mark.words
        if mark.box:
            low, high = np.array(mark.box[:3], float), np.array(mark.box[3:], float)
            corners = [[(low, high)[n >> k & 1][k] for k in range(3)] for n in range(8)]
            spots = seen(corners)
            half = np.maximum(np.ptp(spots, axis=0), LEAST_MARK) / 2
            centre = (spots.min(0) + spots.max(0)) / 2
            pen.rectangle((*(centre - half), *(centre + half)), outline=MARK, width=3)
            ends = every @ near
            if (low + high) / 2 @ near < (ends.min() + ends.max()) / 2:
                words += " It lies on the side of the car that is turned away here."
        for line in mark.lines:
            pen.line([tuple(spot) for spot in seen(line)], fill=MARK, width=3)
        pen.text((left, 130), words[:130], MARK, font)
    for name, colour in colours.items():
        pen.rectangle((left, HEIGHT - 32, left + 14, HEIGHT - 18), tuple(colour), "black")
        pen.text((left + 20, HEIGHT - 35), name[:40], "black", font)
        left += 40 + int(pen.textlength(name[:40], font))
    file = io.BytesIO()
    picture.save(file, "PNG", optimize=True)
    return file.getvalue()


def colours_of(names: list[str]) -> dict[str, tuple[int, int, int]]:
    """The same for the same names. Of two that are too alike, the later name moves on."""
    found, hues = {}, []
    apart = min(1 / 12, 0.5 / max(len(names), 1))
    for name in sorted(set(names)):
        if name in COLOURS:
            found[name] = COLOURS[name]
            continue
        hue = int.from_bytes(hashlib.sha256(name.encode()).digest()[:4], "big") / 2**32
        for _ in range(200):
            if all(abs((hue - other + 0.5) % 1 - 0.5) >= apart for other in hues):
                break
            hue = (hue + 0.01) % 1
        hues.append(hue)
        found[name] = tuple(round(255 * v) for v in colorsys.hsv_to_rgb(hue, 0.5, 0.86))
    return found


def fill(canvas, depth, surface, x, y, z, tone, number):
    """One triangle, only where nothing nearer is drawn yet."""
    import numpy as np

    area = (x[1] - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (y[1] - y[0])
    left, right = math.ceil(x.min() - 0.5), math.floor(x.max() - 0.5) + 1
    top, bottom = math.ceil(y.min() - 0.5), math.floor(y.max() - 0.5) + 1
    if abs(area) < 1e-9 or left >= right or top >= bottom:
        return
    px, py = np.arange(left, right) + 0.5, np.arange(top, bottom)[:, None] + 0.5
    b = ((px - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (py - y[0])) / area
    c = ((x[1] - x[0]) * (py - y[0]) - (px - x[0]) * (y[1] - y[0])) / area
    here = z[0] + b * (z[1] - z[0]) + c * (z[2] - z[0])
    place = slice(top, bottom), slice(left, right)
    seen = (b >= -1e-9) & (c >= -1e-9) & (b + c <= 1 + 1e-9) & (here > depth[place])
    depth[place][seen] = here[seen]
    surface[place][seen] = number
    canvas[place][seen] = tone
