"""Pictures that show the marks and what was found, for a person or an AI to correct the marks."""

from __future__ import annotations

import numpy as np

from .views import View

ROUGH, FOUND, UNCLEAR, OTHER = (255, 150, 0), (0, 190, 60), (225, 0, 60), (0, 110, 255)
LARGER = 2


def draw_checks(view: View, marks, snaps: dict):
    """Orange: the mark. Green: the edge that was found. Red: edges that fit about equally.
    Blue: other edges within reach of the mark, which may be the one that is meant.

    "beside white" warns that the edge may be another one, seen through an opening.
    """
    from PIL import Image, ImageDraw

    grey = (view.picture * 255).round().astype(np.uint8)
    image = Image.fromarray(grey).convert("RGB")
    image = image.resize((image.width * LARGER, image.height * LARGER), Image.Resampling.BICUBIC)
    pen = ImageDraw.Draw(image)

    def line(points, colour, closed, width):
        points = np.asarray(points, float)
        points = np.vstack([points, points[:1]]) if closed else points
        placed = [tuple(p) for p in ((points + 0.5) * LARGER).tolist()]
        pen.line(placed, fill=colour, width=width)

    for mark in marks:
        rough = (
            mark.outline
            if view.name == "top"
            else next((m.points for m in mark.lines if m.view == view.name), None)
        )
        if not rough:
            continue
        closed = view.name == "top"
        line(rough, ROUGH, closed, 1)
        snap = snaps.get((mark.name, view.name))
        for place in snap.others if snap else ():
            line(place.points, OTHER if snap.best else UNCLEAR, closed, 1)
        if snap and snap.best:
            line(snap.best.points, FOUND, closed, 2)
        column, row = min(rough, key=lambda p: p[0] + p[1])
        status = "" if snap and snap.best else f" ({snap.status if snap else 'missing'})"
        if snap and snap.best and snap.best.beside_paper:
            status = " (beside white)"
        if snap and snap.best and snap.others:
            status += " (another edge near)"
        pen.text(
            (column * LARGER + 6, row * LARGER + 4),
            f"{mark.name}{status}: {mark.means}".encode("latin-1", "replace").decode("latin-1"),
            fill=(0, 0, 0),
            stroke_width=2,
            stroke_fill=(255, 255, 255),
        )
    return image
