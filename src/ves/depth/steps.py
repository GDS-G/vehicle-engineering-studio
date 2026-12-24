"""Steps in side, end and top views, such as door frames, sills, rockers and hoods.

The side picture shows the outline of a step, but not how deep it is. The depth comes from a picture
that shows the surface beside the step as an edge, such as the front view for a sill. Where none
does, the depth stays unknown and is listed so.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator
from scipy import ndimage, spatial

from ves.assembly import Contract, Slug, Text

from . import result
from .contours import tidy
from .curved import across_panel, edge_places, join
from .guided import (
    OUTLINE,
    SHORTEST,
    SOFT,
    Pixels,
    Placed,
    Spot,
    inside_picture,
)
from .match import SAME, DepthError
from .plan import EndLine, ends_of
from .regions import outermost
from .result import Name, Range, StepSide
from .smooth import steady_ring
from .snap import (
    APART,
    Edges,
    Place,
    Snap,
    pick,
    resample,
    snap_curve,
    snap_level,
    snap_outline,
    steady,
)
from .tilt import paper_beyond, toward
from .views import FRAMES

SAMPLES = 9  # Most points of a depth profile.
STEEP = 2.0  # Change of depth over height from which the view hardly shows how deep a line lies.


class DepthLine(Contract):
    """A rough line where another picture shows one surface beside the step as an edge."""

    side: StepSide
    view: Name
    # Two points for a straight line that hardly leans, more for a leaning or bent one.
    points: Annotated[list[Spot], Field(min_length=2, max_length=50)]
    pick: Literal["upper", "lower", "left", "right", "paper"] | None = None
    # First and last column of the step's own view for which this depth holds. Without it the depth
    # holds for every point of the outline at the same height (or place along the vehicle).
    only: tuple[Pixels, Pixels] | None = None
    # Between which project coordinates this edge lies along the direction of view, if it is known.
    # Only needed in a side or rear view that looks slightly down or up.
    depth_mm: Range | None = None
    # A line of an end view across an outline of the top view: along its front or its rear edge.
    # Elsewhere on the panel `depth_mm` says where, as X. One of the two is needed there.
    at: Literal["ahead", "behind"] | None = None

    @model_validator(mode="after")
    def check(self):
        if self.depth_mm and self.depth_mm[0] > self.depth_mm[1]:
            raise ValueError("A range runs from the lower to the higher value")
        if self.only and self.only[0] >= self.only[1]:
            raise ValueError("The columns run from the lower to the higher one")
        if max(np.ptp(self.points, axis=0)) < SHORTEST:
            raise ValueError("The line of a depth is too small")
        return self


class StepMark(Contract):
    """One line of a step, marked roughly in a side or end picture, or an outline in the top one."""

    name: Slug
    means: Text  # Such as "outer edge of the frame around the front door".
    view: Name
    outline: Annotated[list[Spot], Field(min_length=2, max_length=200)]
    closed: bool = True  # False for a line that does not return, such as the top of a rocker.
    # at_mark: a closed outline keeps to the edge that runs nearest to the mark, however faint it
    # is and however strong another one beside it. Then the mark has to lie well on it.
    edge: Literal["strongest", "at_mark"] = "strongest"
    # Which of the edges that the result lists an open line means.
    pick: Literal["upper", "lower", "left", "right", "paper"] | None = None
    depths: Annotated[list[DepthLine], Field(max_length=8)] = []
    # Only in the top view, which is a guide: where other pictures show how far the outline reaches.
    ends: Annotated[list[EndLine], Field(max_length=4)] = []
    within: Slug | None = None  # The step whose outline lies around this one.
    # Between which project coordinates the line lies along the direction of view, if it is known
    # and `depths` do not say it. Only needed in a side view that looks slightly down or up.
    depth_mm: Range | None = None
    reach_px: Annotated[float, Field(ge=3, le=60)] = 8.0  # How far off the marks may be.
    source: Text  # Who marked it.

    @model_validator(mode="after")
    def check(self):
        width, height = np.ptp(self.outline, axis=0)
        if max(width, height) < SHORTEST:
            raise ValueError(f"The marks of {self.name} are too small")
        if self.closed and len(self.outline) < 3:
            raise ValueError("A closed outline has at least three points")
        if self.view == "top" and not self.closed:
            raise ValueError("An open line in the top view is a seam or a ridge, not a step")
        if self.ends and self.view != "top":
            raise ValueError("Ends are for outlines in the top view")
        if len({end.side for end in self.ends}) != len(self.ends):
            raise ValueError("Each end of an outline is marked once")
        if fault := next((f for end in self.ends if (f := end.fault())), None):
            raise ValueError(fault)
        for line in self.depths:
            across = self.view == "top" and line.view in ("front", "rear")
            if across and (line.at is None) == (line.depth_mm is None):
                raise ValueError(
                    "Say where a line across the outline lies: `at` ahead or behind, or `depth_mm`"
                )
            if line.at and not across:
                raise ValueError("`at` is for lines of an end view across a top outline")
        if self.pick and self.closed:
            raise ValueError("Only an open line can pick between edges")
        if self.edge == "at_mark" and not self.closed:
            raise ValueError("An open line says with `pick` which edge it means")
        if self.pick not in (None, "paper", *(("left", "right") if self.upright() else UP)):
            raise ValueError("Pick left or right for an upright line, upper or lower otherwise")
        if any(line.side not in self.sides() for line in self.depths):
            raise ValueError(f"The sides of {self.name} are {' and '.join(self.sides())}")
        if self.depth_mm and self.depth_mm[0] > self.depth_mm[1]:
            raise ValueError("A range runs from the lower to the higher value")
        if self.within == self.name:
            raise ValueError("A step does not lie within itself")
        for line in self.depths:
            shown = FRAMES[line.view]
            depth = FRAMES[self.view][2][0]
            if shown[2][0] == depth:
                raise ValueError(f"The {line.view} view does not show the depth of {self.name}")
            upright = shown[0][0] == depth
            if np.ptp(line.points, axis=0)[int(upright)] < SHORTEST:
                raise ValueError(
                    f"In the {line.view} view a depth of {self.name} is a line that runs "
                    f"{'up' if upright else 'across'}"
                )
            if line.pick not in (None, "paper", *(("left", "right") if upright else UP)):
                raise ValueError("Pick left or right for an upright line, upper or lower otherwise")
        return self

    def upright(self) -> bool:
        width, height = np.ptp(self.outline, axis=0)
        return not self.closed and bool(height > width)

    def sides(self) -> tuple[StepSide, StepSide]:
        if self.closed:
            return "inside", "outside"
        if not self.upright():
            return "above", "below"
        return ("ahead", "behind") if self.view in ("left", "right") else ("left", "right")


UP = ("upper", "lower")


def snap_open(edges: Edges, points: np.ndarray, reach: float, upright: bool, wanted) -> Snap:
    """An open line that runs across the picture, or up it. Upright lines are found lying down."""
    if upright:
        points = points[:, ::-1]
        wanted = {"left": "upper", "right": "lower"}.get(wanted, wanted)
    snap = (snap_level if len(points) == 2 else snap_curve)(edges, points, reach)
    if wanted:
        snap = pick(snap, wanted)
    if len(points) > 2 and snap.best and not snap.best.beside_paper:  # Paper leads nothing astray.
        snap = replace(snap, best=steady(edges, snap.best))
    ends = points[:, 0].min(), points[:, 0].max()

    def turned(place):
        line = place.points
        if len(points) == 2:  # Measured without its ends; a straight line runs on to them.
            rise = np.polynomial.Polynomial.fit(*line.T, 1)
            whole = np.arange(ends[0], ends[1] + 0.5)
            line = np.column_stack([whole, rise(whole)])
        if not upright:
            return replace(place, points=line)
        swerves = tuple(
            replace(s, ends=s.ends[:, ::-1], farthest=s.farthest[::-1]) for s in place.swerves
        )
        return replace(place, points=line[:, ::-1], swerves=swerves)

    return Snap(
        snap.status,
        turned(snap.best) if snap.best else None,
        [turned(p) for p in snap.others],
        snap.apart,
    )


def find_steps(
    steps: Sequence[StepMark],
    fitted: dict[str, Placed],
    edges: dict[str, Edges],
    agreement_mm: float,
) -> tuple[list[result.Step], list[tuple]]:
    """The measured steps, and for the check pictures: view, mark, whether closed, snap and text."""
    named = {step.name: step for step in steps}
    if len(named) != len(steps):
        raise DepthError("Each step needs its own name")
    lying: dict[str, Edges] = {}  # Of the pictures turned on their side.
    found: dict[str, result.Step] = {}
    rings, shown = {}, []
    for step in steps:
        if step.within and (
            step.within not in named
            or named[step.within].view != step.view
            or not (step.closed and named[step.within].closed)
        ):
            raise DepthError(f"{step.name} lies within {step.within}, which is no such outline")
        for view in (step.view, *(line.view for line in (*step.depths, *step.ends))):
            if view not in fitted:
                raise DepthError(f"{step.name} has a line in the {view} view, which is missing")

        def snapped(view, points, snap_closed, upright=False, wanted=None, step=step):
            inside_picture(step, points, fitted[view].view)
            if view not in edges:
                return None
            points = np.array(points, float)
            if snap_closed:
                snap = snap_outline(edges[view], points, step.reach_px)
                at_mark = step.edge == "at_mark"
                if at_mark and snap.status == "ambiguous":
                    near = min(snap.others, key=lambda p: usual_gap(p.points, points))
                    rest = [p for p in snap.others if p is not near]
                    snap = Snap(
                        "snapped", near, rest, [usual_gap(p.points, near.points) for p in rest]
                    )
                if snap.best:
                    best = steady_ring(edges[view], snap.best, points, at_mark)
                    snap = replace(snap, best=best)
                return snap
            if upright and view not in lying:
                seen = fitted[view].view
                lying[view] = Edges(seen.picture.T, seen.mm_per_pixel)
            source = lying[view] if upright else edges[view]
            return snap_open(source, points, step.reach_px, upright, wanted)

        line = snapped(step.view, step.outline, step.closed, step.upright(), step.pick)
        shown.append((step.view, step.outline, step.closed, line, f"{step.name}: {step.means}"))
        lines, placed, ends = [], fitted, []
        for end in step.ends:
            ends.append((end, snapped(end.view, end.points, False, True, end.pick)))
            text = f"{step.name}, {end.side} end: {step.means}"
            shown.append((end.view, end.points, False, ends[-1][1], text))
        if ends:
            ends, top = ends_of(ends, line, fitted, agreement_mm)
            placed = fitted | {"top": top}
        for depth in step.depths:
            upright = FRAMES[depth.view][0][0] == FRAMES[step.view][2][0]
            snap = snapped(depth.view, depth.points, False, upright, depth.pick)
            text = f"{step.name}, {depth.side}: {step.means}"
            shown.append((depth.view, depth.points, False, snap, text))
            lines.append((depth, snap))
        picture, surfaces = placed[step.view], []
        ring = picture.to_mm(line.best.points) if line and line.best else None
        for _ in range(3 if picture.tilt and picture.tilt.corrected else 1):
            # The depth depends on the height of the outline, and in a tilted view also the reverse.
            both = [surface(step, *pair, placed, ring, agreement_mm) for pair in lines]
            surfaces, clear = [s for s, _ in both], [c for _, c in both]
            if ring is not None:
                ring = lifted(step, picture, surfaces, line.best.points)[0]
        rings[step.name] = ring
        surfaces = ranked(surfaces, clear) if lines else []
        found[step.name] = measured(step, line, placed, surfaces, agreement_mm).model_copy(
            update={"ends": ends}
        )
    for step in steps:
        inner, outer = rings[step.name], rings.get(step.within)
        if inner is None or outer is None:
            continue
        gap = np.hypot(*(inner[:, None] - outer[None]).transpose(2, 0, 1)).min()
        change = {"within_gap_mm": float(gap)}
        picture = fitted[step.view]
        same = APART * picture.view.mm_per_pixel * min(a.scale for a in picture.fitted.axes)
        if gap < same or not contains(outer, inner):  # Or both were found at the same edge.
            change |= {"open": "crosses", "within_gap_mm": None}
        found[step.name] = found[step.name].model_copy(update=change)
    return list(found.values()), shown


def lifted(step: StepMark, picture: Placed, surfaces, points: np.ndarray):
    """Pixels in mm, with heights corrected for the tilt of the view, and what error that leaves.

    There is no error if nothing tells of one. Last, whether the step may lie on the side toward
    the viewer.
    """
    placed = picture.to_mm(points)
    if not (picture.tilt and (picture.tilt.likely or picture.tilt.warning == "shift")):
        return placed, None, False
    axes = ["xyz"[axis] for axis, _ in FRAMES[step.view][:2]]
    sign = FRAMES[step.view][2][1]
    shown = placed[:, 1].copy()
    for _ in range(3):  # The depth at the corrected height counts.
        depths = [
            sign * np.interp(placed[:, axes.index(s.along)], *np.array(s.profile).T)
            for s in surfaces
            if s.open in (None, "tangent")
        ]
        if step.depth_mm:
            low, high = toward(step.view, *step.depth_mm)
        elif depths:
            low, high = np.min(depths, axis=0), np.max(depths, axis=0)
        else:  # A side view shows the near side, unless something else is known.
            low, high = 0.0, None
        placed[:, 1], errors = picture.tilt.settle(shown, low, high)
    near = high is None or picture.tilt.near_side(np.mean(low), np.mean(high))
    error = float(np.sqrt(np.mean(errors**2)))
    return placed, error or None, bool(near and picture.tilt.corrected and picture.tilt.far_side)


def contains(ring: np.ndarray, points: np.ndarray) -> bool:
    """Whether all points lie inside a closed line."""
    a, b = ring[None], np.roll(ring, -1, axis=0)[None]
    x, y = points[:, None, 0], points[:, None, 1]
    spans = (a[..., 1] > y) != (b[..., 1] > y)
    rise = np.where(spans, b[..., 1] - a[..., 1], 1.0)
    cut = a[..., 0] + (y - a[..., 1]) * (b[..., 0] - a[..., 0]) / rise
    return bool(((spans & (cut > x)).sum(axis=1) % 2 == 1).all())


def surface(step, line, snap, fitted, ring, agreement_mm) -> tuple:
    """Where the surface on one side of the step lies, along the edge that shows it.

    And for which points of the outline that is known.
    """
    clear = None
    picture, own = fitted[line.view], fitted[step.view]
    depth = FRAMES[step.view][2][0]
    across = int(FRAMES[line.view][1][0] == depth)  # Which picture axis shows the depth.
    along = FRAMES[line.view][1 - across][0]
    data = dict(
        side=line.side, view=line.view, along="xyz"[along], status="missing", chosen_by=None,
        profile=[], edge_error_mm=None, error_mm=None, support=0, beside_paper=False, others_mm=[],
        swerves=[], between=None, covers=0, steep=[], open="unmeasured",
    )  # fmt: skip
    if snap is None:
        return result.StepSurface(**data), clear
    places = [snap.best, *snap.others] if snap.best else snap.others
    data |= dict(
        status=snap.status,
        support=min(max((p.support for p in places[:1]), default=0), 1),
        others_mm=[float(picture.to_mm(p.points)[:, across].mean()) for p in snap.others],
    )
    if line.only and own.fitted.used:
        ends = own.to_mm(np.array([[c, step.outline[0][1]] for c in line.only], float))[:, 0]
        data["between"] = (float(ends.min()), float(ends.max()))
    if snap.best is None:
        return result.StepSurface(**data), clear
    scale = picture.view.mm_per_pixel * picture.fitted.axes[across].scale
    exact = float(np.hypot(snap.best.error, SOFT) * scale)
    placed = picture.to_mm(snap.best.points)
    lean = 0.0
    if ring is not None and step.view == "top" and along == 1:
        data["at"], where = line.at, line.depth_mm
        if line.at:
            where = edge_places(ring, placed[:, 0], line.at, placed[:, 0])
        data["at_mm"] = (float(min(where)), float(max(where)))
    if picture.tilt and ring is not None:
        deep = [axis for axis, _ in FRAMES[step.view][:2]].index(FRAMES[line.view][2][0])
        ends = line.depth_mm or (float(ring[:, deep].min()), float(ring[:, deep].max()))
        ends = data.get("at_mm") or ends
        place = toward(line.view, *ends)
        if across == 1:  # The depth is a height, so the tilt is an error of it.
            placed[:, 1], errors = picture.tilt.settle(placed[:, 1], *place)
            lean = float(np.sqrt(np.mean(np.square(errors))))
        elif picture.tilt.corrected:
            placed[:, 1] = picture.tilt.height(placed[:, 1], *place)[0]
    places, depths = placed[:, 1 - across], placed[:, across]
    stretched = picture.stretch(depth, [depths.min(), depths.max()])
    data |= dict(
        chosen_by="pick" if line.pick else "edge",
        profile=profile(places, depths, scale),
        edge_error_mm=exact,
        error_mm=float(np.linalg.norm([exact, agreement_mm, stretched, lean])),
        stretch_mm=stretched,
        beside_paper=snap.best.beside_paper,
        outermost=outermost(
            picture.view.picture,
            snap.best.points,
            across == 0,
            # Rows run down, so what lies higher has a lower row.
            FRAMES[step.view][2][1] * FRAMES[line.view][across][1] * (1 if across == 0 else -1),
        ),
        swerves=swerves(snap.best, picture.to_mm, scale),
        open=None,
    )
    if ring is None:
        return result.StepSurface(**data), clear
    shared = ring[:, [axis for axis, _ in FRAMES[step.view][:2]].index(along)]
    # A surface that ends at the line shows its depth only up to there, give or take the marks.
    slack = step.reach_px * scale
    holds = (shared >= places.min() - slack) & (shared <= places.max() + slack)
    if data["between"]:
        holds &= (ring[:, 0] >= data["between"][0]) & (ring[:, 0] <= data["between"][1])
    places, depths = np.array(data["profile"]).T
    slopes = abs(np.diff(depths) / np.diff(places))
    beside = np.clip(np.searchsorted(places, shared) - 1, 0, len(slopes) - 1)
    clear = holds & (slopes[beside] <= STEEP)
    data["covers"] = float(clear.mean())
    if not holds.any():
        data["open"] = "misplaced"
    elif not clear.any():
        data["open"] = "tangent"
    if holds.any():  # Only what lies at the outline itself counts.
        ends = shared[holds].min(), shared[holds].max()
        ranges = joined(places, slopes > STEEP)
        data["steep"] = [r for r in ranges if r[0] <= ends[1] and r[1] >= ends[0]]
        data["profile"] = clipped(data["profile"], shared[holds].min(), shared[holds].max(), scale)
    return result.StepSurface(**data), clear


def joined(places: np.ndarray, chosen: np.ndarray) -> list[tuple[float, float]]:
    """The chosen pieces between neighbouring places, as ranges."""
    runs, _ = ndimage.label(chosen)
    return [
        (float(places[r[0].start]), float(places[r[0].stop])) for r in ndimage.find_objects(runs)
    ]


def clipped(values: list, low: float, high: float, scale: float) -> list[tuple[float, float]]:
    """The profile between two places. Past its ends it runs on straight, by a few pixels."""
    places, depths = np.array(values).T
    close = 3 * scale
    if high - low <= close:  # A level line: one place.
        low = high = (low + high) / 2
    between = places if len(places) > 2 else ()  # A straight surface needs its ends only.
    wanted = sorted({low, high, *(p for p in between if low + close < p < high - close)})

    def at(place):
        if place < places[0]:
            i = 0
        elif place > places[-1]:
            i = len(places) - 2
        else:
            return float(np.interp(place, places, depths))
        rise = (depths[i + 1] - depths[i]) / (places[i + 1] - places[i])
        return float(depths[i] + rise * (place - places[i]))

    return [(float(p), at(p)) for p in wanted]


def profile(along: np.ndarray, depth: np.ndarray, scale: float) -> list[tuple[float, float]]:
    """Depth at a few places along an edge: at its two ends if it is straight."""
    order = np.argsort(along)
    along, depth = along[order], depth[order]
    straight = np.polynomial.Polynomial.fit(along, depth, 1)
    if np.percentile(abs(straight(along) - depth), 90) <= scale:
        places = along[[0, -1]]
        return [(float(a), float(d)) for a, d in zip(places, straight(places), strict=True)]
    places = np.linspace(along[0], along[-1], SAMPLES)
    half = (along[-1] - along[0]) / (2 * SAMPLES)
    values = []
    for place in places:  # The middle of a short piece, straightened, so that its ends do not lag.
        near = abs(along - place) <= max(half, 3 * scale)
        piece = np.polynomial.Polynomial.fit(along[near], depth[near], 1)
        values.append((float(place), float(piece(place))))
    return values


def measured(step, snap, fitted: dict[str, Placed], surfaces, agreement_mm: float) -> result.Step:
    picture = fitted[step.view]
    axes = "".join("xyz"[axis] for axis, _ in FRAMES[step.view][:2])
    scale = picture.view.mm_per_pixel * max(axis.scale for axis in picture.fitted.axes)
    outline, lean, far = [], None, False

    def place(points):
        return lifted(step, picture, surfaces, points)[0]

    if snap and snap.best:
        _, lean, near = lifted(step, picture, surfaces, snap.best.points)
        far = (
            near
            and snap.best.beside_paper
            and not (step.closed or step.upright())
            and paper_beyond(picture.view.picture, snap.best.points, picture.tilt.values[2])
        )
    if snap and snap.best and not far:
        outline = (
            tidy(snap.best.points, place)
            if step.closed
            else straightened(place(snap.best.points), 0.7 * scale)
        )
    sides = step.sides()
    slack = {}
    for line in step.depths:
        shown = fitted[line.view]
        slack[line.view] = step.reach_px * shown.view.mm_per_pixel
    known = {side: [s for s in surfaces if s.side == side and s.open is None] for side in sides}
    toward = FRAMES[step.view][2][1]
    if step.view == "top":
        lines, clash = across_panel(outline, surfaces, slack)
    else:
        lines, clash = join(step.view, step.closed, outline, surfaces, fitted, slack), False
    return result.Step(
        name=step.name,
        means=step.means,
        source=step.source,
        view=step.view,
        plane=axes,
        depth_axis="xyz"[FRAMES[step.view][2][0]],
        toward=toward,
        closed=step.closed,
        status=snap.status if snap else "missing",
        chosen_by=None if not outline else "pick" if step.pick else "edge",
        support=min(snap.best.support, 1) if snap and snap.best else 0,
        others_mm=[d * scale for d in snap.apart] if snap else [],
        outline=outline,
        edge_error_mm=float(OUTLINE * scale) if outline else None,
        error_mm=(
            float(np.linalg.norm([OUTLINE * scale, agreement_mm, lean or 0])) if outline else None
        ),
        tilt_error_mm=lean if outline else None,
        stretch_mm=(  # Of heights it is 0.
            max(
                picture.stretch("xyz".index(a), [p[i] for p in outline]) for i, a in enumerate(axes)
            )
            if outline
            else None
        ),
        swerves=swerves(snap.best if snap else None, place, scale),
        hidden=[
            [tuple(p) for p in place(ends).tolist()]
            for ends in (snap.best.hidden if snap and snap.best else ())
        ],
        within=step.within,
        within_gap_mm=None,
        surfaces=surfaces,
        lines=lines,
        unknown=[side for side in sides if not known[side]],
        open=(
            "far_side"
            if far
            else "unmeasured"
            if not outline
            else "conflict"
            if clash or disagree(known)
            else None
        ),
    )


def swerves(found: Place | None, place, scale: float) -> list[result.Swerve]:
    return [
        result.Swerve(
            ends=[tuple(p) for p in place(s.ends).tolist()],
            away_mm=s.away * scale,
            straightened=s.straightened,
            farthest=None if s.farthest is None else place(s.farthest[None])[0].tolist(),
        )
        for s in (found.swerves if found else ())
    ]


def both_hold(one: result.StepSurface, two: result.StepSurface) -> bool:
    """Whether two surfaces tell the depth at the same places of the outline."""
    ranges = [[s.between or (-np.inf, np.inf) for s in (one, two)]]
    if one.along == two.along:
        ranges.append([(s.profile[0][0], s.profile[-1][0]) for s in (one, two)])
        low, high = max(r[0] for r in ranges[1]), min(r[1] for r in ranges[1])
        if low > high:
            return False
    return max(r[0] for r in ranges[0]) < min(r[1] for r in ranges[0])


def complete(one: result.StepSurface, two: result.StepSurface) -> bool:
    """Whether both show only the outermost places, which differ on a curved surface."""
    return one.along != two.along and one.outermost and two.outermost


def crossing(one: result.StepSurface, two: result.StepSurface) -> bool:
    """Whether one shows the heights along the vehicle and the other those across it."""
    return {one.along, two.along} == {"x", "y"}


ANOTHER = 20  # Millimetres between two lines across a panel that are not the same one.


def apart(one: result.StepSurface, two: result.StepSurface) -> bool:
    """Whether they are lines across a panel at different places along the vehicle."""
    if one.at_mm is None or two.at_mm is None:
        return False
    return abs(sum(one.at_mm) - sum(two.at_mm)) / 2 > ANOTHER


def ranked(surfaces: list[result.StepSurface], clear: list) -> list[result.StepSurface]:
    """The same, and for each one that a better view shows too, which view counts there.

    `clear` tells for each one the points of the outline where it gives the depth.
    """

    def order(i):
        return surfaces[i].view != "front", surfaces[i].error_mm

    found = []
    for i, one in enumerate(surfaces):
        better = [
            j
            for j, two in enumerate(surfaces)
            if one.open is None
            and two.open is None
            and two.side == one.side
            and order(j) < order(i)
            and both_hold(one, two)
            and (two.view == "front" or not complete(one, two))
            and not (crossing(one, two) or apart(one, two))
        ]
        change = {}
        if better:
            change["second_to"] = surfaces[min(better, key=order)].view
            if clear[i] is not None:
                alone = clear[i] & ~np.any([clear[j] for j in better], axis=0)
                change["alone"] = float(alone.mean())
        found.append(one.model_copy(update=change))
    return found


def disagree(known: dict) -> bool:
    """Whether two pictures give different depths for the same side at the same places."""
    for surfaces in known.values():
        for i, one in enumerate(surfaces):
            for two in surfaces[:i]:
                # Heights along a panel and across it are compared where their lines meet.
                if not both_hold(one, two) or crossing(one, two) or apart(one, two):
                    continue
                first, second = (np.array(s.profile).T for s in (one, two))
                if one.along == two.along:
                    ends = max(first[0][0], second[0][0]), min(first[0][-1], second[0][-1])
                    places = np.linspace(*ends, SAMPLES)
                    away = abs(np.interp(places, *first) - np.interp(places, *second)).max()
                else:  # Seen along different axes, only their ranges can be compared.
                    if complete(one, two):
                        continue
                    away = max(first[1].min() - second[1].max(), second[1].min() - first[1].max())
                if away > SAME * np.hypot(one.error_mm, two.error_mm):
                    return True
    return False


def straightened(points: np.ndarray, tolerance: float) -> list[tuple[float, float]]:
    """The few corner points of an open line that keep it within the tolerance."""
    keep, parts = {0, len(points) - 1}, [(0, len(points) - 1)]
    while parts:
        a, b = parts.pop()
        if b - a < 2:
            continue
        run = points[b] - points[a]
        away = points[a + 1 : b] - points[a]
        off = abs(run[0] * away[:, 1] - run[1] * away[:, 0]) / max(np.hypot(*run), 1e-9)
        k = a + 1 + int(off.argmax())
        if off.max() > tolerance:
            keep.add(k)
            parts += [(a, k), (k, b)]
    return [(float(x), float(y)) for x, y in points[sorted(keep)]]


def usual_gap(line: np.ndarray, marked: np.ndarray) -> float:
    """The usual distance of a closed line from another one."""
    return float(np.median(spatial.cKDTree(resample(marked, True, 0.5)).query(line)[0]))
