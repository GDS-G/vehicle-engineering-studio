"""Seams between panels: one line in the middle of the drawn seam, and its drawn width.

The drawn width is not the gap of the real part. A person or a written value gives that one.
"""

from __future__ import annotations

from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from ves.assembly import Contract, Slug, Text

from . import result
from .contours import tidy
from .guided import SHORTEST, SOFT, Placed, Spot, inside_picture
from .match import DepthError
from .result import Name, Range
from .snap import Edges
from .steps import lifted, straightened, swerves
from .strips import trace
from .views import FRAMES

THINNEST = 3.5  # Pixels; a blurred line looks nearly this wide, however thin it is.
TRUE = 0.3  # Pixels that leaving out points of an open line may move it.


class SeamMark(Contract):
    """The rough course of one seam."""

    name: Slug
    means: Text
    view: Name
    points: Annotated[list[Spot], Field(min_length=2, max_length=200)]
    closed: bool = False
    shade: Literal["dark", "bright"] = "dark"  # Against both its sides.
    # Between which project coordinates it lies along the direction of view, if that is known.
    depth_mm: Range | None = None
    reach_px: Annotated[float, Field(ge=3, le=60)] = 6.0
    source: Text

    @model_validator(mode="after")
    def check(self):
        if max(np.ptp(self.points, axis=0)) < SHORTEST:
            raise ValueError(f"The marks of {self.name} are too small")
        if self.closed and len(self.points) < 3:
            raise ValueError("A closed seam needs three points")
        if self.depth_mm and self.depth_mm[0] > self.depth_mm[1]:
            raise ValueError("A range runs from the lower to the higher value")
        return self


def find_seams(marks, fitted: dict[str, Placed], edges: dict[str, Edges], agreement_mm: float):
    """The measured seams, and for the check pictures: view, mark, whether closed, snap, text."""
    found, shown = [], []
    for mark in marks:
        if mark.view not in fitted:
            raise DepthError(f"{mark.name} has a line in the {mark.view} view, which is missing")
        inside_picture(mark, mark.points, fitted[mark.view].view)
        strip = None
        if mark.view in edges:
            points = np.array(mark.points, float)
            strip = trace(edges[mark.view], points, mark.closed, mark.reach_px, mark.shade)
        snap = strip.snap if strip else None
        text = f"{mark.name}: {mark.means}"
        shown.append((mark.view, mark.points, mark.closed, snap, text))
        found.append(measured(mark, strip, fitted[mark.view], agreement_mm))
    return found, shown


def measured(mark: SeamMark, strip, picture: Placed, agreement_mm: float) -> result.Seam:
    axes = [axis for axis, _ in FRAMES[mark.view][:2]]
    scale = picture.view.mm_per_pixel * max(axis.scale for axis in picture.fitted.axes)
    snap = strip.snap if strip else None
    data = dict(
        name=mark.name, means=mark.means, source=mark.source, view=mark.view,
        plane="".join("xyz"[a] for a in axes), closed=mark.closed, depth_mm=mark.depth_mm,
        status=snap.status if snap else "missing", line=[], width_mm=None, width_range_mm=None,
        width_at_most=False, edge_error_mm=None, error_mm=None, support=0, hidden=[],
        others_mm=[], swerves=[],
    )  # fmt: skip
    if not (snap and snap.best):
        return result.Seam(**data)

    def place(points):
        return lifted(mark, picture, [], points)[0]

    points, lean, _ = lifted(mark, picture, [], snap.best.points)
    wide = float(np.median(strip.widths))
    exact = float(np.hypot(snap.best.error, SOFT) * scale)
    line = tidy(snap.best.points, place) if mark.closed else straightened(points, TRUE * scale)
    return result.Seam(
        **data
        | dict(
            line=line,
            width_mm=wide * scale,
            width_range_mm=tuple((np.percentile(strip.widths, [5, 95]) * scale).tolist()),
            width_at_most=wide < THINNEST,
            tilt_error_mm=lean,
            stretch_mm=max(
                picture.stretch(a, [points[:, i].min(), points[:, i].max()])
                for i, a in enumerate(axes)
            ),
            edge_error_mm=exact,
            error_mm=float(np.linalg.norm([exact, agreement_mm, lean or 0])),
            support=min(snap.best.support, 1),
            hidden=[[tuple(p) for p in place(ends).tolist()] for ends in strip.hidden],
            others_mm=[d * scale for d in snap.apart],
            swerves=swerves(snap.best, place, scale),
            short_ends=[
                result.ShortEnd(at=place(at[None])[0].tolist(), missing_mm=gone * scale)
                for at, gone in strip.short
            ],
        )
    )
