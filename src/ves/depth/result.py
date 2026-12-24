"""What the pictures say about heights, as data for the CAD generators (ves.depth.v1)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from ves.assembly import Contract, Coordinate, Slug, Text, Unit

Name = Literal["top", "left", "right", "front", "rear"]
Side = Literal["inside", "outside"]
# Of a closed line; of an open one that runs across; of one that runs up, in a side view, and in an
# end view. Left and right are those of the vehicle.
StepSide = Literal["inside", "outside", "above", "below", "ahead", "behind", "left", "right"]
Size = Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)]
Range = tuple[Coordinate, Coordinate]


def rising(range_: Range | None):
    if range_ is not None and range_[0] >= range_[1]:
        raise ValueError("A range runs from the lower to the higher value")


Amount = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Sizes(Contract):
    """Where the outline of the part ends along each axis, by its written sizes.

    Written sizes are fixed. Each picture is stretched to them along each of its axes. Leave out
    an axis whose size is not written; the top picture then gives X and Y.
    """

    x: Range | None = None
    y: Range | None = None
    z: Range | None = None

    @model_validator(mode="after")
    def check(self):
        for range_ in (self.x, self.y, self.z):
            rising(range_)
        return self


class Decision(Contract):
    """A height that a person or an AI adds, confirms or rejects.

    `x` and `y` are the range of the line in the top picture. `confirm` and `reject` need a found
    line and a candidate at that height. `add` may also name a place where no line was found.
    """

    action: Literal["add", "confirm", "reject"]
    x: Range
    y: Range
    side: Side = "inside"
    z_mm: Coordinate
    error_mm: Size | None = None
    source: Text  # Who decided it, and from what.

    @model_validator(mode="after")
    def check(self):
        rising(self.x)
        rising(self.y)
        if (self.error_mm is None) == (self.action == "add"):
            raise ValueError("An added height needs its error; the others keep the measured one")
        return self


class Candidate(Contract):
    view: Name
    z_mm: Coordinate
    error_mm: Size
    # Largest difference between the ends of the line in this view and in the top view. Null for a
    # marked line, whose ends are not measured.
    shared_axis_difference_mm: Amount | None


class Level(Contract):
    """Height of the surface just inside or just outside the line."""

    side: Side
    z_mm: Coordinate
    error_mm: Size  # One standard deviation, with the stated disagreement of the pictures.
    edge_error_mm: Size | None = None  # For marks: how exactly the edge itself is known.
    basis: Literal["matched", "confirmed", "by_hand", "marked"]
    # Against chance matches. It does not cover art that is wrong in all its views.
    confidence: Unit | None  # Null for a height from a person or an AI, and for a marked one.
    seen_in: list[Candidate]
    source: Text | None = None


class Open(Contract):
    """A height that the pictures do not settle, with everything that would fit."""

    side: Side
    reason: Literal[
        # The pictures show different heights, or one shows nothing as high as this at the place.
        "conflict",
        "ambiguous",  # One picture shows several edges that fit.
        "shared",  # The one edge that fits also fits other lines.
        # Only one direction shows this lower edge; something in front may hide the real one.
        "covered",
        "weak",  # It fits, but so many edges were tried that chance could explain it.
    ]
    candidates: list[Candidate]


class Feature(Contract):
    """A closed line of the top picture."""

    id: Slug
    kind: Literal["outline", "hole", "by_hand", "marked"]
    x: Range
    y: Range
    error_mm: Size  # Of each end of the ranges.
    # Straight pieces (x, y), counter-clockwise, without repeating the first point: 3 to 200 points
    # at least 1 mm apart, no crossings. Empty if the line cannot be drawn that way.
    outline: list[tuple[Coordinate, Coordinate]]
    pair: Slug | None = None  # The same line on the other side of the vehicle (Y mirrored).
    # False: a piece of a flank, or a line with a gap. It is not looked for in other pictures.
    level_line: bool
    levels: list[Level]
    open: list[Open]


Point = tuple[Coordinate, Coordinate]
# snapped: moved to the edge near the mark. ambiguous: several edges fit nearly as well. faint: no
# edge along enough of the mark. missing: the mark has no line there.
Status = Literal["snapped", "ambiguous", "faint", "missing"]


class MarkedLine(Contract):
    """What was found at the mark in one side or end picture."""

    view: Name
    status: Status
    # edge: the only clear one. pick: the mark asked for it. mirror: it agrees with the twin.
    chosen_by: Literal["edge", "pick", "mirror"] | None
    z_mm: Coordinate | None  # Null unless snapped.
    edge_error_mm: Size | None  # How exactly the edge is known in this view.
    error_mm: Size | None  # The same with the stated disagreement of the pictures.
    support: Unit  # Share of the line that lies on an edge.
    # The edge has white paper on one side: an outer edge, or something seen through an opening.
    beside_paper: bool
    # In a side view that looks down or up: the height before the correction, and the error that the
    # correction leaves, mostly because the place across the vehicle is not known exactly. The
    # correction uses the places in `depth_mm`, project coordinates. If the tilt is only likely, the
    # height is not corrected, and the error is what the tilt may do to it.
    shown_mm: Coordinate | None = None
    tilt_error_mm: Size | None = None
    depth_mm: Range | None = None
    # The line is the outer edge of a picture that looks down or up, so it belongs to the far side
    # of the vehicle, although the mark lies on the near one. It gives no height.
    far_side: bool = False
    # Heights of other edges within reach. A rough mark cannot tell them apart from `z_mm`, so check
    # the picture. Without `z_mm`: the edges that are left open, or the best one of a faint mark.
    others_mm: list[Coordinate]


class Marked(Contract):
    """A feature that a person or an AI marked roughly, measured at the real edges near the mark."""

    name: Slug
    means: Text  # Which edge the marks mean, in words.
    side: Side
    source: Text
    outline: Status
    outline_support: Unit
    # How far away other outlines within reach lie, if the outline was snapped.
    outline_others_mm: list[Size]
    lines: list[MarkedLine]
    # Where the marks lie along and across the vehicle. Null: no picture shows it, so the distance
    # is unknown. Never put the feature on the nearest surface then.
    x: Range | None = None
    y: Range | None = None
    # The view that shows it, and the error of its ends. Null: the mark states the place.
    x_view: Name | None = None
    y_view: Name | None = None
    x_error_mm: Size | None = None
    y_error_mm: Size | None = None
    z_mm: Coordinate | None
    edge_error_mm: Size | None
    error_mm: Size | None
    mirror: Slug | None  # The same feature on the other side of the vehicle.
    # Largest difference to the twin in the same view. The heights themselves are then evened out.
    # Null too if a line was chosen because it agrees with the twin: that is no check.
    mirror_difference_mm: Size | None
    # uneven: the twins differ by more than their edge errors, so one of them is wrong.
    # conflict: the pictures disagree. misplaced: a line lies beside the outline, so the marks do
    # not show the same feature. unmeasured: no line was snapped, or only one of the far side.
    open: Literal["conflict", "misplaced", "uneven", "unmeasured"] | None


class Swerve(Contract):
    """A short stretch where an open line left its smooth course, beside a hole for example."""

    ends: Annotated[list[tuple[Coordinate, Coordinate]], Field(min_length=2, max_length=2)]
    away_mm: Size
    # True: another edge lies on the smooth course, so the line was laid there. False: it was left
    # as found, because only the edge aside is there. Look at the picture either way.
    straightened: bool
    farthest: tuple[Coordinate, Coordinate] | None = None  # Where it is `away_mm` away.


class ShortEnd(Contract):
    """An end of a seam that is seen less far than it was marked."""

    at: tuple[Coordinate, Coordinate]
    missing_mm: Size  # From there to the marked end, along the line.


class StepSurface(Contract):
    """Where the surface on one side of a step lies, from a picture that shows it as an edge."""

    side: StepSide
    view: Name  # The picture that shows the depth.
    status: Status
    chosen_by: Literal["edge", "pick"] | None
    along: Literal["x", "y", "z"]
    # Places along that axis, rising, and the depth there: project coordinates in mm, at the outline
    # itself. A level line has one place. In between the depth runs straight; beyond the first and
    # last place it is not known.
    profile: list[tuple[Coordinate, Coordinate]]
    # Of a line of an end view across an outline of the top view: along which edge of it, and where
    # that is, as X.
    at: Literal["ahead", "behind"] | None = None
    at_mm: Range | None = None
    # The depth holds only for outline points in this range of the first axis of the plane. Null:
    # for all outline points between the ends of the profile.
    between: Range | None
    covers: Unit  # Share of the outline for which the depth is known.
    edge_error_mm: Size | None
    # The same with the stated disagreement of the pictures and `stretch_mm`.
    error_mm: Size | None
    # How far the depth may be off because the picture was stretched to the written size.
    stretch_mm: Amount | None = None
    # Another view shows the depth of this side too, and that one counts: the front view, or else
    # the one with the smallest error.
    second_to: Name | None = None
    # Share of the outline for which this view gives the depth and no better one does.
    alone: Unit | None = None
    support: Unit
    beside_paper: bool
    # Nothing but paper lies farther out, so it is how far the vehicle reaches there at most.
    outermost: bool = False
    others_mm: list[Coordinate]  # Mean depth of the other edges within reach.
    swerves: list[Swerve]
    # Ranges at the outline where the surface runs nearly along the direction of view. A small error
    # of the height is a large one of the depth there, so they do not count in `covers`.
    steep: list[Range] = []
    # misplaced: no point of the outline lies beside this edge. tangent: all of it is steep.
    open: Literal["unmeasured", "misplaced", "tangent"] | None


class StepEnd(Contract):
    """How far an outline of the top view reaches, as another picture shows it. That one counts."""

    side: Literal["ahead", "behind", "left", "right"]
    view: Name
    status: Status
    chosen_by: Literal["edge", "pick"] | None
    place_mm: Coordinate | None  # Along X for ahead and behind, along Y for left and right.
    error_mm: Size | None
    shown_mm: Coordinate | None  # Where the top picture has it.
    support: Unit
    others_mm: list[Coordinate]  # Places of the other edges within reach.
    # conflict: the two pictures differ by more than their errors; `place_mm` was used all the same.
    # misplaced: the ends do not lie in this order, so none of them was used.
    open: Literal["unmeasured", "conflict", "misplaced"] | None


class StepLine(Contract):
    """One side of a step in three directions, on a surface that curves both ways.

    From two outer edges: how far the surface reaches at each height, and how far at each place
    along or across the vehicle. Each alone shows only the outermost place. Of an outline in the top
    view: from the upper edge in a side view and one or more lines across the panel in an end view.
    Where such a line lies its height counts, and the side view says how it changes from there.
    """

    side: StepSide
    views: tuple[Name, Name]
    # X, Y and Z along the outline, in its order. Points that one of the views does not show are
    # left out.
    points: Annotated[list[tuple[Coordinate, Coordinate, Coordinate]], Field(min_length=1)]
    # Of the depth at each point. It grows where the surface falls back both ways, as at a corner,
    # and on a panel in the top view with the distance from the lines across it.
    errors_mm: list[Size]
    corner_mm: Amount  # The largest part of it that comes from that.
    covers: Unit  # Share of the points that both views show.
    # Of an outline in the top view: the longest stretch along X without a line across the panel,
    # as a share of its length. There the heights rest on the side view alone.
    unchecked: Unit = 0


class Step(Contract):
    """A line where the surface steps in or out, as a side, end or top picture shows it."""

    name: Slug
    means: Text
    source: Text
    view: Name
    plane: Literal["xz", "yz", "xy"]  # The two axes of the outline.
    depth_axis: Literal["x", "y", "z"]
    toward: Literal[-1, 1]  # Direction along that axis toward the viewer, out of the vehicle.
    closed: bool
    status: Status
    chosen_by: Literal["edge", "pick"] | None
    support: Unit
    others_mm: list[Size]  # How far away other lines within reach lie.
    # Closed: counter-clockwise in the plane, without repeating the first point. Empty if not clear.
    outline: list[tuple[Coordinate, Coordinate]]
    # Of each point of the outline: how well the edge itself is known. This one counts for lines of
    # the same picture against each other, such as two parts that meet.
    edge_error_mm: Size | None
    error_mm: Size | None  # The same with the stated disagreement of the pictures.
    # In a side view that looks down or up, the outline is corrected with the depths of `surfaces`;
    # this error of its heights remains, and is part of `error_mm`. Null: nothing was corrected.
    tilt_error_mm: Size | None = None
    # How far places along the vehicle, or across it in an end view, may be off because the picture
    # was stretched to the written size. Not part of `error_mm`, because it is no error of heights.
    # In the top view the larger of both, without an axis whose two places `ends` give.
    stretch_mm: Amount | None = None
    swerves: list[Swerve]
    # Both ends of each stretch of a closed outline where the picture shows no edge under it.
    hidden: list[
        Annotated[list[tuple[Coordinate, Coordinate]], Field(min_length=2, max_length=2)]
    ] = []
    within: Slug | None
    # Least distance to the outline around it.
    within_gap_mm: Amount | None
    ends: list[StepEnd] = []  # Of an outline in the top view, which is stretched to them.
    surfaces: list[StepSurface]
    lines: list[StepLine] = []  # Use these before the profiles of the same side.
    unknown: list[StepSide]  # Sides whose depth no picture gave. Do not fill them in silently.
    # crosses: the line does not lie clear inside the one around it, so one of the two is wrong.
    # conflict: two pictures give one side different depths where both hold.
    # far_side: the line is the outer edge of a picture that looks down or up, so it belongs to the
    # far side of the vehicle, unless the step is known to lie in the middle.
    open: Literal["unmeasured", "crosses", "conflict", "far_side"] | None


class Ridge(Contract):
    """A ridge or pressed bead, as one picture shows it."""

    name: Slug
    means: Text
    source: Text
    view: Name
    plane: Literal["xy", "xz", "yz"]
    line: list[tuple[Coordinate, Coordinate]]  # Its middle, in that plane.
    # Between which project coordinates it lies along the direction of view, as the mark says. One
    # picture does not show it. Null: unknown.
    depth_mm: Range | None = None
    # In a side view that looks down or up: the error of the corrected heights, part of `error_mm`.
    tilt_error_mm: Size | None = None
    stretch_mm: Amount | None = None  # As for a step.
    width_mm: Size | None  # From one side to the other, the middle value along the line.
    width_range_mm: Range | None  # All but the narrowest and widest twentieth of it.
    edge_error_mm: Size | None  # Of each side.
    error_mm: Size | None  # The same with the stated disagreement of the pictures.
    support: Unit
    swerves: list[Swerve]
    light: Text | None  # Where the light comes from, as the request says.
    direction: Literal["raised", "pressed"] | None  # From the shading.
    direction_support: Unit | None  # Share of the ridge that shows that direction.
    # Why there is no direction. light: the request does not say where the light comes from.
    # light_along: it runs along the ridge. unclear: too little or mixed shading. sides: no sides.
    # flanks: the surface just beside it is shaded too, so the marked width may be that of its top.
    direction_unread: Literal["light", "light_along", "unclear", "sides", "flanks"] | None
    height_mm: None  # Shading alone does not show it.
    # ambiguous: more than one pair of edges fits the marked width.
    open: Literal["unmeasured", "ambiguous"] | None


class Seam(Contract):
    """The middle of a drawn seam between two panels, as one picture shows it."""

    name: Slug
    means: Text
    source: Text
    view: Name
    plane: Literal["xy", "xz", "yz"]
    closed: bool
    status: Status
    # Its middle, in that plane. Closed: counter-clockwise, without repeating the first point.
    # Open: only as far as it is seen. Empty unless snapped.
    line: list[tuple[Coordinate, Coordinate]]
    depth_mm: Range | None = None  # Along the direction of view, as the mark says. As for a ridge.
    # As drawn, the middle value along the line. The gap of the real part is another value.
    width_mm: Size | None
    width_range_mm: Range | None  # All but the narrowest and widest twentieth of it.
    width_at_most: bool  # The line is so thin that the picture cannot tell how thin.
    edge_error_mm: Size | None  # Of the middle.
    error_mm: Size | None  # The same with the stated disagreement of the pictures.
    tilt_error_mm: Size | None = None  # As for a ridge.
    stretch_mm: Amount | None = None
    support: Unit  # Share of the line where the seam is seen.
    # Both ends of each stretch where it is not, as behind a handle. The line runs on smoothly.
    hidden: list[Annotated[list[tuple[Coordinate, Coordinate]], Field(min_length=2, max_length=2)]]
    others_mm: list[Size]  # How far away other lines within reach lie.
    swerves: list[Swerve]
    short_ends: list[ShortEnd] = []


class Concern(Contract):
    """One thing that the pictures leave unclear, and where to look at it."""

    name: Slug
    kind: Literal["mark", "step", "ridge", "seam"]
    view: Name
    box: tuple[int, int, int, int]  # Left, top, right and bottom pixel in the picture file.
    # Middle of the marks: X, Y and Z. Null for the axis that this picture does not show.
    place_mm: tuple[Coordinate | None, Coordinate | None, Coordinate | None]
    # The first three are those of a status.
    reason: Literal[
        "ambiguous", "faint", "missing", "conflict", "misplaced", "uneven", "crosses",
        "swerve", "unknown_depth", "unknown_height", "unknown_direction",
        # Seen in one direction only, so nobody knows how far along or across the vehicle it lies.
        "unknown_distance",
        # Seen nearly edge-on; on the outline that belongs to the far side; a mark that does not fit
        # the tilt of the others, or a height from a view whose tilt is likely but not corrected.
        "tangent", "far_side", "tilt",
        # A height that rests on a side view whose tilt nothing checks, or on a rear view that fewer
        # than three agreeing details check. Or a mark that does not fit the others there.
        "unchecked",
        # Heights of a panel in the top view far from any line across it. The side view may show
        # something higher there instead, such as a fender.
        "side_view_only",
        # A place along or across the vehicle that rests on a picture whose drawn size differs from
        # the written one, so that it may be more than 10 mm off.
        "stretched",
        # The depth is that of the outermost place at each height, or at each place across, since
        # only one view shows it. The line itself may lie farther in.
        "outermost",
        # One view shows the outer edge of the vehicle, but the line in this one lies within it, as
        # the back edge of a white lamp does. So the two do not give the place together.
        "inner",
        # The surface falls back both ways there, so the depth may be more than 10 mm off. Of an
        # outline in the top view: so far from the line across the panel the crown may differ.
        "corner",
        # A stretch of a seam or an outline is not seen, as behind a handle. The line was drawn
        # on smoothly, or near the mark.
        "hidden",
        # A seam is not seen up to its marked end.
        "short_end",
    ]  # fmt: skip
    # For an unknown depth or distance: between which project coordinates it can lie at all.
    possible_mm: Range | None = None
    side: StepSide | None
    shown_mm: Coordinate | None = None  # For a conflict: the height that this view gives,
    # or, for the end of a top outline, the place where the top picture has it.
    stretch_mm: Amount | None = None  # For `stretched` and `corner`: how far the place may be off,
    stretch_along: Literal["x", "y"] | None = None  # and in which direction.
    # Where pictures disagree, the front view counts, if it is one of them.
    preferred_view: Name | None
    preferred_mm: Coordinate | None  # The height of a mark there, or the place of an end.


class Fit(Contract):
    """One axis of one picture against the written size, or against the top picture."""

    axis: Literal["x", "y", "z"]
    against: Literal["written", "top", "nothing"]
    scale: Size
    offset_mm: Coordinate
    # Largest difference at the two ends of the part before the correction. It also holds how far
    # the zero of the picture lies from that of the project, which is no fault.
    difference_mm: Amount | None
    size_difference_mm: Coordinate | None = None  # How much longer the part is drawn than written.


class StationFit(Contract):
    """A place between the ends whose written coordinate is known, in one picture."""

    axis: Literal["x", "y", "z"]
    written_mm: Coordinate
    # Where the picture shows it, once the two ends fit the written size.
    shown_mm: Coordinate


class Picture(Contract):
    view: Name
    mm_per_pixel: Size
    fits: list[Fit]
    stations: list[StationFit] = []
    used: bool
    reason: Text
    # For marked pictures, why the size of the part may be wrong in it, and with it every distance.
    # grain: the paper is grainy. border: the part reaches the edge of the picture.
    # tilt: the view seems to look down or up; see `tilts`. shift: see `shifts`.
    warnings: list[Literal["grain", "border", "tilt", "shift"]] = []


class Tilt(Contract):
    """How far a side view looks down (positive) or up, against the front view.

    A height read from such a view depends on how near the thing lies to the viewer.
    """

    view: Literal["left", "right"]
    degrees: Coordinate
    error_degrees: Size
    across_mm: Annotated[float, Field(ge=0, allow_inf_nan=False)]  # Over the vehicle's width.
    compared: list[Slug]  # Marks that led to it.
    left_out: list[Slug]  # Marks that do not fit the others. Look at them in the pictures.
    stated: bool  # A person or an AI gave a value, which counts beside the marks.
    corrected: bool  # Whether the heights in this result are corrected for it.
    # The same for the front view along the vehicle. It is only told, never corrected.
    end_view_degrees: Coordinate | None
    end_view_error_degrees: Size | None


class Shift(Contract):
    """How the heights of a rear view differ from those of the other views.

    Between the two ends of the vehicle the shift changes evenly with the height.
    """

    view: Literal["rear"]
    bottom_mm: Coordinate | None  # To add at the written bottom. Null: not checked.
    top_mm: Coordinate | None  # To add at the written top.
    # How far it looks down (positive) or up. Null: the details lie too close together along the
    # vehicle to tell, so heights far from them have a large error.
    degrees: Coordinate | None
    error_degrees: Size | None
    x: Range | None  # Where the details lie that led to it. Beyond them it is a guess.
    z: Range | None
    compared: list[Slug]
    left_out: list[Slug]  # Marks that do not fit the others. Look at them in the pictures.
    # At least three details agree. Otherwise no height from this view alone can be trusted.
    checked: bool
    corrected: bool  # Whether the heights in this result are corrected for it.


class Suggestion(Contract):
    """An edge in another picture that may show the same thing as a mark. It was not used.

    It was chosen because its height fits the tilt, so the fit alone confirms nothing. Whoever
    recognises the edge in the picture gives the mark a line with these points.
    """

    name: Slug  # The mark.
    view: Name  # Where the edge is, not where the mark is.
    points: list[tuple[float, float]]  # Both ends in the pixels of the file.
    axis: Literal["x", "y"]
    range_mm: Range  # Where it lies along that axis.
    difference_mm: Coordinate  # Its height without the one that the mark demands there.
    error_mm: Size
    more: Annotated[int, Field(ge=0)]  # Edges that fit too, but are not listed.


class DepthPoints(Contract):
    """Project frame of ADR-002, millimetres. Everything not listed as a level is unknown."""

    format: Literal["ves.depth.v1"] = "ves.depth.v1"
    sizes: Sizes
    agreement_mm: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    pictures: list[Picture]
    features: list[Feature]
    marks: list[Marked] = []
    steps: list[Step] = []
    tilts: list[Tilt] = []
    shifts: list[Shift] = []
    ridges: list[Ridge] = []
    seams: list[Seam] = []
    suggestions: list[Suggestion] = []
    concerns: list[Concern] = []  # Everything about the marked lines that is not settled.
