"""Everything that is marked by hand, measured on the same fitted pictures."""

from __future__ import annotations

from .concerns import find_concerns
from .guided import fit_marked, measure_marks, snap_marks, straighten
from .match import DepthError
from .ridges import find_ridges
from .seams import find_seams
from .steps import find_steps
from .suggest import find_suggestions


def find_all(
    views,
    marks=(),
    steps=(),
    sizes=None,
    agreement_mm=0.0,
    stations=(),
    stated=(),
    ridges=(),
    lights=(),
    seams=(),
):
    """The result, what was found at each mark, and the other lines to show."""
    names = [m.name for group in (marks, steps, ridges, seams) for m in group]
    if len(set(names)) != len(names):
        raise DepthError("Marks, steps, ridges and seams need different names")
    known, fitted, edges = fit_marked(views, sizes, agreement_mm, stations)
    snaps = snap_marks(marks, fitted, edges)
    known, fitted = straighten(marks, snaps, known, fitted, stated)
    points, snaps = measure_marks(marks, snaps, known, fitted)
    found, shown = find_steps(steps, fitted, edges, agreement_mm)
    pressed, more = find_ridges(ridges, lights, fitted, edges, agreement_mm)
    gaps, last = find_seams(seams, fitted, edges, agreement_mm)
    points = points.model_copy(update={"steps": found, "ridges": pressed, "seams": gaps})
    concerns = find_concerns(points, marks, steps, ridges, fitted, seams)
    change = {"concerns": concerns, "suggestions": find_suggestions(marks, snaps, fitted, edges)}
    return points.model_copy(update=change), snaps, shown + more + last
