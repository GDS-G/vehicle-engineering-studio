"""Heights of the lines in the top picture, from the same edge in a side or end picture.

An edge is matched by its two ends together. Both must agree on the shared axis, which leaves far
fewer chance matches than single points do. What fits more than once is reported, not chosen.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from . import result
from .contours import Contour, Edge, contains, extent, find_contours, find_edges, polygon, skyline
from .regions import find_faces
from .result import Decision, DepthPoints, Sizes
from .views import FRAMES, View

LIMIT = 9.0  # Largest squared difference of an edge's two ends, in units of their error.
SAME = 3.0  # Two heights are the same within this many standard errors.
USUAL = 0.3  # Share of the lines that a side or end picture shows, for the confidence.
LEAST = 0.8  # Confidence that a match needs.
LARGEST_CORRECTION = 0.15  # A picture that differs more from the sizes is not used.
SIDES = ("inside", "outside")


class DepthError(ValueError):
    """The pictures or the decisions cannot be used."""


@dataclass(frozen=True)
class Axis:
    """How one axis of a picture is moved onto the reference: new = scale * old + offset."""

    number: int
    against: str
    scale: float = 1.0
    offset: float = 0.0
    difference: float | None = None
    longer: float | None = None  # The measured length without the reference length.

    def move(self, range_):
        low, high = sorted(self.scale * v + self.offset for v in range_)
        return low, high


@dataclass(frozen=True)
class Candidate:
    level: float
    error: float
    misfit: float  # Squared, both ends.
    difference: float
    view: str
    face: int
    axis: int  # The axis shared with the top picture.
    lower: bool
    too_high: bool = False  # Another picture shows nothing of this height at this place.

    def key(self):
        return self.view, self.face, self.level

    def near(self, level: float, error: float = 0.0) -> bool:
        return abs(self.level - level) <= SAME * float(np.hypot(self.error, error))

    def data(self) -> result.Candidate:
        return result.Candidate(
            view=self.view,
            z_mm=self.level,
            error_mm=self.error,
            shared_axis_difference_mm=self.difference,
        )


def fit(number: int, ours, reference, against: str) -> Axis:
    if reference is None:
        return Axis(number, "nothing")
    scale = (reference[1] - reference[0]) / (ours[1] - ours[0])
    worst = max(abs(a - b) for a, b in zip(ours, reference, strict=True))
    longer = (ours[1] - ours[0]) - (reference[1] - reference[0])
    return Axis(number, against, scale, reference[0] - scale * ours[0], worst, longer)


def usable(axes: Sequence[Axis]) -> bool:
    return all(abs(axis.scale - 1) <= LARGEST_CORRECTION for axis in axes)


def different(found: list[Candidate]) -> list[Candidate]:
    """Candidates of the same height count once, the best fit first."""
    kept: list[Candidate] = []
    for candidate in sorted(found, key=lambda c: c.misfit):
        if not any(candidate.near(other.level, other.error) for other in kept):
            kept.append(candidate)
    return kept


def resolve(
    found: list[Candidate],
    chance: Sequence[float],
    owners: dict,
    height: float,
    around=(),
    doubtful: bool = False,
):
    """The candidates that agree on one height with their confidence, or why there is none.

    `chance` is how many edges fit a line by accident along X and along Y. The confidence compares
    that with how often a line is really seen. Two directions must also agree on the height.
    `around` is the height of the area around the line: something in front may hide the real lower
    edge of a face, so one direction alone does not settle that edge unless this height agrees.
    `doubtful` says that both edges of a match may belong to other lines.
    """
    agree = [c for c in found if c.lower and any(c.near(*known) for known in around)]
    if agree:  # Something in front can only make a lower edge look higher.
        real = min(c.level for c in agree)
        found = [c for c in found if not c.lower or c in agree or c.level < real]
    along = [different([c for c in found if c.axis == axis]) for axis in (0, 1)]
    if all(along):
        pairs = [(a, b) for a in along[0] for b in along[1] if a.near(b.level, b.error)]
        if len(pairs) != 1:
            return [], 0.0, "ambiguous" if pairs else "conflict"
        if doubtful:
            return [], 0.0, "shared"
        window = 2 * SAME * float(np.hypot(pairs[0][0].error, pairs[0][1].error))
        accident = chance[0] * chance[1] * min(window / height, 1.0)
        confidence = 1 / (1 + accident / USUAL)
        return (list(pairs[0]), confidence, None) if confidence >= LEAST else ([], 0.0, "weak")
    single = along[0] or along[1]
    if len(single) > 1:
        return [], 0.0, "ambiguous"
    confidence = 1 / (1 + chance[single[0].axis] / USUAL)
    if single[0].too_high:
        return [], 0.0, "conflict"
    if len(owners[single[0].key()]) > 1:
        return [], 0.0, "shared"
    if confidence < LEAST:
        return [], 0.0, "weak"
    if single[0].lower and single[0] not in agree:
        return [], 0.0, "covered"
    return single, confidence, None


@dataclass(frozen=True)
class Fitted:
    """A picture, its faces, and how its axes are moved onto the written sizes."""

    view: View
    faces: list
    dark: np.ndarray
    size: tuple | None  # Of the whole part, as measured.
    axes: list[Axis]
    used: bool
    reason: str

    def share(self, which: int, slope: float = 1.0) -> float:
        """By which share one axis was stretched to the written size, with a further local stretch.

        A wrong `mm_per_pixel` changes both axes alike and does no harm. So in the top picture the
        true scale is the stated one or that of the other axis, whichever is closer. The other
        pictures also show the height, which a tilt changes by itself, so it excuses nothing.
        """
        own, scales = self.axes[which].scale, [1.0]
        if self.view.name == "top":
            scales.append(self.axes[1 - which].scale)
        true = min(scales, key=lambda scale: abs(own / scale - 1))
        return abs(own * slope / true - 1)

    def stretch(self, which: int, place: float) -> float:
        """How far a place may be off because its picture was stretched to the written size.

        The size may be drawn wrong, or its ends may be read at the wrong edges; then the stretch
        moves every other place. Safe either way is only the middle of the part.
        """
        low, high = self.axes[which].move(self.size[which])
        return self.share(which) * abs(place - (low + high) / 2)

    def data(self) -> result.Picture:
        return picture(self.view, self.axes, self.used, self.reason)


def fit_views(views: Sequence[View], sizes: Sizes, measure=extent) -> tuple[Fitted, list[Fitted]]:
    """The top picture and the others, each stretched to the written sizes along its axes.

    `measure` gives the range of the whole part in a picture, like `extent`.
    """
    named = {view.name: view for view in views}
    if len(named) != len(views):
        raise DepthError("Each view may be given once")
    if "under" in named:
        raise DepthError("The view from below is not supported yet")
    if "top" not in named:
        raise DepthError("Heights need the top picture")
    written = (sizes.x, sizes.y, sizes.z)
    top = named.pop("top")
    faces, dark = find_faces(top)
    measured = measure(top, faces, dark)
    if measured is None:
        raise DepthError("No closed line was found in the top picture")
    own = [fit(i, measured[i], written[i], "written") for i in (0, 1)]
    if not usable(own):
        raise DepthError("The top picture differs from the written sizes by more than 15%")
    first = Fitted(top, faces, dark, measured, own, True, "gives the lines")
    others = []
    for name, view in named.items():
        shared = FRAMES[name][0][0]
        faces, dark = find_faces(view)
        size = measure(view, faces, dark)
        if size is None:
            others.append(Fitted(view, faces, dark, None, [], False, "shows no closed line"))
            continue
        reference = (written[shared], "written") if written[shared] else (measured[shared], "top")
        axes = [fit(shared, size[0], *reference), fit(2, size[1], written[2], "written")]
        good = usable(axes)
        reason = "gives heights" if good else "differs from the sizes by more than 15%"
        others.append(Fitted(view, faces, dark, size, axes, good, reason))
    return first, others


def share_out(candidates: dict, contours: list[Contour], side: str) -> dict:
    """The separate lines that fit each edge, after giving it to the outermost of a nest."""
    claims: dict[tuple, list[int]] = {}
    axes = {}
    for (i, where), found in candidates.items():
        for c in found if where == side else ():
            claims.setdefault(c.key(), []).append(i)
            axes[c.key()] = c.axis
    owners = {}
    for key, claimants in claims.items():
        ranges = {i: (contours[i].x, contours[i].y)[1 - axes[key]] for i in claimants}
        outer: list[int] = []
        for i in sorted(ranges, key=lambda i: ranges[i][0] - ranges[i][1]):
            middle = sum(ranges[i]) / 2
            if any(ranges[o][0] <= middle <= ranges[o][1] for o in outer):
                candidates[i, side] = [c for c in candidates[i, side] if c.key() != key]
            else:
                outer.append(i)
        owners[key] = outer
    return owners


def find_doubtful(candidates: dict, owners: dict, side: str) -> set[int]:
    """Lines whose match along X and Y uses two edges that other lines may explain.

    In rows of equal parts, a hidden part fits one edge of its row and one of its column. If those
    are equally high, both directions seem to agree. A match counts only if at least one of its
    edges can belong to no other line, also because another picture shows nothing so high there.
    """
    impossible = {
        (i, c.key())
        for (i, where), found in candidates.items()
        for c in found
        if where == side and c.too_high
    }
    uses: dict[int, set] = {}
    for (i, where), found in candidates.items():
        if where != side:
            continue
        along = [different([c for c in found if c.axis == axis]) for axis in (0, 1)]
        if all(along):
            pairs = [(a, b) for a in along[0] for b in along[1] if a.near(b.level, b.error)]
            if len(pairs) == 1:
                uses[i] = {
                    c.key() for c in found if any(c.near(p.level, p.error) for p in pairs[0])
                }
        elif len(along[0] + along[1]) == 1:
            uses[i] = {(along[0] + along[1])[0].key()}
    settled: set[int] = set()
    while True:  # A line that is settled frees the other edges that it fits.
        more = {
            i
            for i, keys in uses.items()
            if i not in settled
            and any(
                all(
                    j == i or (j, key) in impossible or (j in settled and key not in uses[j])
                    for j in owners[key]
                )
                for key in keys
            )
        }
        if not more:
            return set(uses) - settled
        settled |= more


def find_points(
    views: Sequence[View],
    sizes: Sizes | None = None,
    decisions: Sequence[Decision] = (),
    agreement_mm: float = 0.0,
) -> DepthPoints:
    """Heights of all closed lines of the top picture that another picture shows too.

    `agreement_mm` says how well the pictures agree with each other after they were fitted to the
    sizes. Drawn or generated art needs a value above zero; the default expects exact drawings.
    """
    sizes = sizes or Sizes()
    if not (np.isfinite(agreement_mm) and agreement_mm >= 0):
        raise DepthError("The agreement of the pictures is zero or more millimetres")
    first, others = fit_views(views, sizes)
    top, own = first.view, first.axes
    contours = find_contours(top, first.faces, first.dark)
    for contour in contours:
        contour.x, contour.y = own[0].move(contour.x), own[1].move(contour.y)
    candidates: dict[tuple[int, str], list[Candidate]] = {}
    chance, heights, skylines = [0.0, 0.0], [], []
    whole = [i for i, contour in enumerate(contours) if not contour.partial]
    top_error = [0.5 * top.mm_per_pixel * axis.scale for axis in own]
    for other in others:
        if not other.used:
            continue
        view, side_faces, size = other.view, other.faces, other.size
        (across, up), name, shared = other.axes, view.name, other.axes[0].number
        pixel = view.mm_per_pixel * across.scale
        place = float(np.sqrt(top_error[shared] ** 2 + pixel**2 + agreement_mm**2))
        error = float(np.hypot(view.mm_per_pixel * up.scale, agreement_mm))
        edges = find_edges(view, side_faces)
        length = np.ptp(across.move(size[0]))
        chance[shared] += len(edges) * (2 * SAME * place / length) ** 2
        heights += up.move(size[1])
        places, highest = skyline(view, side_faces)
        skylines.append(
            (
                shared,
                across.scale * places + across.offset,
                up.scale * highest + up.offset,
                place,
                error,
            )
        )
        for i in whole:
            for edge in edges:
                found = compare(contours[i], edge, across, up, name, place, error)
                if found:
                    candidates.setdefault((i, edge.side), []).append(found)
    height = max(heights) - min(heights) if heights else 1.0
    for (i, _), found in candidates.items():
        for k, c in enumerate(found):
            if any(below(c, contours[i], *line) for line in skylines):
                found[k] = replace(c, too_high=True)
    settled, added = apply_decisions(decisions, contours, candidates, top.mm_per_pixel)
    owners = {side: share_out(candidates, contours, side) for side in SIDES}
    doubtful = {side: find_doubtful(candidates, owners[side], side) for side in SIDES}
    features: dict[int, result.Feature] = {}
    largest = sorted(range(len(contours)), key=lambda i: -int(contours[i].mask.sum()))
    for i in largest:  # What surrounds a line comes before the line.
        contour = contours[i]
        around = surrounding(i, contours, features, top.mm_per_pixel)
        levels, open_ = [], []
        for side in SIDES:
            if (i, side) in settled:
                levels.append(settled[i, side])
            elif found := candidates.get((i, side)):
                parts, confidence, reason = resolve(
                    found, chance, owners[side], height, around, i in doubtful[side]
                )
                if parts:
                    levels.append(level(side, parts, confidence))
                else:
                    shown = [c.data() for c in distinct_views(found)]
                    open_.append(result.Open(side=side, reason=reason, candidates=shown))
        features[i] = result.Feature(
            id=f"{'hole' if contour.hole else 'line'}-{i:03d}",
            kind="hole" if contour.hole else "outline",
            x=contour.x,
            y=contour.y,
            error_mm=float(
                np.hypot(
                    max(top_error),
                    max(
                        first.stretch(axis, value)
                        for axis, ends in enumerate((contour.x, contour.y))
                        for value in ends
                    ),
                )
            ),
            outline=polygon(contour),
            level_line=not contour.partial,
            levels=levels,
            open=open_,
        )
    reach = SAME * float(np.hypot(max(top_error) * 2**0.5, agreement_mm))
    ordered = pair_up([features[i] for i in range(len(contours))], reach)
    return DepthPoints(
        sizes=sizes,
        agreement_mm=agreement_mm,
        pictures=[p.data() for p in (first, *others)],
        features=[*ordered, *added],
    )


def pair_up(features: list[result.Feature], reach: float) -> list[result.Feature]:
    """Name for each line its mirror image about Y = 0, if there is exactly one."""

    def mirrored(one, other) -> bool:
        ends = zip((*one.x, *one.y), (*other.x, -other.y[1], -other.y[0]), strict=True)
        theirs = {v.side: v for v in other.levels}
        return (
            one.kind == other.kind
            and one.level_line == other.level_line
            and max(abs(a - b) for a, b in ends) <= reach
            and not any(
                abs(v.z_mm - theirs[v.side].z_mm)
                > SAME * float(np.hypot(v.error_mm, theirs[v.side].error_mm))
                for v in one.levels
                if v.side in theirs
            )
        )

    beside = [f for f in features if f.y[0] > 0 or f.y[1] < 0]  # Not across the middle.
    twins = {f.id: [o.id for o in beside if mirrored(f, o)] for f in beside}
    pairs = {i: t[0] for i, t in twins.items() if len(t) == 1 and twins[t[0]] == [i]}
    return [f.model_copy(update={"pair": pairs.get(f.id)}) for f in features]


def surrounding(i, contours: list[Contour], features: dict, pixel: float):
    """Height and error of the area directly around a line, if it is known."""
    outer = [
        k
        for k in features
        if not contours[k].partial and contains(contours[k], contours[i], 2.5 * pixel)
    ]
    if not outer:
        return []
    nearest = min(outer, key=lambda k: contours[k].mask.sum())
    return [(v.z_mm, v.error_mm) for v in features[nearest].levels if v.side == "inside"]


def below(candidate: Candidate, contour: Contour, axis, places, highest, place, error) -> bool:
    """Whether a picture's skyline stays below a candidate everywhere along the line."""
    low, high = (contour.x, contour.y)[axis]
    here = highest[(places >= low - place) & (places <= high + place)]
    limit = SAME * float(np.hypot(candidate.error, error))
    return len(here) > 0 and float(here.max()) < candidate.level - limit


def compare(contour, edge: Edge, across: Axis, up: Axis, view, place, error) -> Candidate | None:
    ours, theirs = (contour.x, contour.y)[across.number], across.move(edge.range)
    gaps = [a - b for a, b in zip(ours, theirs, strict=True)]
    misfit = sum(g * g for g in gaps) / place**2
    if misfit > LIMIT:
        return None
    height = up.scale * edge.level + up.offset
    return Candidate(
        height, error, misfit, max(map(abs, gaps)), view, edge.face, across.number, edge.lower
    )


def distinct_views(found: list[Candidate]) -> list[Candidate]:
    """One candidate for each view and height, the lowest height first."""
    names = sorted({c.view for c in found})
    kept = [c for name in names for c in different([f for f in found if f.view == name])]
    return sorted(kept, key=lambda c: (c.level, c.view))


def level(side, parts: list[Candidate], confidence, basis="matched", source=None) -> result.Level:
    weight = np.array([c.error**-2 for c in parts])
    return result.Level(
        side=side,
        z_mm=float(np.average([c.level for c in parts], weights=weight)),
        error_mm=float(weight.sum() ** -0.5),
        basis=basis,
        confidence=confidence,
        seen_in=[c.data() for c in parts],
        source=source,
    )


def picture(view: View, axes: Sequence[Axis], used: bool, reason: str) -> result.Picture:
    return result.Picture(
        view=view.name,
        mm_per_pixel=view.mm_per_pixel,
        fits=[
            result.Fit(
                axis="xyz"[a.number],
                against=a.against,
                scale=a.scale,
                offset_mm=a.offset,
                difference_mm=a.difference,
                size_difference_mm=a.longer,
            )
            for a in axes
        ],
        used=used,
        reason=reason,
    )


def apply_decisions(decisions, contours: list[Contour], candidates: dict, pixel: float):
    """Heights settled by hand, and features at places where no line was found."""
    settled, added = {}, []
    for number, decision in enumerate(decisions):
        name = f"Decision {number + 1}"
        gaps = [
            max(abs(a - b) for a, b in zip((*c.x, *c.y), (*decision.x, *decision.y), strict=True))
            for c in contours
        ]
        i = int(np.argmin(gaps)) if gaps else -1
        line = i if gaps and gaps[i] <= 5 * pixel else None
        by_hand = result.Level(
            side=decision.side,
            z_mm=decision.z_mm,
            error_mm=decision.error_mm or 1.0,
            basis="by_hand",
            confidence=None,
            seen_in=[],
            source=decision.source,
        )
        if line is None and decision.action != "add":
            raise DepthError(f"{name} names a line that was not found in the top picture")
        if line is not None and (line, decision.side) in settled:
            raise DepthError(f"{name} settles a height that an earlier decision settled")
        if decision.action == "add":
            if line is not None:
                settled[line, decision.side] = by_hand
                continue
            (x0, x1), (y0, y1) = decision.x, decision.y
            added.append(
                result.Feature(
                    id=f"by-hand-{number:03d}",
                    kind="by_hand",
                    x=decision.x,
                    y=decision.y,
                    error_mm=decision.error_mm,
                    outline=[(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                    level_line=True,
                    levels=[by_hand],
                    open=[],
                )
            )
            continue
        found = candidates.get((line, decision.side), [])
        near = [c for c in found if c.near(decision.z_mm)]
        if not near:
            heights = ", ".join(f"{c.level:.0f}" for c in distinct_views(found)) or "none"
            raise DepthError(f"{name} names a height that is no candidate; there are: {heights}")
        if decision.action == "reject":
            candidates[line, decision.side] = [c for c in found if c not in near]
        else:
            best = [min((c for c in near if c.view == v), key=lambda c: c.misfit)
                    for v in sorted({c.view for c in near})]  # fmt: skip
            settled[line, decision.side] = level(
                decision.side, best, None, "confirmed", decision.source
            )
    return settled, added
