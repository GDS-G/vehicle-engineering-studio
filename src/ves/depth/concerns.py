"""Places that the pictures leave unclear, so that a person can look at each one."""

from __future__ import annotations

import numpy as np

from .plan import ENDS
from .result import Concern, DepthPoints
from .views import FRAMES

AROUND = 30  # Pixels shown around the marks.
STRETCHED = 10.0  # Millimetres that a place may be off without a word.
ALONE = 0.6  # Share of a panel without a line across it above which that is a concern.
LITTLE = 0.05  # Share of an outline that a better view may leave out without a word.


def find_concerns(points: DepthPoints, marks, steps, ridges, fitted, seams=()) -> list[Concern]:
    """Boxes are counted in the pixels of each view."""
    found = []

    def possible(axis):
        """Within the vehicle, along an axis that no picture settles."""
        if axis == 2:
            return points.sizes.z
        written = (points.sizes.x, points.sizes.y)[axis]
        top = fitted["top"].fitted
        return written or tuple(sorted(float(v) for v in top.axes[axis].move(top.size[axis])))

    def add(
        name,
        kind,
        view,
        spots,
        reason,
        side=None,
        preferred=None,
        along=None,
        shown=None,
        off=None,
        way=None,
    ):
        if not spots:
            return
        picture = fitted[view]
        height, width = picture.view.picture.shape
        low, high = np.min(spots, axis=0), np.max(spots, axis=0)
        place: list[float | None] = [None] * 3
        if picture.fitted.used:
            middle = picture.to_mm(((low + high) / 2)[None])[0]
            for (axis, _), value in zip(FRAMES[view][:2], middle, strict=True):
                place[axis] = float(value)
        found.append(
            Concern(
                name=name,
                kind=kind,
                view=view,
                box=(
                    max(int(low[0]) - AROUND, 0),
                    max(int(low[1]) - AROUND, 0),
                    min(int(np.ceil(high[0])) + AROUND + 1, width),
                    min(int(np.ceil(high[1])) + AROUND + 1, height),
                ),
                place_mm=tuple(place),
                reason=reason,
                side=side,
                possible_mm=None if along is None else possible(along),
                shown_mm=shown,
                stretch_mm=off,
                stretch_along=way,
                preferred_view=preferred[0] if preferred else None,
                preferred_mm=preferred[1] if preferred else None,
            )
        )

    def suspected(view):
        """Why a height that rests on this view alone is not safe."""
        tilt = fitted[view].tilt
        if view in ("left", "right") and tilt and tilt.suspected:
            return "tilt"
        if view in ("left", "right", "rear"):
            return None if tilt and tilt.checked else "unchecked"
        return None

    def front(pairs):
        """The front view counts where pictures disagree."""
        return next(((v, z) for v, z in pairs if v == "front"), None)

    for mark, result in zip(marks, points.marks, strict=True):
        lines = {line.view: line for line in mark.lines}
        if mark.outline and result.outline != "snapped":
            add(mark.name, "mark", "top", mark.outline, result.outline)
        for line in result.lines:
            if line.status in ("ambiguous", "faint"):
                add(mark.name, "mark", line.view, lines[line.view].points, line.status)
        if result.open and result.open != "unmeasured":
            known = [(line.view, line.z_mm) for line in result.lines if line.z_mm is not None]
            preferred = front(known) if result.open == "conflict" else None
            for view, z in known:
                spots, shown = lines[view].points, z if result.open == "conflict" else None
                add(mark.name, "mark", view, spots, result.open, preferred=preferred, shown=shown)
        for line in result.lines:
            if line.far_side:
                add(mark.name, "mark", line.view, lines[line.view].points, "far_side")
        for axis, place in enumerate((result.x, result.y)):
            # Something that was not found anywhere is listed for that already.
            if place is None and result.z_mm is not None:
                view = next(line.view for line in result.lines if line.z_mm is not None)
                add(mark.name, "mark", view, lines[view].points, "unknown_distance", along=axis)
        if result.open and not lines:
            add(mark.name, "mark", "top", mark.outline, "unknown_height")
    for step, result in zip(steps, points.steps, strict=True):
        if result.open == "unmeasured":
            add(step.name, "step", step.view, step.outline, result.status)
        elif result.open:
            seen = [(s.view, None) for s in result.surfaces if s.open is None]
            preferred = front(seen) if result.open == "conflict" else None
            add(step.name, "step", step.view, step.outline, result.open, preferred=preferred)
        for line, surface in zip(step.depths, result.surfaces, strict=True):
            if surface.open:
                reason = surface.status if surface.open == "unmeasured" else surface.open
                add(step.name, "step", line.view, line.points, reason, line.side)
        for side in result.unknown:
            axis = FRAMES[step.view][2][0]
            add(step.name, "step", step.view, step.outline, "unknown_depth", side, along=axis)
        if not result.open and any(s.steep and s.open is None for s in result.surfaces):
            add(step.name, "step", step.view, step.outline, "tangent")
    for mark, result in zip(ridges, points.ridges, strict=True):
        if result.open:
            reason = "ambiguous" if result.open == "ambiguous" else "faint"
            add(mark.name, "ridge", mark.view, mark.points, reason)
        else:
            if result.direction is None:
                add(mark.name, "ridge", mark.view, mark.points, "unknown_direction")
            add(mark.name, "ridge", mark.view, mark.points, "unknown_height")
            axis = FRAMES[mark.view][2][0]
            if mark.depth_mm is None and axis != 2:  # In the top picture that is its height.
                add(mark.name, "ridge", mark.view, mark.points, "unknown_distance", along=axis)
    for mark, result in zip(seams, points.seams, strict=True):
        if result.status != "snapped":
            add(mark.name, "seam", mark.view, mark.points, result.status)
            continue
        if result.hidden:
            add(mark.name, "seam", mark.view, mark.points, "hidden")
        if result.short_ends:
            add(mark.name, "seam", mark.view, mark.points, "short_end")
        axis = FRAMES[mark.view][2][0]
        if mark.depth_mm is None and axis != 2:
            add(mark.name, "seam", mark.view, mark.points, "unknown_distance", along=axis)
    single = [("ridge", *pair) for pair in zip(ridges, points.ridges, strict=True)]
    single += [("seam", *pair) for pair in zip(seams, points.seams, strict=True)]
    rough_lines = {(m.name, line.view): line.points for m in marks for line in m.lines}
    for tilt in points.tilts:
        for name in tilt.left_out:
            add(name, "mark", tilt.view, rough_lines[name, tilt.view], "tilt")
    for shift in points.shifts:
        for name in shift.left_out:
            add(name, "mark", shift.view, rough_lines[name, shift.view], "unchecked")
    for mark, result in zip(marks, points.marks, strict=True):
        known = [line.view for line in result.lines if line.z_mm is not None]
        reasons = [suspected(view) for view in known]
        if reasons and all(reasons):  # No safe view shows it.
            add(mark.name, "mark", known[0], rough_lines[mark.name, known[0]], reasons[0])
    for step, result in zip(steps, points.steps, strict=True):
        if result.outline and (reason := suspected(step.view)):
            add(step.name, "step", step.view, step.outline, reason)
        if step.view != "top":
            continue
        for line, end in zip(step.ends, result.ends, strict=True):
            if not end.open:
                continue
            reason = end.status if end.open == "unmeasured" else end.open
            counts = (end.view, end.place_mm) if end.open == "conflict" else None
            add(
                step.name, "step", line.view, line.points, reason, line.side, counts,
                shown=end.shown_mm if counts else None,
            )  # fmt: skip
        if result.outline and not step.ends:  # The top view is only a guide.
            add(step.name, "step", "top", step.outline, "unchecked")
        elif result.outline:
            for side in ENDS:
                if side not in {end.side for end in step.ends}:
                    add(step.name, "step", "top", step.outline, "unchecked", side)
        for line in result.lines:
            if line.unchecked > ALONE:
                drawn = next(
                    d for d in step.depths if (d.view, d.side) == (line.views[1], line.side)
                )
                add(step.name, "step", drawn.view, drawn.points, "side_view_only", line.side)
        for line, surface in zip(step.depths, result.surfaces, strict=True):
            if surface.open is None and not surface.second_to and (why := suspected(line.view)):
                add(step.name, "step", line.view, line.points, why, line.side)
    for kind, mark, result in single:
        if result.line and (reason := suspected(mark.view)):
            add(mark.name, kind, mark.view, mark.points, reason)
    for mark, result in zip(marks, points.marks, strict=True):
        spots = {line.view: line.points for line in mark.lines} | {"top": mark.outline}
        for axis, way in enumerate("xy"):
            place, view = getattr(result, way), getattr(result, f"{way}_view")
            off = fitted[view].stretch(axis, place) if view else 0
            if off > STRETCHED:
                add(mark.name, "mark", view, spots[view], "stretched", off=off, way=way)
    for step, result in zip(steps, points.steps, strict=True):
        for i, way in enumerate(result.plane):
            settled = {end.side for end in result.ends if end.open in (None, "conflict")}
            if {side for side, (axis, _) in ENDS.items() if "xyz"[axis] == way} <= settled:
                continue
            places = [p[i] for p in result.outline]
            off = fitted[step.view].stretch("xyz".index(way), places) if places else 0
            if off > STRETCHED:
                add(step.name, "step", step.view, step.outline, "stretched", off=off, way=way)
        for line, surface in zip(step.depths, result.surfaces, strict=True):
            off, way = surface.stretch_mm or 0, result.depth_axis
            alone = surface.second_to is None or surface.alone is None or surface.alone > LITTLE
            if off > STRETCHED and surface.open is None and alone:
                add(
                    step.name, "step", line.view, line.points, "stretched", line.side,
                    off=off, way=way,
                )  # fmt: skip
        for side in () if result.open else dict.fromkeys(s.side for s in result.surfaces):
            known = [s for s in result.surfaces if s.side == side and s.open is None]
            end = step.view in ("front", "rear")
            for drawn, surface in zip(step.depths, result.surfaces, strict=True):
                if surface not in known or surface.outermost:
                    continue
                if step.view == "top" and surface.along == "y":
                    continue  # An end view may show the roof above it.
                mixed = step.view == "top" or any(
                    s.outermost and s.along != surface.along for s in known
                )
                if mixed or (end and surface.beside_paper):
                    add(step.name, "step", drawn.view, drawn.points, "inner", side)
            line = next((found for found in result.lines if found.side == side), None)
            if line and (off := line.corner_mm) > STRETCHED:
                add(step.name, "step", step.view, step.outline, "corner", side, off=off)
            if (
                not (line and line.covers > 1 - LITTLE)
                and known
                and (step.view == "top" or all(s.outermost for s in known))
            ):
                if step.view in ("front", "rear", "top"):  # The sides of a vehicle are far flatter.
                    add(step.name, "step", step.view, step.outline, "outermost", side)
    for kind, mark, result in single:
        for i, way in enumerate(result.plane):
            places = [p[i] for p in result.line]
            off = fitted[mark.view].stretch("xyz".index(way), places) if places else 0
            if off > STRETCHED:
                add(mark.name, kind, mark.view, mark.points, "stretched", off=off, way=way)
    for step, result in zip(steps, points.steps, strict=True):
        if result.swerves:
            add(step.name, "step", step.view, step.outline, "swerve")
        if result.hidden:
            add(step.name, "step", step.view, step.outline, "hidden")
    for kind, mark, result in single:
        if result.swerves:
            add(mark.name, kind, mark.view, mark.points, "swerve")
    return found
