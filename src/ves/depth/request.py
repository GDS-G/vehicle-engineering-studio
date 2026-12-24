"""Read the pictures that a request names, and write what they give (ves.depth.request.v1)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from ves.assembly import Contract, Coordinate, Text

from .check import draw_checks, draw_grids
from .guided import Mark, Station
from .marked import find_all
from .match import DepthError, find_points
from .result import Concern, Decision, DepthPoints, Name, Size, Sizes, Suggestion
from .ridges import Light, RidgeMark
from .seams import SeamMark
from .steps import StepMark
from .tilt import StatedTilt
from .views import FRAMES, View, grey

Pixel = Annotated[int, Field(ge=0, le=100_000)]
LARGEST_PICTURE = 60_000_000  # Pixels of the part that is used.


class PictureFile(Contract):
    view: Name
    file: Text  # Relative to the request.
    mm_per_pixel: Size
    # Left, top, right and bottom pixel of this view, if the file shows more than this view.
    box: tuple[Pixel, Pixel, Pixel, Pixel] | None = None
    # Project coordinates of the middle of the picture or box. It counts only on an axis without a
    # written size.
    centre_mm: tuple[Coordinate, Coordinate] = (0.0, 0.0)


class Request(Contract):
    format: Literal["ves.depth.request.v1"] = "ves.depth.request.v1"
    purpose: Literal["synthetic_test", "private"] = "private"
    pictures: Annotated[list[PictureFile], Field(min_length=1, max_length=5)]
    sizes: Sizes = Sizes()
    agreement_mm: Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)] = 0.0
    decisions: Annotated[list[Decision], Field(max_length=2000)] = []
    # With marks, only these are measured. Without them, all closed lines are searched for.
    marks: Annotated[list[Mark], Field(max_length=500)] = []
    # Steps in side and end pictures, such as door frames and sills, and outlines in the top one.
    steps: Annotated[list[StepMark], Field(max_length=200)] = []
    # Ridges and pressed beads, and where the light comes from in the pictures that show them.
    ridges: Annotated[list[RidgeMark], Field(max_length=300)] = []
    lights: Annotated[list[Light], Field(max_length=5)] = []
    seams: Annotated[list[SeamMark], Field(max_length=300)] = []  # Between panels.
    stations: Annotated[list[Station], Field(max_length=50)] = []  # For all of these.
    # Side views that look slightly down or up. Marks that the front or rear view shows too give the
    # tilt without this; a stated one counts beside them.
    tilts: Annotated[list[StatedTilt], Field(max_length=2)] = []

    @model_validator(mode="after")
    def check(self):
        marked = self.marks or self.steps or self.ridges or self.seams
        if self.stations and not marked:
            raise ValueError("Stations are used with marks only")
        if self.tilts and not marked:
            raise ValueError("Tilts are used with marks only")
        if marked and self.decisions:
            raise ValueError("Decisions belong to the search for lines, not to marks")
        return self


def read_picture(entry: PictureFile, folder: Path) -> tuple[View, str]:
    """The view and the SHA-256 of its file."""
    try:
        from PIL import Image
    except ImportError as error:
        raise DepthError("Reading pictures needs Pillow: uv sync --locked --extra cad") from error
    path = folder / entry.file
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with Image.open(path) as image:
            box = entry.box or (0, 0, *image.size)
            if not (box[0] < box[2] <= image.width and box[1] < box[3] <= image.height):
                raise DepthError(f"The box of the {entry.view} view does not lie in its picture")
            if (box[2] - box[0]) * (box[3] - box[1]) > LARGEST_PICTURE:
                raise DepthError(f"The {entry.view} view has too many pixels")
            part = image.crop(box).convert("RGBA")
    except (OSError, Image.DecompressionBombError) as error:
        raise DepthError(f"The picture of the {entry.view} view cannot be read") from error
    paper = Image.new("RGBA", part.size, "white")  # Under transparent places.
    colours = np.asarray(Image.alpha_composite(paper, part).convert("RGB"), float) / 255
    try:
        return View(entry.view, grey(colours), entry.mm_per_pixel, entry.centre_mm), digest
    except ValueError as error:
        raise DepthError(f"The {entry.view} view cannot be used: {error}") from error


def check_output(request: Request, output: Path):
    """Shapes of real vehicles must never reach a repository by accident."""
    if output.exists():
        raise DepthError(f"{output.name} already exists; use a new path")
    if request.purpose == "synthetic_test":
        return
    if any((folder / ".git").exists() for folder in output.resolve().parents):
        raise DepthError("Output from private pictures must stay outside any Git checkout")


def moved(name: str, pictures: list[PictureFile]):
    """The corner of each view's box, and how to count points from there."""
    corner = {p.view: p.box[:2] if p.box else (0, 0) for p in pictures}

    def shift(points, view):
        left, top = corner.get(view, (0, 0))
        if any(c < left or r < top for c, r in points):
            raise DepthError(f"{name} has a point outside the {view} view")
        return [(c - left, r - top) for c, r in points]

    return corner, shift


def step_in_view(step: StepMark, pictures: list[PictureFile]) -> StepMark:
    """The same step, counted from the corner of each view's box."""
    corner, shift = moved(step.name, pictures)
    depths = []
    for line in step.depths:
        change = {"points": shift(line.points, line.view)}
        if line.only:
            left = corner.get(step.view, (0, 0))[0]
            if line.only[0] < left:
                raise DepthError(f"{step.name} has columns outside the {step.view} view")
            change["only"] = tuple(c - left for c in line.only)
        depths.append(line.model_copy(update=change))
    ends = [e.model_copy(update={"points": shift(e.points, e.view)}) for e in step.ends]
    outline = shift(step.outline, step.view)
    return step.model_copy(update={"outline": outline, "depths": depths, "ends": ends})


def line_in_view(line, pictures: list[PictureFile]):
    """The same ridge or seam, counted from the corner of its view's box."""
    _, shift = moved(line.name, pictures)
    return line.model_copy(update={"points": shift(line.points, line.view)})


def in_file(concerns: list[Concern], pictures: list[PictureFile]) -> list[Concern]:
    """The same places, counted in the pixels of the files."""
    corner = {p.view: p.box[:2] if p.box else (0, 0) for p in pictures}
    return [
        c.model_copy(update={"box": tuple(v + corner[c.view][i % 2] for i, v in enumerate(c.box))})
        for c in concerns
    ]


def suggested_in_file(suggestions: list[Suggestion], pictures: list[PictureFile]):
    corner = {p.view: p.box[:2] if p.box else (0, 0) for p in pictures}
    return [
        s.model_copy(
            update={"points": [(c + corner[s.view][0], r + corner[s.view][1]) for c, r in s.points]}
        )
        for s in suggestions
    ]


def in_view(mark: Mark, pictures: list[PictureFile]) -> Mark:
    """The same mark, counted from the corner of each view's box instead of the file's."""
    corner, shift = moved(mark.name, pictures)
    lines = []
    for line in mark.lines:
        change = {"points": shift(line.points, line.view)}
        if not isinstance(line.level_at, str):
            change["level_at"] = line.level_at - corner.get(line.view, (0, 0))[0]
        lines.append(line.model_copy(update=change))
    return mark.model_copy(update={"outline": shift(mark.outline, "top"), "lines": lines})


def station_in_view(station: Station, pictures: list[PictureFile]) -> Station:
    """The same station, counted from the corner of each view's box."""
    corner = {p.view: p.box[:2] if p.box else (0, 0) for p in pictures}
    pixels = {}
    for view, value in station.pixels.items():
        upward = "xyz"[FRAMES[view][1][0]] == station.axis
        if not upward and "xyz"[FRAMES[view][0][0]] != station.axis:
            raise DepthError(f"The {view} view does not show {station.axis}")
        pixels[view] = value - corner.get(view, (0, 0))[upward]
        if pixels[view] < 0:
            raise DepthError(f"A station lies outside the {view} view")
    return station.model_copy(update={"pixels": pixels})


def run_grids(path: Path, output: Path) -> list[str]:
    """Write enlarged parts of each picture with a grid in the pixels of its file."""
    request = Request.model_validate_json(path.read_bytes())
    check_output(request, output)
    images = {}
    for entry in request.pictures:
        view, _ = read_picture(entry, path.parent)
        images |= draw_grids(view, entry.box[:2] if entry.box else (0, 0))
    output.mkdir(parents=True)
    for name, image in images.items():
        image.save(output / f"{name}.png")
    return list(images)


def run(path: Path, output: Path) -> DepthPoints:
    """Write `depth.json`, and `source.json` with the request and the digest of each picture.

    For marks it also writes `check-<view>.png`: the marks and what was found, on the picture.
    """
    request = Request.model_validate_json(path.read_bytes())
    check_output(request, output)
    read = [read_picture(entry, path.parent) for entry in request.pictures]
    views = [view for view, _ in read]
    checks = {}
    if request.marks or request.steps or request.ridges or request.seams:
        marks = [in_view(mark, request.pictures) for mark in request.marks]
        stations = [station_in_view(s, request.pictures) for s in request.stations]
        steps = [step_in_view(step, request.pictures) for step in request.steps]
        ridges = [line_in_view(ridge, request.pictures) for ridge in request.ridges]
        found, snaps, shown = find_all(
            views,
            marks,
            steps,
            request.sizes,
            request.agreement_mm,
            stations,
            request.tilts,
            ridges,
            request.lights,
            [line_in_view(seam, request.pictures) for seam in request.seams],
        )
        proposed = found.suggestions
        checks = {view.name: draw_checks(view, marks, snaps, shown, proposed) for view in views}
        change = {
            "concerns": in_file(found.concerns, request.pictures),
            "suggestions": suggested_in_file(proposed, request.pictures),
        }
        found = found.model_copy(update=change)
    else:
        found = find_points(views, request.sizes, request.decisions, request.agreement_mm)
    source = {
        "request": request.model_dump(mode="json"),
        "sha256": {view.name: digest for view, digest in read},
    }
    output.mkdir(parents=True)
    for name, data in (("depth", found.model_dump(mode="json")), ("source", source)):
        text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
        (output / f"{name}.json").write_text(text, "utf-8", newline="\n")
    for name, image in checks.items():
        image.save(output / f"check-{name}.png")
    return found
