"""Heights of features that a person or an AI marked roughly in the pictures.

The marks say which edge is meant, the pictures say where it is. A mark whose edge is not clear
stays open; the rough mark itself is never used as a measurement.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from ves.assembly import Contract, Coordinate, Slug, Text

from . import result
from .contours import tidy
from .match import SAME, DepthError, Fitted, fit_views
from .result import DepthPoints, Name, Side, Sizes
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
from .views import View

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

    @model_validator(mode="after")
    def check(self):
        columns = [p[0] for p in self.points]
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
) -> tuple[DepthPoints, dict[tuple[str, str], Snap]]:
    """The measured marks, and what was found at each mark (name, view) for the check pictures.

    The marks are given in pixels of the views.
    """
    return measure_marks(marks, *fit_marked(views, sizes, agreement_mm, stations))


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
    edges = {name: Edges(p.view.picture) for name, p in fitted.items() if p.fitted.used}
    return known, fitted, edges


def measure_marks(marks: Sequence[Mark], known: DepthPoints, fitted: dict[str, Placed], edges):
    agreement_mm = known.agreement_mm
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
    marked, features = [], []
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

    def data(self) -> result.Picture:
        found = warnings(self.view, self.fitted.size)
        return self.fitted.data().model_copy(update={"stations": self.stations, "warnings": found})


def height(picture: Placed, line: MarkLine, place: Place) -> float:
    row = line.level(place.points)
    return float(picture.to_mm(np.array([[place.points[:, 0].mean(), row]]))[0, 1])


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
            theirs = [snaps[other].best] if snaps[other].best else snaps[other].others
            fitting = [
                (p, q)
                for p in snaps[key].others
                for q in theirs
                if abs(height(picture, line, p) - height(picture, twin, q))
                <= np.hypot(edge_error(picture, p), edge_error(picture, q))
            ]
            if len(fitting) != 1:
                continue
            for name, chosen in zip((key, other), fitting[0], strict=True):
                if snaps[name].status == "ambiguous":
                    rest = [p for p in snaps[name].others if p is not chosen]
                    snaps[name] = Snap("snapped", chosen, rest)
                    helped.add(name)
    return helped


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
            abs(a.z_mm - b.z_mm) > np.hypot(a.edge_error_mm, b.edge_error_mm) for a, b in pairs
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
        others = [height(picture, line, place) for place in snap.others]
        z = exact = error = by = None
        if snap.best:
            placed = picture.to_mm(snap.best.points)
            z, exact = height(picture, line, snap.best), edge_error(picture, snap.best)
            error = float(np.hypot(exact, agreement_mm))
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
            )
        )  # fmt: skip
    level, reason = None, "unmeasured"
    if seen:
        weight = np.array([c.error_mm**-2 for c in seen])
        z = float(np.average([c.z_mm for c in seen], weights=weight))
        error = min(c.error_mm for c in seen)  # More views do not average such errors out.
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
    scale = fitted["top"].view.mm_per_pixel
    feature = result.Feature(
        id=mark.name,
        kind="marked",
        x=(float(ends[0][0]), float(ends[1][0])),
        y=(float(ends[0][1]), float(ends[1][1])),
        error_mm=float(np.hypot(OUTLINE * scale, agreement_mm)),
        outline=outline,
        level_line=True,
        levels=[level],
        open=[],
    )
    return found, feature
