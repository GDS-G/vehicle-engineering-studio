"""Compares traced lines with a render in the ves.view.v1 format, in millimetres."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image, UnidentifiedImageError
from scipy import ndimage

from ves.references.combine import coordinates, to_vehicle
from ves.references.sheet import VIEWS
from ves.references.trace import Traced, normals

SEARCH_MM = 60.0  # A line with no edge this near counts as missing there.
LIMIT_MM = 5.0
MOST_MISSING = 0.05
FAR_MM = 10.0  # Every place further off is listed, and fails if the accuracy cannot explain it.
LONGEST_MISSING_MM = 30.0
CONTROL_MM = 10.0
MOST_PIXELS = 16_000_000
FORMATS = ("PNG", "JPEG", "WEBP", "TIFF")  # No reader that is not needed sees the file.


@dataclass(frozen=True)
class Render:
    view: str
    mm_per_pixel: float
    origin_px: tuple[float, float]
    edges: np.ndarray
    mask: np.ndarray
    values: dict[str, int]

    def to_pixels(self, mm: np.ndarray) -> np.ndarray:
        return np.asarray(self.origin_px) + mm / self.mm_per_pixel


def load_grey(path: Path, sha256: str) -> np.ndarray:
    """The image as it was when the sheet or render was written; transparent counts as white."""
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"{path.name} has changed since it was recorded")
    try:
        opened = Image.open(path, formats=FORMATS)
    except UnidentifiedImageError:
        raise ValueError(f"{path.name} is not a picture in one of {', '.join(FORMATS)}") from None
    with opened as image:
        if image.width * image.height > MOST_PIXELS:
            raise ValueError(f"{path.name} has more than {MOST_PIXELS} pixels")
        if image.mode.startswith("I"):  # 16 bits per pixel, which convert() would cut off.
            values = np.asarray(image)
            if values.min() < 0 or values.max() > 65535:
                raise ValueError(f"{path.name} has more than 16 bits per pixel")
            return np.round(values / 257).astype(np.uint8)
        if image.mode == "F":
            raise ValueError(f"{path.name} does not hold whole grey values")
        image = image.convert("RGBA")
        paper = Image.new("RGBA", image.size, "white")
        return np.asarray(Image.alpha_composite(paper, image).convert("L"))


def load_render(path: Path) -> Render:
    data = json.loads(path.read_text("utf-8"))
    if data.get("schema_version") != "ves.view.v1":
        raise ValueError("Not a ves.view.v1 file")
    if (data["right"], data["down"]) != tuple(map(list, VIEWS[data["view"]])):
        raise ValueError("The render does not face the way its view name says")
    images = {}
    for kind in ("edges", "mask"):
        entry = data["images"][kind]
        if Path(entry["file"]).name != entry["file"]:
            raise ValueError("Render images must lie beside their JSON file")
        images[kind] = load_grey(path.parent / entry["file"], entry["sha256"])
        if images[kind].shape != (data["height_px"], data["width_px"]):
            raise ValueError(f"The {kind} image has another size than its JSON file says")
    return Render(
        view=data["view"],
        mm_per_pixel=data["mm_per_pixel"],
        origin_px=tuple(data["origin_px"]),
        values=data["edge_values"],
        **images,
    )


def offsets(line: Traced, render: Render) -> np.ndarray:
    """Signed distance from each traced point to the nearest edge of its kind, square to the line.

    NaN where there is none. Looking square to the line keeps edges that merely cross it out.
    """
    drawn = (render.edges == render.values[line.kind]).astype(float)
    step = render.mm_per_pixel / 2
    count = int(SEARCH_MM / step)
    away = np.arange(-count, count + 1) * step
    points = line.mm[:, None] + away[None, :, None] * normals(line.mm)[:, None]
    pixels = render.to_pixels(points)
    hit = ndimage.map_coordinates(
        drawn, [pixels[..., 1] - 0.5, pixels[..., 0] - 0.5], order=1, mode="constant"
    )
    found = hit >= 0.3
    nearest = np.where(found, np.abs(away), np.inf)
    least = nearest.min(1, keepdims=True)
    # Take the middle of the edge, which is about one pixel wide.
    close = found & (nearest <= least + render.mm_per_pixel)
    with np.errstate(invalid="ignore"):
        middle = (away * close).sum(1) / close.sum(1)
    return np.where(np.isfinite(least[:, 0]), middle, np.nan)


def _runs(bad: np.ndarray, closed: bool = False) -> list[np.ndarray]:
    """Indices of each unbroken stretch of bad points."""
    at = np.flatnonzero(bad)
    if not len(at):
        return []
    runs = np.split(at, np.flatnonzero(np.diff(at) > 1) + 1)
    if closed and len(runs) > 1 and runs[0][0] == 0 and runs[-1][-1] == len(bad) - 1:
        runs[0] = np.concatenate([runs.pop(), runs[0]])
    return runs


def _length(line: Traced, run: np.ndarray) -> float:
    steps = np.linalg.norm(np.diff(line.mm, axis=0), axis=1)
    return float(len(run) * np.median(steps))


def _places(line: Traced, view: str, off: np.ndarray, closed: bool = False) -> list[dict]:
    """Every stretch of the line further off than FAR_MM. NaN: no edge near enough to measure."""
    shown = coordinates(view, line)
    places = []
    for run in _runs(~(off <= FAR_MM), closed):
        at_end = not closed and (run[0] == 0 or run[-1] == len(off) - 1)
        if at_end and np.isnan(off[run]).all() and _length(line, run) <= line.accuracy_mm:
            continue  # The mark at the end lies that little past the end of the render's line.
        gone = run[np.isnan(off[run])]
        worst = gone[len(gone) // 2] if len(gone) else run[off[run].argmax()]
        places.append(
            {
                "at": {axis: round(float(v[worst]), 1) for axis, v in shown.items()},
                "off_mm": None if len(gone) else round(float(off[worst]), 1),
                "length_mm": round(_length(line, run), 1),
            }
        )
    return places


def measure(line: Traced, render: Render) -> dict:
    found = offsets(line, render)
    seen = np.abs(found[np.isfinite(found)])
    missing = 1 - len(seen) / len(found)
    limit = LIMIT_MM + line.accuracy_mm
    result = {
        "line": line.name,
        "view": render.view,
        "kind": line.kind,
        "missing": round(float(missing), 3),
        "limit_mm": round(limit, 2),
        "accuracy_mm": line.accuracy_mm,
    }
    if not len(seen):
        nothing = {"median_mm": None, "p95_mm": None, "largest_mm": None}
        return {**result, "result": "fail", **nothing, "far": _places(line, render.view, found)}
    p95 = float(np.percentile(seen, 95))
    gap = max((_length(line, run) for run in _runs(np.isnan(found))), default=0.0)
    good = (
        p95 <= limit
        and missing <= MOST_MISSING
        and gap <= LONGEST_MISSING_MM
        and seen.max() <= FAR_MM + line.accuracy_mm
    )
    return {
        **result,
        "result": "pass" if good else "fail",
        "median_mm": round(float(np.median(seen)), 2),
        "p95_mm": round(p95, 2),
        "largest_mm": round(float(seen.max()), 2),
        "far": _places(line, render.view, np.abs(found)),
    }


def moved(line: Traced, by: float) -> Traced:
    return replace(line, mm=line.mm + by * normals(line.mm))


def control(line: Traced, render: Render) -> dict:
    """The same line moved sideways must be measured as moved, and must fail."""
    by = CONTROL_MM + line.accuracy_mm
    before, after = offsets(line, render), offsets(moved(line, by), render)
    change = after - before
    change = change[np.isfinite(change)]
    seen = -float(np.median(change)) if len(change) else None
    good = (
        seen is not None
        and abs(seen - by) <= 2
        and measure(moved(line, by), render)["result"] == "fail"
    )
    return {
        "line": line.name,
        "view": render.view,
        "control": f"moved by {by:.1f} mm",
        "seen_mm": None if seen is None else round(seen, 2),
        "result": "pass" if good else "fail",
    }


def outline(line: Traced, render: Render) -> dict:
    """Compares the closed outline both ways, so extra and missing shape both show."""
    solid = render.mask > 127
    rim = solid & ~ndimage.binary_erosion(solid)
    traced = np.ones_like(solid)
    pixels = render.to_pixels(line.mm)
    dense = np.concatenate(
        [
            np.linspace(a, b, 1 + int(np.linalg.norm(b - a) * 2), endpoint=False)
            for a, b in zip(pixels, np.roll(pixels, -1, axis=0), strict=True)
        ]
    )
    column, row = np.floor(dense).astype(int).T
    inside = (row >= 0) & (column >= 0) & (row < solid.shape[0]) & (column < solid.shape[1])
    traced[row[inside], column[inside]] = False
    if not rim.any() or not inside.any():
        raise ValueError("The outline and the render do not lie in the same place")
    away = ndimage.distance_transform_edt(~rim)
    to_rim = away[row[inside], column[inside]]
    from_trace = np.where(rim, ndimage.distance_transform_edt(traced), 0)
    to_trace = from_trace[rim]
    limit = LIMIT_MM + line.accuracy_mm
    result = {"line": line.name, "view": render.view, "limit_mm": round(limit, 2)}
    for name, values in (("drawing_to_render", to_rim), ("render_to_drawing", to_trace)):
        mm = values * render.mm_per_pixel
        result[name] = {
            "median_mm": round(float(np.median(mm)), 2),
            "p95_mm": round(float(np.percentile(mm, 95)), 2),
            "largest_mm": round(float(mm.max()), 2),
        }
    both = [result[k] for k in ("drawing_to_render", "render_to_drawing")]
    good = (
        max(r["p95_mm"] for r in both) <= limit
        and max(r["largest_mm"] for r in both) <= FAR_MM + line.accuracy_mm
        and inside.all()
    )
    both[0]["far"] = _outline_places(line, away, render)
    both[1]["far"] = _rim_places(from_trace * render.mm_per_pixel, render)
    return {**result, "result": "pass" if good else "fail"}


def _outline_places(line: Traced, away: np.ndarray, render: Render) -> list[dict]:
    column, row = np.floor(render.to_pixels(line.mm)).astype(int).T
    inside = (row >= 0) & (column >= 0) & (row < away.shape[0]) & (column < away.shape[1])
    off = np.full(len(line.mm), np.nan)  # Outside the picture nothing can be measured.
    off[inside] = away[row[inside], column[inside]] * render.mm_per_pixel
    return _places(line, render.view, off, closed=True)


def _rim_places(off: np.ndarray, render: Render) -> list[dict]:
    """The same for the edge of the render, where the drawing has no line."""
    stretches, _ = ndimage.label(off > FAR_MM, structure=np.ones((3, 3)))
    places = []
    for i, box in enumerate(ndimage.find_objects(stretches), 1):
        values = np.where(stretches[box] == i, off[box], 0)
        row, column = np.unravel_index(values.argmax(), values.shape)
        pixel = np.array([[box[1].start + column + 0.5, box[0].start + row + 0.5]])
        mm = (pixel - np.asarray(render.origin_px)) * render.mm_per_pixel
        places.append(
            {
                "at": {
                    axis: round(float(v[0]), 1) for axis, v in to_vehicle(render.view, mm).items()
                },
                "off_mm": round(float(values.max()), 1),
                "length_mm": round(float((values > 0).sum()) * render.mm_per_pixel, 1),
            }
        )
    return places
