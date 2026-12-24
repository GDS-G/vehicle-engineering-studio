"""Heights of features that a person or an AI marked roughly in the pictures.

The marks say which edge is meant, the pictures say where it is. A mark whose edge is not clear
stays open; the rough mark itself is never used as a measurement.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from ves.assembly import Contract, Coordinate, Slug, Text

from . import result
from .contours import tidy
from .match import SAME, DepthError, Fitted, fit_views
from .rear import Shift, find_shift
from .result import DepthPoints, Name, Range, Side, Sizes
from .snap import (
    Edges,
    Place,
    Snap,
    pick,
    snap_curve,
    snap_level,
    snap_outline,
    soft_extent,
    warnings,
)
from .tilt import UNSURE, Seen, StatedTilt, Tilt, find_tilt, paper_beyond, toward
from .views import FRAMES, View

Pixels = Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)]
Spot = tuple[Pixels, Pixels]  # Column and row of the picture file.
# Pixels, one standard deviation: a painted edge has no exact place, and views differ by this much.
SOFT = 1.5
OUTLINE = 2.5  # The same for a single point of an outline, which also follows the painted strip.
SHORTEST = 8.0  # Pixels; a shorter line or outline cannot be told from its surroundings.


class MarkLine(Contract):
    """A rough line along the feature in a side or end picture, level unless it is a curve."""

    view: Name
    points: Annotated[list[Spot], Field(min_length=2, max_length=50)]
    curve: bool = False  # Such as the arc that a round rim shows.
    # Which point of a curve gives the height; a number is its column in the picture file.
    level_at: Literal["highest", "lowest"] | Pixels = "highest"
    # Which of the listed edges is meant, if the result lists several.
    pick: Literal["upper", "lower", "paper"] | None = None
    # Between which project coordinates the edge lies, along the direction of view, if it is known.
    # Only needed in a side view that looks slightly down or up.
    depth_mm: Range | None = None

    @model_validator(mode="after")
    def check(self):
        columns = [p[0] for p in self.points]
        if self.depth_mm and self.depth_mm[0] > self.depth_mm[1]:
            raise ValueError("A range runs from the lower to the higher value")
        if not self.curve and self.level_at != "highest":
            raise ValueError("Only a curve has a point that gives the height")
        if self.curve and len(self.points) < 3:
            raise ValueError("A curve has at least three points")
        if not isinstance(self.level_at, str) and not (
            min(columns) <= self.level_at <= max(columns)
        ):
            raise ValueError("The point that gives the height lies on the curve")
        return self

    def level(self, points: np.ndarray) -> float:
        """The row that gives the height, on a line that was found."""
        if not self.curve:
            return float(points[:, 1].mean())
        if self.level_at == "highest":
            column = points[points[:, 1].argmin(), 0]
        elif self.level_at == "lowest":
            column = points[points[:, 1].argmax(), 0]
        else:
            column = np.clip(self.level_at, points[:, 0].min(), points[:, 0].max())
        near = np.argsort(abs(points[:, 0] - column))[:3]
        return float(points[near, 1].mean())


class Mark(Contract):
    """One feature, marked roughly in the top picture and in other pictures."""

    name: Slug
    means: Text  # Which edge is meant, in words, such as "upper rim of the opening, near side".
    side: Side = "inside"  # Whether the lines show the height inside or outside the outline.
    outline: Annotated[list[Spot], Field(max_length=200)] = []
    lines: Annotated[list[MarkLine], Field(max_length=4)] = []
    reach_px: Annotated[float, Field(ge=3, le=60)] = 8.0  # How far off the marks may be.
    mirror: Slug | None = None  # Name of the same feature on the other side of the vehicle.
    source: Text  # Who marked it.

    @model_validator(mode="after")
    def check(self):
        if len({line.view for line in self.lines}) != len(self.lines):
            raise ValueError("A mark has one line for each view")
        if any(line.view == "top" for line in self.lines):
            raise ValueError("The top picture takes an outline, not a level line")
        if self.outline and len(self.outline) < 3:
            raise ValueError("An outline has at least three points")
        for points in (self.outline, *(line.points for line in self.lines)):
            if points and max(np.ptp(points, axis=0)) < SHORTEST:
                raise ValueError(f"The marks of {self.name} are too small")
        for line in self.lines:
            if np.ptp([p[0] for p in line.points]) < SHORTEST:
                raise ValueError("A level line runs across the picture, not up")
        return self


class Station(Contract):
    """A place between the ends of the part whose written coordinate is known, such as an axle.

    Art is often stretched differently in front of, between and behind the axles.
    """

    axis: Literal["x", "y", "z"]
    written_mm: Coordinate
    # Column (or row, for an axis that runs up) of the picture file where each view shows it.
    pixels: Annotated[dict[Name, Pixels], Field(min_length=1)]


def find_marked(
    views: Sequence[View],
    marks: Sequence[Mark],
    sizes: Sizes | None = None,
    agreement_mm: float = 0.0,
    stations: Sequence[Station] = (),
    stated: Sequence[StatedTilt] = (),
) -> tuple[DepthPoints, dict[tuple[str, str], Snap]]:
    """The measured marks, and what was found at each mark (name, view) for the check pictures.

    The marks are given in pixels of the views.
    """
    known, fitted, edges = fit_marked(views, sizes, agreement_mm, stations)
    snaps = snap_marks(marks, fitted, edges)
    known, fitted = straighten(marks, snaps, known, fitted, stated)
    return measure_marks(marks, snaps, known, fitted)


def fit_marked(views, sizes: Sizes | None, agreement_mm: float, stations: Sequence[Station]):
    """What is known before any mark is measured, and the fitted pictures by name."""
    if not (np.isfinite(agreement_mm) and agreement_mm >= 0):
        raise DepthError("The agreement of the pictures is zero or more millimetres")
    sizes = sizes or Sizes()
    first, others = fit_views(views, sizes, soft_extent)
    fitted = {p.view.name: Placed.at(p, stations) for p in (first, *others)}
    unknown = {name for s in stations for name in s.pixels} - set(fitted)
    if unknown:
        raise DepthError(f"A station names a view that is missing: {', '.join(sorted(unknown))}")
    known = DepthPoints(
        sizes=sizes,
        agreement_mm=agreement_mm,
        pictures=[p.data() for p in fitted.values()],
        features=[],
    )
    edges = {
        name: Edges(p.view.picture, p.view.mm_per_pixel)
        for name, p in fitted.items()
        if p.fitted.used
    }
    return known, fitted, edges


def snap_marks(marks: Sequence[Mark], fitted: dict[str, Placed], edges) -> dict:
    """What was found at each mark (name, view)."""
    named = {mark.name: mark for mark in marks}
    if len(named) != len(marks):
        raise DepthError("Each mark needs its own name")
    for mark in marks:
        twin = named.get(mark.mirror) if mark.mirror else None
        if mark.mirror and (twin is None or twin is mark or twin.mirror != mark.name):
            raise DepthError(f"{mark.name} and its mirror must name each other")
        if twin and twin.side != mark.side:
            raise DepthError(f"{mark.name} and its mirror must show the same side")
    snaps: dict[tuple[str, str], Snap] = {}
    for mark in marks:
        for line in mark.lines:
            if line.view not in fitted:
                raise DepthError(
                    f"{mark.name} has a line in the {line.view} view, which is missing"
                )
            inside_picture(mark, line.points, fitted[line.view].view)
            if line.view in edges:
                points = np.array(line.points, float)
                snap = snap_curve if line.curve else snap_level
                found = snap(edges[line.view], points, mark.reach_px)
                snaps[mark.name, line.view] = pick(found, line.pick) if line.pick else found
        if mark.outline:
            inside_picture(mark, mark.outline, fitted["top"].view)
            points = np.array(mark.outline, float)
            snaps[mark.name, "top"] = snap_outline(edges["top"], points, mark.reach_px)
    return snaps


def straighten(marks, snaps, known: DepthPoints, fitted: dict[str, Placed], stated):
    """The same with the tilt of each side view, as far as the marks or a person give it."""
    given = {tilt.view: tilt for tilt in stated}
    if len(given) != len(stated) or not given.keys() <= fitted.keys():
        raise DepthError("A tilt is stated once for a side view that is given")
    tilts = []
    z = known.sizes.z
    if given and z is None:
        raise DepthError("A stated tilt needs the written height of the vehicle")
    y = known.sizes.y or fitted["top"].fitted.size[1]
    end = "front" if "front" in fitted and fitted["front"].fitted.used else None
    for view in ("left", "right"):
        if view not in fitted or not fitted[view].fitted.used or z is None:
            continue
        left_out: set[str] = set()
        tilt = None
        for _ in range(3):
            tilt = compare(view, end, marks, snaps, fitted, z, y, given.get(view), left_out, known)
            if tilt is None or not tilt.corrected:
                break
            placed = fitted | {view: replace(fitted[view], tilt=tilt)}
            wrong = {
                mark.name
                for mark in marks
                for line in mark.lines
                if line.view == view and belongs_far(mark, line, snaps, placed)
            }
            if wrong <= left_out:
                break
            left_out |= wrong
        if tilt is None:
            continue
        fitted = fitted | {view: replace(fitted[view], tilt=tilt)}
        found = tilt.data()
        rest = [n for n in dict.fromkeys(m.name for m in marks) if n in left_out]
        tilts.append(found.model_copy(update={"left_out": found.left_out + rest}))
    shifts = []
    if "rear" in fitted and fitted["rear"].fitted.used and z is not None:
        shift = check_rear(marks, snaps, fitted, z, known)
        fitted = fitted | {"rear": replace(fitted["rear"], tilt=shift)}
        shifts.append(shift.data())
    pictures = [p.data() for p in fitted.values()]
    change = {"tilts": tilts, "shifts": shifts, "pictures": pictures}
    return known.model_copy(update=change), fitted


def check_rear(marks, snaps, fitted: dict[str, Placed], z, known) -> Shift:
    """The rear view against the side views, whose own tilt is corrected, or the front view."""
    seen, picture = [], fitted["rear"]
    for mark in marks:
        lines = {line.view: line for line in mark.lines}
        snap = snaps.get((mark.name, "rear"))
        if "rear" not in lines or snap is None or snap.best is None:
            continue
        place = depth_range(mark, lines["rear"], snaps, fitted)
        for view in ("left", "right", "front"):
            found = snaps.get((mark.name, view)) if view in lines else None
            if place is None or not (found and found.best):
                continue
            if belongs_far(mark, lines[view], snaps, fitted):
                continue
            other = fitted[view]
            near = depth_range(mark, lines[view], snaps, fitted)
            true = height(other, lines[view], found.best)
            lean = 0.0
            if view != "front":  # A side view counts only if it was checked how far it is tilted.
                if other.tilt is None:
                    continue
                value, lean = other.tilt.height(true, *(near or ()))
                if other.tilt.corrected:
                    true = float(value)
                else:
                    lean = np.hypot(value - true, lean)
                if lean > UNSURE:
                    continue
            half = known.agreement_mm / 2
            seen.append(
                Seen(
                    name=mark.name,
                    shown=height(picture, lines["rear"], snap.best),
                    error=float(np.hypot(edge_error(picture, snap.best), half)),
                    low=place[0],
                    high=place[1],
                    along=0.0,
                    true=true,
                    true_error=float(np.linalg.norm([edge_error(other, found.best), lean, half])),
                )
            )
            break
    x = known.sizes.x or fitted["top"].fitted.size[0]
    return find_shift("rear", seen, z, toward("rear", *x))


def compare(view, end, marks, snaps, fitted, z, y, stated, left_out, known) -> Tilt | None:
    """The tilt of a side view, from marks that the end view shows too and from twins."""
    seen, picture = {}, fitted[view]
    for mark in marks:
        line = next((m for m in mark.lines if m.view == view), None)
        snap = snaps.get((mark.name, view))
        if line is None or snap is None or snap.best is None or mark.name in left_out:
            continue
        place = depth_range(mark, line, snaps, fitted)
        if place is None:
            continue
        true = true_error = None
        other = next((m for m in mark.lines if m.view == end), None)
        found = snaps.get((mark.name, end)) if other else None
        if found and found.best:
            true = height(fitted[end], other, found.best)
            true_error = edge_error(fitted[end], found.best)
        across = float(picture.to_mm(snap.best.points)[:, 0].mean())
        seen[mark.name] = Seen(
            name=mark.name,
            shown=height(picture, line, snap.best),
            error=float(np.hypot(edge_error(picture, snap.best), known.agreement_mm / 2)),
            low=place[0],
            high=place[1],
            along=(FRAMES[end][2][1] if end else 1) * across,
            true=true,
            true_error=float(np.hypot(true_error or 0.0, known.agreement_mm / 2)),
        )
    twins = [
        (seen[m.name], seen[m.mirror])
        for m in marks
        if m.mirror and m.name < m.mirror and m.name in seen and m.mirror in seen
    ]
    sides = toward(view, *y)
    return find_tilt(view, list(seen.values()), twins, z, sides, stated)


def depth_range(mark: Mark, line: MarkLine, snaps: dict, fitted: dict) -> tuple | None:
    """Between which places toward the viewer the edge of a line in a side or end view lies."""
    if line.depth_mm:
        return toward(line.view, *line.depth_mm)
    axis, found = FRAMES[line.view][2][0], []
    for name in ("front", "rear", "left", "right", "top"):
        snap = snaps.get((mark.name, name))
        shown = [a for a, _ in FRAMES[name][:2]]
        if snap and snap.best and axis in shown:
            values = fitted[name].to_mm(snap.best.points)[:, shown.index(axis)]
            found.append(toward(line.view, float(values.min()), float(values.max())))
    if not found:
        return None
    low, high = max(f[0] for f in found), min(f[1] for f in found)
    return (low, high) if low <= high else found[0]


def belongs_far(mark: Mark, line: MarkLine, snaps: dict, fitted: dict) -> bool:
    """Whether a mark on the near side was found at an outer edge that shows the far side."""
    tilt, snap = fitted[line.view].tilt, snaps.get((mark.name, line.view))
    if not (
        tilt and tilt.far_side and tilt.corrected and snap and snap.best and snap.best.beside_paper
    ):
        return False
    place = depth_range(mark, line, snaps, fitted)
    picture = fitted[line.view].view.picture
    return bool(
        place and tilt.near_side(*place) and paper_beyond(picture, snap.best.points, tilt.values[2])
    )


def measure_marks(marks: Sequence[Mark], snaps: dict, known: DepthPoints, fitted: dict):
    """The marks in millimetres. Open lines in `snaps` may be settled by their twins."""
    agreement_mm = known.agreement_mm
    marked, features = [], []
    helped = use_twins(marks, snaps, fitted)
    for mark in marks:
        found, feature = measure(mark, snaps, fitted, agreement_mm, helped)
        marked.append(found)
        features += [feature] if feature else []
    marked, features = even_out(marked, features)
    return known.model_copy(update={"features": features, "marks": marked}), snaps


def inside_picture(mark: Mark, points: Sequence[Spot], view: View):
    height, width = view.picture.shape
    if any(not (0 <= c < width and 0 <= r < height) for c, r in points):
        raise DepthError(f"{mark.name} has a point outside the {view.name} view")


@dataclass(frozen=True)
class Placed:
    """A picture with its two axes fitted at the ends of the part and at the stations between."""

    fitted: Fitted
    knots: tuple  # For each picture axis: shown and written coordinates, rising.
    stations: list[result.StationFit]
    # Of a side or rear view, whether or not it is large enough to matter.
    tilt: Tilt | Shift | None = None

    @property
    def view(self) -> View:
        return self.fitted.view

    @staticmethod
    def at(fitted: Fitted, stations: Sequence[Station]) -> Placed:
        knots, shown = [], []
        if not fitted.used:
            return Placed(fitted, (), [])
        view = fitted.view
        for axis, place, size in zip(
            fitted.axes, (view.across, view.upward), fitted.size, strict=True
        ):
            pairs = []
            for station in stations:
                if "xyz".index(station.axis) != axis.number or view.name not in station.pixels:
                    continue
                here = axis.scale * float(place(station.pixels[view.name])) + axis.offset
                pairs.append((here, station.written_mm))
                shown.append(
                    result.StationFit(
                        axis=station.axis, written_mm=station.written_mm, shown_mm=here
                    )
                )
            if pairs:
                pairs = sorted(pairs + [(v, v) for v in axis.move(size)])
                if any(np.diff([p[i] for p in pairs]).min() <= 0 for i in (0, 1)):
                    raise DepthError(
                        f"The stations along {'xyz'[axis.number]} do not rise in the "
                        f"{view.name} view, or lie outside the part"
                    )
            knots.append(np.array(pairs, float).T if pairs else None)
        return Placed(fitted, tuple(knots), shown)

    def to_mm(self, points: np.ndarray) -> np.ndarray:
        """Project coordinates (across, up) of (column, row), fitted to the written sizes."""
        view, placed = self.view, []
        for axis, knots, values in zip(
            self.fitted.axes,
            self.knots,
            (view.across(points[:, 0]), view.upward(points[:, 1])),
            strict=True,
        ):
            values = axis.scale * values + axis.offset
            if knots is not None:
                beyond = values - np.clip(values, knots[0][0], knots[0][-1])
                values = np.interp(values, *knots) + beyond
            placed.append(values)
        return np.column_stack(placed)

    def stretch(self, number: int, places) -> float:
        """How far places along X or Y may be off because the picture was stretched: the worst one.

        An estimate from the ends and the stations. What is uneven between them stays unseen.
        Heights are left out: the tilt explains why a side view is taller than written.
        """
        which = next((i for i, a in enumerate(self.fitted.axes) if a.number == number), None)
        if which is None or number == 2:
            return 0.0
        knots, places = self.knots[which], np.atleast_1d(np.asarray(places, float))
        if knots is None:
            return max(self.fitted.stretch(which, p) for p in places)
        # Stations are safe. The ends are as safe as the whole length fits the written one.
        shown, written = knots
        slopes = np.diff(written) / np.diff(shown)
        doubt = np.zeros(len(written))
        doubt[[0, -1]] = self.fitted.share(which) * np.ptp(written)
        found = []
        for place in places:
            i = int(np.clip(np.searchsorted(written, place) - 1, 0, len(slopes) - 1))
            away = abs(written[i : i + 2] - place) * self.fitted.share(which, float(slopes[i]))
            found.append(float(min(away + doubt[i : i + 2])))
        return max(found)

    def data(self) -> result.Picture:
        found = warnings(self.view, self.fitted.size)
        found += [self.tilt.warning] if self.tilt and self.tilt.likely else []
        return self.fitted.data().model_copy(update={"stations": self.stations, "warnings": found})


def height(picture: Placed, line: MarkLine, place: Place) -> float:
    """As the picture shows it, before any correction for a tilt."""
    row = line.level(place.points)
    return float(picture.to_mm(np.array([[place.points[:, 0].mean(), row]]))[0, 1])


def upright(picture: Placed, shown: float, near: tuple | None) -> tuple[float, float]:
    """The height and its error by the tilt of the picture. `near` as `depth_range` gives it."""
    if not picture.tilt:
        return shown, 0.0
    value, error = picture.tilt.settle(shown, *(near or ()))
    return float(value), float(error)


def edge_error(picture: Placed, place: Place) -> float:
    scale = picture.view.mm_per_pixel * picture.fitted.axes[1].scale
    return float(np.hypot(place.error, SOFT) * scale)


def use_twins(marks: Sequence[Mark], snaps: dict, fitted: dict[str, Placed]) -> set:
    """Settle an open line by its twin, if exactly one pair of their edges has the same height."""
    named, helped = {mark.name: mark for mark in marks}, set()
    for mark in marks:
        for line in mark.lines if mark.mirror else ():
            key, other = (mark.name, line.view), (mark.mirror, line.view)
            twin = next((m for m in named[mark.mirror].lines if m.view == line.view), None)
            if twin is None or key not in snaps or snaps[key].status != "ambiguous":
                continue
            if snaps[other].status == "faint":
                continue
            picture = fitted[line.view]
            near = [
                depth_range(m, n, snaps, fitted)
                for m, n in ((mark, line), (named[mark.mirror], twin))
            ]
            theirs = [snaps[other].best] if snaps[other].best else snaps[other].others
            fitting = [
                (p, q)
                for p in snaps[key].others
                for q in theirs
                if alike(
                    picture,
                    upright(picture, height(picture, line, p), near[0]),
                    upright(picture, height(picture, twin, q), near[1]),
                    p,
                    q,
                )
            ]
            if len(fitting) != 1:
                continue
            for name, chosen in zip((key, other), fitting[0], strict=True):
                if snaps[name].status == "ambiguous":
                    rest = [p for p in snaps[name].others if p is not chosen]
                    snaps[name] = Snap("snapped", chosen, rest)
                    helped.add(name)
    return helped


def alike(picture: Placed, one: tuple, two: tuple, p: Place, q: Place) -> bool:
    """Whether two heights with their tilt errors differ by no more than those and the edges."""
    errors = edge_error(picture, p), edge_error(picture, q), one[1], two[1]
    return abs(one[0] - two[0]) <= float(np.linalg.norm(errors))


def even_out(marked: list, features: list) -> tuple[list, list]:
    """Twins get one height, or stay open if they differ by more than their edge errors."""
    named, settled = {m.name: m for m in marked}, {}
    for one in marked:
        two = named.get(one.mirror)
        if two is None:
            settled[one.name] = one
            continue
        pairs = [
            (a, b)
            for a in one.lines
            for b in two.lines
            if a.view == b.view and a.z_mm is not None and b.z_mm is not None
        ]
        if not pairs and None not in (one.z_mm, two.z_mm):
            pairs = [(one, two)]
        change = {}
        if pairs:
            # A line that was chosen because it agrees with its twin does not confirm it.
            chosen = [{getattr(m, "chosen_by", None) for m in pair} for pair in pairs]
            free = [p for p, by in zip(pairs, chosen, strict=True) if "mirror" not in by]
            if free:
                change["mirror_difference_mm"] = max(abs(a.z_mm - b.z_mm) for a, b in free)
        if None not in (one.z_mm, two.z_mm):
            change["z_mm"] = (one.z_mm + two.z_mm) / 2
        if one.open in (None, "unmeasured") and any(
            abs(a.z_mm - b.z_mm)
            > np.linalg.norm(
                [m.edge_error_mm or 0 for m in (a, b)] + [tilt_error(m) for m in (a, b)]
            )
            for a, b in pairs
        ):
            change |= {"z_mm": None, "edge_error_mm": None, "error_mm": None, "open": "uneven"}
        settled[one.name] = one.model_copy(update=change)
    kept = []
    for feature in features:
        z = settled[feature.id].z_mm
        if z is not None:
            level = feature.levels[0].model_copy(update={"z_mm": z})
            twin = settled[feature.id].mirror
            kept.append(feature.model_copy(update={"levels": [level], "pair": twin}))
    return list(settled.values()), kept


def shown_places(mark: Mark, snaps: dict, fitted: dict[str, Placed]):
    """The view and its ranges for each picture that shows the mark, the top one first.

    The top picture measures the ends at the outline. The ends of a line are only marked roughly.
    """
    lines = {line.view: line for line in mark.lines}
    for view in ("top", *lines):
        snap = snaps.get((mark.name, view))
        if snap is None or snap.best is None:
            continue
        placed = fitted[view].to_mm(snap.best.points)
        yield (
            view,
            {
                axis: (float(values.min()), float(values.max()))
                for (axis, _), values in zip(FRAMES[view][:2], placed.T, strict=True)
            },
        )
    for view, line in lines.items():
        if line.depth_mm:
            yield None, {FRAMES[view][2][0]: line.depth_mm}


def lying(mark: Mark, snaps: dict, fitted: dict[str, Placed], agreement_mm: float) -> dict:
    """Where the mark lies along and across the vehicle, which view shows it, and how well."""
    data = {}
    for axis, name in enumerate("xy"):
        for view, places in shown_places(mark, snaps, fitted):
            if axis not in places:
                continue
            data[name] = places[axis]
            if view:
                picture = fitted[view]
                pixels = OUTLINE if view == "top" else mark.reach_px
                own = pixels * picture.view.mm_per_pixel
                lean = picture.stretch(axis, places[axis])
                data[f"{name}_view"] = view
                data[f"{name}_error_mm"] = float(np.linalg.norm([own, agreement_mm, lean]))
            break
    return data


def tilt_error(found) -> float:
    lines = found.lines if isinstance(found, result.Marked) else [found]
    return max((line.tilt_error_mm or 0.0 for line in lines), default=0.0)


def measure(mark: Mark, snaps: dict, fitted: dict[str, Placed], agreement_mm: float, helped: set):
    """One mark in millimetres, and the feature for the generators if all of it is clear."""
    top, outline = snaps.get((mark.name, "top")), []
    ends = None
    if top and top.best:
        placed = fitted["top"].to_mm(top.best.points)
        ends = placed.min(axis=0), placed.max(axis=0)
        outline = tidy(top.best.points, fitted["top"].to_mm)
    lines, seen, beside = [], [], False
    for line in mark.lines:
        picture = fitted[line.view]
        snap = snaps.get((mark.name, line.view))
        if snap is None:  # The picture does not fit the sizes.
            lines.append(
                result.MarkedLine(
                    view=line.view, status="missing", chosen_by=None, z_mm=None,
                    edge_error_mm=None, error_mm=None, support=0,
                    beside_paper=False, others_mm=[],
                )
            )  # fmt: skip
            continue
        scale = picture.view.mm_per_pixel * picture.fitted.axes[1].scale
        near = depth_range(mark, line, snaps, fitted)
        others = [upright(picture, height(picture, line, p), near)[0] for p in snap.others]
        z = exact = error = by = shown = lean = None
        far = belongs_far(mark, line, snaps, fitted)
        if snap.best and not far:
            placed = picture.to_mm(snap.best.points)
            shown = height(picture, line, snap.best)
            z, lean = upright(picture, shown, near)
            exact = edge_error(picture, snap.best)
            error = float(np.linalg.norm([exact, agreement_mm, lean]))
            if not lean:
                shown = lean = None
            by = "mirror" if (mark.name, line.view) in helped else "pick" if line.pick else "edge"
            seen.append(
                result.Candidate(
                    view=line.view, z_mm=z, error_mm=error, shared_axis_difference_mm=None
                )
            )
            if ends is not None:
                axis, slack = picture.fitted.axes[0].number, mark.reach_px * scale + agreement_mm
                middle = placed[:, 0].mean()
                beside |= not ends[0][axis] - slack <= middle <= ends[1][axis] + slack
        support = (
            snap.best.support if snap.best else max((p.support for p in snap.others), default=0)
        )
        lines.append(
            result.MarkedLine(
                view=line.view, status=snap.status, chosen_by=by, z_mm=z,
                edge_error_mm=exact, error_mm=error,
                support=min(support, 1), others_mm=others,
                beside_paper=bool(snap.best and snap.best.beside_paper),
                shown_mm=shown, tilt_error_mm=lean, far_side=far,
                depth_mm=toward(line.view, *near) if near and lean else None,
            )
        )  # fmt: skip
    level, reason = None, "unmeasured"
    if seen:
        # A rear view may show heights a little off, so it does not count beside the front view.
        front = any(c.view == "front" for c in seen)
        count = [c for c in seen if not (front and c.view == "rear")]
        weight = np.array([c.error_mm**-2 for c in count])
        z = float(np.average([c.z_mm for c in count], weights=weight))
        error = min(c.error_mm for c in count)  # More views do not average such errors out.
        reason = "misplaced" if beside else None
        if any(
            abs(a.z_mm - b.z_mm) > SAME * float(np.hypot(a.error_mm, b.error_mm))
            for a in seen
            for b in seen
        ):
            reason = "conflict"
        if reason is None:
            level = result.Level(
                side=mark.side, z_mm=z, error_mm=error,
                edge_error_mm=min(m.edge_error_mm for m in lines if m.z_mm is not None),
                basis="marked", confidence=None,
                seen_in=seen, source=mark.source,
            )  # fmt: skip
    found = result.Marked(
        **lying(mark, snaps, fitted, agreement_mm),
        name=mark.name,
        means=mark.means,
        side=mark.side,
        source=mark.source,
        outline=top.status if top else "missing",
        outline_support=min(top.best.support, 1) if top and top.best else 0,
        outline_others_mm=[d * fitted["top"].view.mm_per_pixel for d in top.apart] if top else [],
        lines=lines,
        z_mm=level.z_mm if level else None,
        edge_error_mm=level.edge_error_mm if level else None,
        error_mm=level.error_mm if level else None,
        mirror=mark.mirror,
        mirror_difference_mm=None,
        open=reason,
    )
    if not (level and outline):
        return found, None
    feature = result.Feature(
        id=mark.name,
        kind="marked",
        x=(float(ends[0][0]), float(ends[1][0])),
        y=(float(ends[0][1]), float(ends[1][1])),
        error_mm=max(found.x_error_mm, found.y_error_mm),
        outline=outline,
        level_line=True,
        levels=[level],
        open=[],
    )
    return found, feature
