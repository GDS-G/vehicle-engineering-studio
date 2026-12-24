"""Pictures that show the marks and what was found, for a person or an AI to correct the marks."""

from __future__ import annotations

import numpy as np

from .views import View

ROUGH, FOUND, UNCLEAR, OTHER = (255, 150, 0), (0, 190, 60), (225, 0, 60), (0, 110, 255)
PROPOSED = (190, 0, 220)
LARGER = 2
AWAY = 60  # Pixels of the check picture that a label may move away.
PART, MAGNIFIED = 300, 4  # Size of an enlarged part in pixels of the file, and how much larger.


def draw_checks(view: View, marks, snaps: dict, steps=(), suggestions=()):
    """Orange: the mark. Green: the edge that was found. Red: edges that fit about equally.
    Blue: other edges within reach of the mark, which may be the one that is meant.
    Violet: suggestions, edges that may show a mark of another picture. They were not used.

    "beside white" warns that the edge may be another one, seen through an opening.
    """
    from PIL import Image, ImageDraw

    grey = (view.picture * 255).round().astype(np.uint8)
    image = Image.fromarray(grey).convert("RGB")
    image = image.resize((image.width * LARGER, image.height * LARGER), Image.Resampling.BICUBIC)
    pen = ImageDraw.Draw(image)
    covered = Image.new("L", image.size)  # Where a line or a label is already.
    cover, labels = ImageDraw.Draw(covered), []

    def line(points, colour, closed, width):
        points = np.asarray(points, float)
        points = np.vstack([points, points[:1]]) if closed else points
        placed = [tuple(p) for p in ((points + 0.5) * LARGER).tolist()]
        pen.line(placed, fill=colour, width=width)
        cover.line(placed, fill=1, width=width)

    lines = [s[1:] for s in steps if s[0] == view.name]  # Mark, whether closed, snap and text.
    for mark in marks:
        rough = (
            mark.outline
            if view.name == "top"
            else next((m.points for m in mark.lines if m.view == view.name), None)
        )
        if rough:
            snap = snaps.get((mark.name, view.name))
            lines.append((rough, view.name == "top", snap, f"{mark.name}: {mark.means}"))
    for rough, closed, snap, text in lines:
        line(rough, ROUGH, closed, 1)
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
        text = text.replace(":", f"{status}:", 1).encode("latin-1", "replace").decode("latin-1")
        labels.append((column * LARGER + 6, row * LARGER + 4, text, (0, 0, 0)))
    counts: dict[str, int] = {}
    for one in (s for s in suggestions if s.view == view.name):
        counts[one.name] = counts.get(one.name, 0) + 1
        line(one.points, PROPOSED, False, 2)
        column, row = one.points[1]
        text = f"{one.name} {counts[one.name]}?"
        labels.append((column * LARGER + 6, row * LARGER - 5, text, PROPOSED))
    for x, y, text, colour in labels:  # Last, because a label must not hide a line.
        box = free_box(np.asarray(covered), pen.textbbox((x, y), text, stroke_width=2))
        at = x + box[0], y + box[1]
        pen.text(at, text, fill=colour, stroke_width=2, stroke_fill=(255, 255, 255))
        cover.rectangle(pen.textbbox(at, text, stroke_width=2), fill=1)
    return image


def free_box(covered: np.ndarray, box) -> tuple[int, int]:
    """By how much to move a label so that it hides nothing: the least way, or the least hidden."""
    left, top, right, bottom = (int(v) for v in (*np.floor(box[:2]), *np.ceil(box[2:])))
    height, width = covered.shape
    found, farthest = [], (AWAY + right - left) // 4 * 4
    for down in range(-AWAY, AWAY + 1, 4):
        for along in range(-farthest, AWAY + 1, 4):  # Both ranges hold 0, where it is now.
            x, y = left + along, top + down
            inside = x >= 0 and y >= 0 and x + right - left < width and y + bottom - top < height
            if inside or not (along or down):
                part = covered[max(y, 0) : y + bottom - top + 1, max(x, 0) : x + right - left + 1]
                found.append((int(part.sum()), np.hypot(along, down), along, down))
    return min(found)[2:]


def draw_grids(view: View, corner: tuple[int, int]) -> dict:
    """Enlarged parts of a picture, named by view, column and row, for exact marking.

    A line every 10 pixels, a stronger one with its number every 50, counted as in the file.
    """
    from PIL import Image, ImageDraw

    grey = Image.fromarray((view.picture * 255).round().astype(np.uint8)).convert("RGB")
    images = {}
    for top in range(0, grey.height, PART - 20):  # The parts overlap a little.
        for left in range(0, grey.width, PART - 20):
            if (left and grey.width - left <= 20) or (top and grey.height - top <= 20):
                continue
            box = left, top, min(left + PART, grey.width), min(top + PART, grey.height)
            size = (box[2] - left) * MAGNIFIED, (box[3] - top) * MAGNIFIED
            image = grey.crop(box).resize(size, Image.Resampling.BICUBIC)
            lines = Image.new("RGBA", size)
            pen, labels = ImageDraw.Draw(lines), []
            for axis, start in ((0, left + corner[0]), (1, top + corner[1])):
                for value in range(-(-start // 10) * 10, start + size[axis] // MAGNIFIED, 10):
                    place = (value - start + 0.5) * MAGNIFIED
                    strong = value % 50 == 0
                    ends = [(place, 0), (place, size[1])]
                    if axis:
                        ends = [(0, place), (size[0], place)]
                    pen.line(ends, fill=(0, 90, 255, 150 if strong else 55), width=1)
                    if strong:
                        labels.append((place + 3, 2) if axis == 0 else (2, place + 1))
                        labels[-1] = (labels[-1], str(value))
            for place, text in labels:
                pen.text(place, text, fill=(200, 0, 0, 255), stroke_width=2, stroke_fill="white")
            image.paste(lines, (0, 0), lines)
            name = f"grid-{view.name}-{left + corner[0]:04d}-{top + corner[1]:04d}"
            images[name] = image
    return images
