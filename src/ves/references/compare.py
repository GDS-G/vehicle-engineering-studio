"""Compares traced lines with a render in the ves.view.v1 format, in millimetres."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from ves.references.sheet import VIEWS
from ves.references.trace import Traced, normals

SEARCH_MM = 60.0  # A line with no edge this near counts as missing there.
LIMIT_MM = 5.0
MOST_MISSING = 0.05
CONTROL_MM = 10.0
MOST_PIXELS = 16_000_000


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
    with Image.open(path) as image:
        if image.width * image.height > MOST_PIXELS:
            raise ValueError(f"{path.name} has more than {MOST_PIXELS} pixels")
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
        return {**result, "result": "fail", "median_mm": None, "p95_mm": None, "largest_mm": None}
    p95 = float(np.percentile(seen, 95))
    return {
        **result,
        "result": "pass" if p95 <= limit and missing <= MOST_MISSING else "fail",
        "median_mm": round(float(np.median(seen)), 2),
        "p95_mm": round(p95, 2),
        "largest_mm": round(float(seen.max()), 2),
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
    to_rim = ndimage.distance_transform_edt(~rim)[row[inside], column[inside]]
    to_trace = ndimage.distance_transform_edt(traced)[rim]
    limit = LIMIT_MM + line.accuracy_mm
    result = {"line": line.name, "view": render.view, "limit_mm": round(limit, 2)}
    for name, values in (("drawing_to_render", to_rim), ("render_to_drawing", to_trace)):
        mm = values * render.mm_per_pixel
        result[name] = {
            "median_mm": round(float(np.median(mm)), 2),
            "p95_mm": round(float(np.percentile(mm, 95)), 2),
            "largest_mm": round(float(mm.max()), 2),
        }
    worst = max(result[k]["p95_mm"] for k in ("drawing_to_render", "render_to_drawing"))
    good = worst <= limit and inside.all()
    return {**result, "result": "pass" if good else "fail"}
