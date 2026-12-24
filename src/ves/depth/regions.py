"""Faces of a line drawing: the areas that its dark lines and its background enclose."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .views import View

THRESHOLDS = (0.5, 0.35, 0.25, 0.17)  # Share of the darkest line's strength.
SMALLEST = 12  # Pixels in a face.


@dataclass(frozen=True)
class Face:
    """One enclosed area. Ranges are project coordinates of the middle of its border line."""

    index: int
    mask: np.ndarray  # Within `box`.
    box: tuple[slice, slice]
    across: tuple[float, float]
    upward: tuple[float, float]
    top_edge: tuple[float, float]  # Range across, along the highest straight edge.
    bottom_edge: tuple[float, float]
    background: bool

    def full(self, shape) -> np.ndarray:
        mask = np.zeros(shape, bool)
        mask[self.box] = self.mask
        return mask


def lines(picture: np.ndarray) -> np.ndarray:
    """How much darker each pixel is than both sides of it, as a share of their brightness.

    The share, not the difference, lets a line on a dark flank count as much as one in the light.
    """
    soft = ndimage.gaussian_filter(picture, 0.6)
    around = ndimage.grey_closing(soft, size=(7, 7))
    return (around - soft) / np.maximum(around, 0.1)


def noise_level(picture: np.ndarray) -> float:
    """Noise from pixel to pixel; lines and edges hardly count in the median."""
    kernel = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]])
    return float(np.median(abs(ndimage.convolve(picture, kernel))) / 0.6745 / 6)


def outline(picture: np.ndarray, noise: float) -> tuple[np.ndarray, np.ndarray]:
    """The first pixels of the part next to the paper around it, and a wider band with the line.

    Beside a dark flank the outer line hardly stands out, but the end of the paper does.
    """
    soft = ndimage.gaussian_filter(picture, 0.6)
    rim = np.concatenate([soft[0], soft[-1], soft[:, 0], soft[:, -1]])
    labels, _ = ndimage.label(abs(soft - np.median(rim)) < max(0.04, 4 * noise))
    ends = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    paper = ndimage.binary_opening(np.isin(labels, ends[ends > 0]), np.ones((3, 3)), border_value=1)
    square = np.ones((3, 3))
    band = [ndimage.binary_dilation(paper, square, iterations=n) & ~paper for n in (2, 5)]
    return band[0], band[1]


def outermost(picture: np.ndarray, points: np.ndarray, across: bool, way: int) -> bool:
    """Whether nothing but paper lies between a line and the border of the picture.

    `across` looks along the rows, otherwise along the columns; `way` is the direction there. A
    white field within the part has at least its outer line farther out.
    """
    soft = ndimage.gaussian_filter(picture, 1.0)
    paper = np.median(np.concatenate([soft[0], soft[-1], soft[:, 0], soft[:, -1]]))
    drawn = paper - soft > max(0.12, 6 * noise_level(soft))
    places = np.round(points).astype(int)
    if not across:
        drawn, places = drawn.T, places[:, ::-1]
    blocked = []
    for place, row in places:
        if 0 <= row < len(drawn):
            beyond = drawn[row, place + 4 :] if way > 0 else drawn[row, : max(place - 3, 0)]
            blocked.append(beyond.any())
    return bool(blocked) and float(np.mean(blocked)) < 0.2  # A speck of dust does not count.


def crest(profile: np.ndarray) -> float:
    """Place of the darkest point of a short profile, between pixels."""
    i = int(np.argmax(profile))
    if 0 < i < len(profile) - 1:
        a, b, c = profile[i - 1 : i + 2]
        if a - 2 * b + c < 0:
            return i + 0.5 * (a - c) / (a - 2 * b + c)
    return float(i)


def border(dark, mask, box, axis, end) -> float:
    """Row (axis 0) or column (axis 1) of the line at one end of a face, between pixels."""
    along = mask if axis == 0 else mask.T
    here = dark if axis == 0 else dark.T
    offset, side = box[axis].start, box[1 - axis].start
    k = 0 if end < 0 else along.shape[0] - 1
    where = np.flatnonzero(along[k]) + side
    where = where[len(where) // 4 : max(len(where) - len(where) // 4, 1)]
    start = offset + k
    steps = start + end * np.arange(0, 5)
    steps = steps[(steps >= 0) & (steps < here.shape[0])]
    if len(steps) < 2:
        return float(start)
    return start + end * crest(here[np.ix_(steps, where)].mean(axis=1))


def edge_range(dark, mask, box, end) -> tuple[float, float]:
    """Columns between which the highest (-1) or lowest (1) edge of a face runs."""
    rows, columns = mask.shape
    level = 0 if end < 0 else rows - 1
    reach = np.where(mask, np.arange(rows)[:, None], -1)
    if end < 0:
        reach = np.where(mask, np.arange(rows)[:, None], rows + 9).min(axis=0)
        near = reach <= level + 1
    else:
        near = reach.max(axis=0) >= level - 1
    found = np.flatnonzero(near)
    left, right = found[0], found[-1]
    row = box[0].start + level
    result = []
    for column, step in ((left, -1), (right, 1)):
        place = box[1].start + column + step * np.arange(0, 5)
        place = place[(place >= 0) & (place < dark.shape[1])]
        rows_here = row - end * np.arange(1, 3)
        rows_here = rows_here[(rows_here >= 0) & (rows_here < dark.shape[0])]
        profile = dark[np.ix_(rows_here, place)].mean(axis=0)
        result.append(place[0] + step * crest(profile))
    return result[0], result[1]


def paper_like(values: np.ndarray, paper: float) -> bool:
    return bool(np.median(values) > paper - 0.03)


def find_faces(view: View) -> tuple[list[Face], np.ndarray]:
    """All faces of a picture and its line strength.

    A weak line is lost at a high threshold, and noise closes faces at a low one. So the faces of
    several thresholds are kept, without repeats.
    """
    dark = lines(view.picture)
    strongest = float(np.percentile(dark, 99.5))
    typical = max(float(np.median(view.picture)), 0.1)
    noise = noise_level(ndimage.gaussian_filter(view.picture, 0.6))
    floor = 4 * noise / typical
    ends, rim = outline(view.picture, noise)
    paper = float(np.percentile(view.picture, 99))
    faces: list[Face] = []
    known: dict[tuple[int, ...], list[tuple]] = {}
    for share in THRESHOLDS:
        level = max(share * strongest, floor)
        labels, count = ndimage.label((dark < level) & ~ends)
        sizes = np.bincount(labels.ravel())
        for i, box in enumerate(ndimage.find_objects(labels), start=1):
            if sizes[i] < SMALLEST:
                continue
            mask = labels[box] == i
            if not (mask & ~rim[box]).any() and not paper_like(view.picture[box][mask], paper):
                continue  # What the outer line leaves between itself and the paper.
            place = (box[0].start, box[0].stop, box[1].start, box[1].stop)
            key = tuple(round(v / 4) for v in place)
            if any(
                max(abs(a - b) for a, b in zip(place, other, strict=True)) <= 2
                and abs(sizes[i] - size) <= 0.1 * size
                for other, size in known.get(key, [])
            ):
                continue
            rows = [border(dark, mask, box, 0, end) for end in (-1, 1)]
            columns = [border(dark, mask, box, 1, end) for end in (-1, 1)]
            touches = (
                place[0] == 0
                or place[2] == 0
                or place[1] == dark.shape[0]
                or place[3] == dark.shape[1]
            )
            inner = view.picture[box][mask]
            up = sorted(float(view.upward(r)) for r in rows)
            wide = sorted(float(view.across(c)) for c in columns)
            top = sorted(float(view.across(c)) for c in edge_range(dark, mask, box, -1))
            bottom = sorted(float(view.across(c)) for c in edge_range(dark, mask, box, 1))
            faces.append(
                Face(
                    len(faces), mask, box, tuple(wide), tuple(up), tuple(top), tuple(bottom),
                    bool(touches or paper_like(inner, paper)),
                )
            )  # fmt: skip
            for shift in np.ndindex(3, 3, 3, 3):
                near = tuple(k + s - 1 for k, s in zip(key, shift, strict=True))
                known.setdefault(near, []).append((place, sizes[i]))
    return faces, dark
