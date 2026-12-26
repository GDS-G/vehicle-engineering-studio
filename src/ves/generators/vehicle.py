"""A vehicle from what a studio project holds: its written sizes and its outlines.

Five functions for the vehicle-build job. They refuse only with GeneratorError, whose message a
person can read. Importing this module never loads the CAD kernel.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from pydantic import ValidationError

from ves.assembly import Contract
from ves.buildrules.rules import Rule
from ves.cad.report import CadError
from ves.contracts import VehicleSpec
from ves.generators import build as builder
from ves.generators.blueprint import (
    POINTS,
    SUM_TOLERANCE_MM,
    Blueprint,
    Conflict,
    better_station,
    blueprint_text,
    conflict_ids,
    explain,
    find_conflicts,
)
from ves.generators.body import NO_SIDE_WINDOW
from ves.generators.body_shape import MEASURED
from ves.generators.build import TYRES, GeneratorError
from ves.generators.curves import built_line
from ves.generators.export import ASSEMBLY, GLB, export
from ves.generators.fit import FRONT
from ves.generators.measure import LOOK_MM, NEAR_MM
from ves.generators.outlines import OUTSIDE, side_runs
from ves.generators.ruled import role as role_of
from ves.outline import Outline, half_widths

REPORT_VERSION = "ves.generators.vehicle-report.v1"
SUMMARY_BYTES = 200_000  # The job keeps at most 256 KB.
SPECIFICATION, OUTLINES = "specification", "outlines"
PARTS = {"frame": "Frame", "body": "Body"}
SUBJECT = "subject.json"
NO_REASON = "It was planned and could not be built"
TILT_ERROR = 1.0  # Degrees, for a tilt whose error was not given.
LEAST_TILT_ERROR = 0.1  # No drawing is measured better, also where the error is given as zero.
SIDE, PLAN = "outline:side", "outline:plan"
# Blueprint sizes, the field of the specification that gives them, and how a sentence calls them.
SIZES = {
    "length": ("length_mm", "overall length"),
    "body_width": ("width_mm", "overall width"),
    "height": ("height_mm", "overall height"),
    "wheelbase": ("wheelbase_mm", "wheelbase"),
    "front_overhang": ("front_overhang_mm", "front overhang"),
    "rear_overhang": ("rear_overhang_mm", "rear overhang"),
    "front_track": ("front_track_mm", "front track"),
    "rear_track": ("rear_track_mm", "rear track"),
    "tyre_diameter": ("tyre_diameter_mm", "tyre diameter"),
    "tyre_width": ("tyre_width_mm", "tyre width"),
}
FIELDS = {name: field for name, (field, _) in SIZES.items()} | {
    "construction": "construction",
    "body_type": "body_type",
    "ground_clearance": SIDE,
    "windshield_base.x": SIDE,
    "windshield_base.z": SIDE,
    "a_pillar_top.x": SIDE,
    "a_pillar_top.z": SIDE,
}
CALLED = {name: called for name, (_, called) in SIZES.items()} | {
    "construction": "kind of construction (ladder frame or unibody)",
    "body_type": "body type",
}
STEPS = {
    "wheel-arches": "the wheel openings and housings are",
    "body": "the body is",
    "frame": "the frame is",
    "tunnel": "the tunnel is",
    "side-openings": "the side windows are",
}
NEEDED = ("body_type", "wheelbase", "front_overhang", "rear_overhang", "body_width", "height")
OVERHANG_MM = 10.0  # A drawing this close to a written overhang agrees with it.
OWN_SHARE = 0.95  # Of the time limit. The rest is for whoever stops the build at the limit.
# A plan is no promise that the kernel accepts the body: it can refuse a body whose plan is sound.
PLANNED_ONLY = (
    "The body is planned completely. The CAD kernel checks the finished body only in the build; "
    "if it refuses the body there, the result names it as missing and says why"
)
UNPLANNED = (
    "The outlines could not be made into a body. Check that the side and plan outlines show the "
    "whole vehicle at the right scale, and that no line crosses itself"
)
GLASS_SLOPE = 0.36  # 20 degrees. A hood is flatter, a windshield steeper.
Flat = tuple[float, float]
Progress = Callable[[str, int, int], None]


class Item(Contract):
    """One thing to show. field is a key of the specification, outline:side or outline:plan."""

    code: str
    field: str | None = None
    part: str | None = None
    sentence: str


class VehicleCheck(Contract):
    """What a build would do, without the CAD kernel."""

    buildable: bool  # A build can start and the body is planned. The kernel has not seen it.
    missing: list[Item]  # Not given. Only `buildable` says whether a build can start.
    assumptions: list[Item]
    assumptions_complete: bool
    conflicts: list[Item]
    left_out: list[Item]


# From the project to a blueprint.


def _top(points: list[Flat]) -> Callable[[float], float]:
    """Height of the upper line of a closed side outline."""
    pieces = [(a, b) for a, b in zip(points, [*points[1:], points[0]], strict=True) if a[0] != b[0]]

    def top(x: float) -> float:
        return max(
            a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])
            for a, b in pieces
            if min(a[0], b[0]) <= x <= max(a[0], b[0])
        )

    return top


def _glass(points: list[Flat], front: bool) -> tuple[Flat, Flat] | None:
    """Foot and head of windshield or rear window: the long, steep rise towards the roof."""
    low, high = min(z for _, z in points), max(z for _, z in points)
    peak = max(points, key=lambda p: p[1])[0]
    end = max(x for x, _ in points) if front else min(x for x, _ in points)
    top, sign = _top(points), 1 if front else -1
    line = [end - sign * 10 * i for i in range(1, int(abs(end - peak) / 10))]
    line = [(x, top(x)) for x in line]
    best, run = None, []
    for i in range(3, len(line) - 3):
        slope = (line[i + 3][1] - line[i - 3][1]) / 60
        if slope > GLASS_SLOPE and line[i][1] > low + 0.45 * (high - low):
            run.append(line[i])
            if best is None or run[-1][1] - run[0][1] > best[1][1] - best[0][1]:
                best = run[0], run[-1]
        else:
            run = []
    if best is None or best[1][1] - best[0][1] < 0.12 * (high - low):
        return None
    return best


def _names(outlines: Iterable[Outline]) -> list[tuple[str, Outline]]:
    """A name for each outline; two with the same slug are told apart by their ID."""
    outlines = list(outlines)
    slugs = [o.slug for o in outlines]
    return [
        (o.slug if slugs.count(o.slug) == 1 else f"{o.slug[:80]}-{str(o.outline_id)[:8]}", o)
        for o in outlines
    ]


def _one_each(used: list[tuple[str, Outline]]) -> tuple[list[tuple[str, Outline]], list[dict]]:
    """The first outline for each silhouette and station. Another one is a conflict."""
    kept, found, seen = [], [], {}
    for name, o in used:
        key = (o.use, o.view) if o.use == "silhouette" else (o.use, o.x)
        if o.use in ("silhouette", "section") and key in seen:
            what = (
                f"the {o.view} view" if o.use == "silhouette" else f"the station x = {o.x:.0f} mm"
            )
            detail = f"The outlines {seen[key]} and {name} both show {what}; {seen[key]} is used"
            found.append({"subject": f"outline-{len(found)}-{o.view}", "detail": detail})
            continue
        if o.panel not in (None, "other") and o.closed:
            key = (o.panel, o.view)
            if key in seen:
                what = f"the {o.panel.replace('_', ' ')} in the {o.view} view"
                detail = f"The lines {seen[key]} and {name} both show {what}; one of them is built"
                found.append({"subject": f"outline-{len(found)}-{o.view}", "detail": detail})
        seen.setdefault(key, name)
        kept.append((name, o))
    return kept, found


def _tilt(outline: Outline) -> dict | None:
    """How far its drawing looks down or up. Nobody having measured it does not mean straight."""
    seen = outline.drawing
    if seen is None or seen.tilt_degrees is None:
        return None
    error = TILT_ERROR if seen.tilt_error_degrees is None else seen.tilt_error_degrees
    return {"degrees": seen.tilt_degrees, "error_degrees": max(error, LEAST_TILT_ERROR)}


def _overhangs(spec: VehicleSpec, ends: Flat | None) -> tuple[dict[str, float], list[dict]]:
    """Both overhangs. Length and wheelbase stay as written, and the overhangs give way."""
    front, rear = spec.front_overhang_mm, spec.rear_overhang_mm
    written, found = {"front": front, "rear": rear}, []
    if spec.length_mm is not None and spec.wheelbase_mm is not None:
        both = spec.length_mm - spec.wheelbase_mm
        if None not in (front, rear) and abs(front + rear - both) > SUM_TOLERANCE_MM:
            ratio = ends[0] / sum(ends) if ends else front / (front + rear)
            by = "in the ratio of the side outline" if ends else "in their own ratio"
            way = "lengthened" if both > front + rear else "shortened"
            detail = (
                f"The length is {spec.length_mm:g} mm, but wheelbase plus overhangs give "
                f"{spec.wheelbase_mm + front + rear:g} mm. The overhangs were {way} to fit, {by}"
            )
            off = abs(front + rear - both)
            found.append({"subject": "length", "detail": detail, "apart_mm": off})
            return {"front_overhang": both * ratio, "rear_overhang": both * (1 - ratio)}, found
        if front is None and rear is None and ends:
            front, rear = (both * end / sum(ends) for end in ends)
        elif rear is None and front is not None and front < both:
            rear = both - front
        elif front is None and rear is not None and rear < both:
            front = both - rear
    for name, drawn in zip(written, ends or (), strict=False):
        if written[name] is not None and abs(written[name] - drawn) > OVERHANG_MM:
            detail = (
                f"The {name} overhang is {written[name]:g} mm, but the side outline shows "
                f"{drawn:.0f} mm; the written size is used"
            )
            off = abs(written[name] - drawn)
            found.append({"subject": f"{name}-overhang", "detail": detail, "apart_mm": off})
    return {"front_overhang": front, "rear_overhang": rear}, found


def _impossible_tyres(sizes: dict, dimensions: dict) -> list[tuple[str, str]]:
    """Tyre sizes that cannot be on this vehicle. It is then built as if they were not known."""
    diameter, width, wheelbase = (sizes[n] for n in ("tyre_diameter", "tyre_width", "wheelbase"))
    found, height = [], dimensions.get("height", {}).get("value")
    if diameter is not None:
        for name, limit in (("wheelbase", wheelbase), ("height", height)):
            if limit is not None and diameter >= limit:
                why = (
                    "so front and rear tyre would meet"
                    if name == "wheelbase"
                    else "so it cannot fit"
                )
                text = (
                    f"The tyre diameter of {diameter:g} mm is not below the {name} of {limit:g} mm"
                )
                found.append(("tyre_diameter", f"{text}, {why}. It is not used"))
                break
    tracks = [t for t in (sizes["front_track"], sizes["rear_track"]) if t is not None]
    if width is not None and tracks and width >= min(tracks):
        text = f"The tyre width of {width:g} mm is not below the track of {min(tracks):g} mm"
        found.append(("tyre_width", f"{text}, so left and right tyre would meet. It is not used"))
    return found


def project_blueprint(spec: VehicleSpec, outlines: list[Outline], slug: str) -> Blueprint:
    """The project's sizes and outlines. What neither gives stays unknown, with the reason."""
    used, conflicts = _one_each([(n, o) for n, o in _names(outlines) if o.use != "reference"])
    silhouettes = {o.view: o for _, o in used if o.use == "silhouette"}
    ring = None
    if (side := silhouettes.get("side")) is not None:
        ring = [p for run in side_runs(side).runs for p in built_line(run)]
    half = (spec.wheelbase_mm or 0.0) / 2

    sizes = {name: getattr(spec, field, None) for name, (field, _) in SIZES.items()}
    if spec.track_mm is not None:
        sizes["front_track"] = sizes["rear_track"] = spec.track_mm
    ends = None
    if ring is not None:
        ends = max(x for x, _ in ring) - half, -half - min(x for x, _ in ring)
        if min(ends) <= 0:
            ends = None  # Drawn at a wrong scale or place. The quick check says so.
    overhangs, found = _overhangs(spec, ends)
    conflicts += found
    # What is not written is measured on the outlines, where they show it.
    measured = {}
    if ring is not None:
        measured["ground_clearance"] = max(min(z for _, z in ring), 1.0)
        measured["height"] = max(z for _, z in ring)
        measured["length"] = max(x for x, _ in ring) - min(x for x, _ in ring)
        if spec.length_mm is None and ends:
            measured |= {"front_overhang": ends[0], "rear_overhang": ends[1]}
    if (plan := silhouettes.get("plan")) is not None:
        measured["body_width"] = 2 * max(y for _, y in half_widths(plan.points, plan.corners))
    dimensions = {}
    for name in [*SIZES, "ground_clearance"]:
        written = sizes.get(name)
        value = overhangs[name] if name in overhangs else written
        if value is not None:
            stated = written is not None and abs(value - written) < 0.05
            source, basis = (SPECIFICATION, "stated") if stated else (OUTLINES, "derived")
            dimensions[name] = {"value": value, "source": source, "basis": basis}
        elif name in measured:
            dimensions[name] = {"value": measured[name], "source": OUTLINES, "basis": "derived"}
    for name, detail in _impossible_tyres(sizes, dimensions):
        dimensions.pop(name, None)
        conflicts.append({"subject": name.replace("_", "-"), "detail": detail})
    width = spec.width_mm
    for end in ("front", "rear"):
        track = sizes[f"{end}_track"]
        if None not in (track, width) and track > width:
            detail = (
                f"The {end} track is {track:g} mm, wider than the vehicle with {width:g} mm. "
                "The wheels stand outside the body"
            )
            off = track - width
            conflicts.append({"subject": f"{end}-track", "detail": detail, "apart_mm": off})

    points = {}

    def place(name: str, at: Flat, basis: str):
        points[name] = {
            "x": round(at[0] - half, 1),  # Blueprints begin at the front axle.
            "z": round(at[1], 1),
            "source": OUTLINES,
            "basis": basis,
            "reason": "The side view shows no width",
        }

    if ends and spec.wheelbase_mm is not None:
        glass, basis = _glass(ring, True), "derived"
        if glass is None:
            top, basis = _top(ring), "proposed"
            glass = [(x, top(x)) for x in (half * 0.6, half * 0.25)]
        place("windshield_base", glass[0], basis)
        place("a_pillar_top", glass[1], basis)
        back = _glass(ring, False)
        if back and glass[1][0] - back[1][0] > 300:
            if spec.body_type in ("three_box", "pickup"):
                dimensions["roof_length"] = {
                    "value": glass[1][0] - back[1][0],
                    "source": OUTLINES,
                    "basis": "derived",
                }
            if spec.body_type == "three_box":
                place("backlight_base", back[0], "derived")
            elif spec.body_type == "two_box":
                place("rear_closure_hinge", back[1], "derived")

    lines = {}
    for name, o in used:
        along = o.view in ("side", "plan")
        lines[name] = {
            "source": OUTLINES,
            "basis": "traced",
            "view": o.view,
            "use": o.use,
            "closed": o.closed,
            "x": None if o.x is None else o.x - half,
            "corners": list(o.corners),
            "accuracy_mm": o.accuracy_mm,
            "points": [(a - half, b) if along else (a, b) for a, b in o.points],
            "outline_id": o.outline_id,
            "picture_sha256": o.drawing.sha256 if o.drawing else None,
            "tilt": _tilt(o),
            "panel": o.panel,
        }
    data = {
        "purpose": "preliminary_test",
        "slug": slug,
        "vehicle_id": spec.vehicle_id,
        "construction": spec.construction,
        "body_type": spec.body_type,
        "sources": [
            {"source_id": SPECIFICATION, "kind": "specification", "title": "Vehicle specification"},
            {"source_id": OUTLINES, "kind": "tracing", "title": "Outlines of the project"},
        ],
        "dimensions": dimensions,
        "points": points,
        "outlines": lines,
        "conflicts": conflicts,
    }
    try:
        return Blueprint.model_validate(data)
    except ValidationError as error:
        raise GeneratorError("unusable_project", explain(error)) from None


# What a person reads.


def _item(code: str, sentence: str, field: str | None = None, part: str | None = None) -> Item:
    return Item(code=code, field=field, part=part, sentence=sentence[:500])


def _missing(part: str, step: str, names: Iterable[str]) -> list[Item]:
    """One item for each thing that keeps a part or a step from being made."""
    items, consequence = {}, f"{STEPS.get(step, step.replace('-', ' ') + ' is')} left out"
    for name in names:
        field = FIELDS.get(name)
        if name == "rail_path":
            text = f"The path of the frame rails is not known, so {consequence}"
        elif name in ("rail_width", "rail_height"):
            text = f"The size of the frame rails is not known, so {consequence}"
        elif name == "tunnel_half_width":
            text = f"The width of the floor tunnel is not known, so {consequence}"
        elif name == NO_SIDE_WINDOW:
            text = (
                "No window is drawn in the side view, neither in the body nor in a door, and "
                f"nothing says where one could be, so {consequence}. Draw each one as an opening"
            )
        elif name.partition(".")[0] in POINTS:
            what = POINTS[name.partition(".")[0]]
            text = f"The place of this is not known: {what.lower()}. So {consequence}"
        elif name == OUTSIDE:
            text = f"The outline does not lie on the body, so {consequence}"
        elif name in CALLED:
            text = f"The {CALLED[name]} is not given, so {consequence}"
        elif field == SIDE:
            text = (
                "The ground clearance and the windshield come from the outline of the vehicle in "
                f"the side view. It is missing or shows no windshield, so {consequence}"
            )
        else:
            text = f"Missing: {name}. So {consequence}"
        items[text] = _item("missing", text, field, part)
    return list(items.values())


def _left_out(left: dict[str, list[str]]) -> list[Item]:
    items = []
    for key, names in left.items():
        part, _, step = key.partition(": ")
        if part == "build":
            text = f"The {step.replace('-', ' ')} is missing: {names[0]}"
            items.append(_item("part_missing", text, None, step))
        elif part == "panel":
            why = {
                "open": "is open: its two ends do not meet",
                "front": "is drawn in the front view, and only lines in the side or top view can "
                "become a part so far",
                "rear": "is drawn in the rear view, and only lines in the side or top view can "
                "become a part so far",
            }.get(names[0], "cannot be used: it crosses itself or leaves hardly any panel")
            settle = {
                "open": ". Draw one closed line, or in the top view the left half from the centre "
                "plane to the centre plane",
                "front": ". A window inside it is cut into the body",
                "rear": ". A window inside it is cut into the body",
            }.get(names[0], ". Draw one closed line")
            text = f"The panel line {step} {why}. So no part is made from it, and the skin stays "
            items.append(_item("panel_left_out", f"{text}closed there{settle}"))
        elif part == "outline":
            text = (
                "No outline is drawn in the top view, so nobody knows how nose and tail are "
                "rounded and where the vehicle is narrower. A plain shape is used"
            )
            items.append(_item("missing", text, PLAN, "body"))
        elif part == "view":
            items.append(_item("view_left_out", names[0], None, "body"))
        elif part == "check":
            items.append(
                _item("not_measured", f"Not measured: {step}. Needed: {', '.join(names)}", SIDE)
            )
        else:
            items += _missing(part, step or part, names)
    return items


def _conflict_item(conflict: Conflict, blueprint: Blueprint) -> Item:
    subject, field = conflict.subject, None
    for name, target in (
        ("length", "length_mm"),
        ("width", "width_mm"),
        ("height", "height_mm"),
        ("side", SIDE),
        ("plan", PLAN),
        ("front-overhang", "front_overhang_mm"),
        ("rear-overhang", "rear_overhang_mm"),
        ("front-track", "front_track_mm"),
        ("rear-track", "rear_track_mm"),
        ("tyre-diameter", "tyre_diameter_mm"),
        ("tyre-width", "tyre_width_mm"),
    ):
        if subject == name or subject.endswith(f"-{name}"):
            field = target
    text = conflict.detail
    section = re.fullmatch("section-(.+)-(side|plan)", subject)
    if section and section[1] in blueprint.traced("section"):
        better = better_station(blueprint, section[1])
        if better is not None:
            # Blueprints count from the front axle, the project from the middle of the axles.
            x = better + (blueprint.size("wheelbase") or 0.0) / 2
            text += f". Side and top view together fit this section best at x = {x:.0f} mm"
    return _item("conflict", text, field)


def _measured_items(blueprint: Blueprint) -> list[Item]:
    """Values taken from the outlines. They are measured, not written sizes."""
    items = []
    for name, found in blueprint.dimensions.items():
        if found.basis != "derived":
            continue
        called = CALLED.get(name, name.replace("_", " "))
        field = PLAN if name == "body_width" else SIDE
        text = f"{called[:1].upper()}{called[1:]} {found.value:.0f} mm, not written but measured"
        items.append(_item("measured_from_outline", f"{text} on the outline", field))
    foot, head = (blueprint.points.get(n) for n in ("windshield_base", "a_pillar_top"))
    if foot and head:
        text = f"Windshield from {foot.z:.0f} to {head.z:.0f} mm above the ground"
        if foot.basis == "derived":
            text += ", found on the side outline by its slope"
            if any(not line.corners for line in blueprint.traced("silhouette", "side").values()):
                text += ". Mark the corners at the glass to place it exactly"
            items.append(_item("measured_from_outline", text, SIDE))
        elif foot.basis == "proposed":
            text += ". The side outline shows no clear windshield, so a plain proportion is used"
            items.append(_item("assumed", text, SIDE, "body"))
    return items


PLACES = {
    "x": ", place along the vehicle",
    "y": ", distance from the centre plane",
    "z": ", height above the ground",
}


def _assumption_items(parts: dict[str, dict]) -> list[Item]:
    items = []
    for part, data in parts.items():
        for a in data["assumptions"]:
            value = f"{a['value']:g}" if isinstance(a["value"], int | float) else a["value"]
            unit = "" if a["unit"] in ("text", "ratio", "") else f" {a['unit']}"
            name, _, axis = a["name"].partition(".")
            name = name.replace("_", " ").replace("-", " ") + PLACES.get(axis, "")
            text = f"{name[:1].upper()}{name[1:]}: {value}{unit}. {a['reason']}"
            measured = a["reason"].startswith(MEASURED)
            code, field = ("measured_from_outline", SIDE) if measured else ("assumed", None)
            items.append(_item(code, text, field, part))
    return items


# Checking and building.


def _misplaced(blueprint: Blueprint) -> Item | None:
    """A side outline that does not reach past both axles was drawn at a wrong scale or place."""
    wheelbase = blueprint.size("wheelbase")
    for line in blueprint.traced("silhouette", "side").values():
        xs = [x for x, _ in line.points]
        if wheelbase and not (max(xs) > 0 and min(xs) < -wheelbase):
            half = wheelbase / 2
            text = (
                f"The side outline runs from {max(xs) + half:.0f} to {min(xs) + half:.0f} mm, but "
                f"the axles lie at {half:.0f} and {-half:.0f} mm, so it does not cover both. "
                "Check its scale, and that its origin lies midway between the axles"
            )
            return _item("outline_misplaced", text, SIDE, "body")
    return None


def _basic_gaps(blueprint: Blueprint) -> list[Item]:
    """What the body cannot do without."""
    names = [
        n
        for n in NEEDED
        if (blueprint.body_type if n == "body_type" else blueprint.size(n)) is None
    ]
    glass = [blueprint.coordinate(p, "x") for p in ("windshield_base", "a_pillar_top")]
    # Without the wheelbase no place can be named; that is its own item.
    unplaced = None in glass and blueprint.size("wheelbase") is not None
    misplaced = _misplaced(blueprint)
    if not misplaced and (blueprint.size("ground_clearance") is None or unplaced):
        names.append("ground_clearance")
    return [misplaced] * bool(misplaced) + _missing("body", "body", names)


def _other_gaps(blueprint: Blueprint) -> list[Item]:
    wheels = [n for n in ("tyre_diameter", "tyre_width", "front_track", "rear_track")]
    wheels = [n for n in wheels if blueprint.size(n) is None]
    items = _missing("body", "wheel-arches", wheels)
    if blueprint.construction is None:
        return items + _missing("frame", "frame", ["construction"])
    if blueprint.construction == "ladder":
        return items
    return items + _missing("frame", "frame", wheels)


def _planned(blueprint: Blueprint, rules: Iterable[Rule] = ()) -> builder.Plan:
    try:
        return builder.plan(blueprint, rules=rules)
    except (ValueError, ArithmeticError, StopIteration, LookupError) as error:
        raise GeneratorError("cannot_be_planned", UNPLANNED) from error


def quick_check(
    blueprint: Blueprint, plan: bool = False, rules: Iterable[Rule] = ()
) -> VehicleCheck:
    """What a build would lack. Only with `plan` are the assumptions complete.

    The answer comes from the plan alone. Whether the kernel accepts the body shows in the build,
    and an assumption says so.
    """
    basic = _basic_gaps(blueprint)
    missing = basic + _other_gaps(blueprint)
    conflicts = [_conflict_item(c, blueprint) for c in find_conflicts(blueprint)]
    assumptions, left_out, buildable = _measured_items(blueprint), missing, not basic
    if buildable:
        # Planning takes well under a second. Without it a build could start that must fail.
        try:
            made = _planned(blueprint, rules)
        except GeneratorError as error:
            missing = [_item(error.code, error.message, SIDE, "body"), *missing]
            buildable = False
        else:
            buildable = "body" in made.recipes
            if buildable:
                assumptions.append(_item("checked_in_build", PLANNED_ONLY, part="body"))
            conflicts = [_conflict_item(c, made.straight) for c in find_conflicts(made.straight)]
            left_out = _left_out(made.left_out())
            if plan:
                assumptions += _assumption_items(made.record()["parts"])
            missing = missing + [i for i in left_out if i not in missing]
    return VehicleCheck(
        buildable=buildable,
        missing=missing,
        assumptions=assumptions,
        assumptions_complete=plan and buildable,
        conflicts=conflicts,
        left_out=left_out,
    )


def unsuitable_folder(purpose: str, folder: Path) -> str | None:
    """Why the output of a build with this purpose must not go into the folder, or None."""
    reason = builder.private_output(purpose, folder / "output")
    return reason and f"{reason}. Choose another folder"


def _nothing(step: str, done: int, total: int) -> None:
    pass


def build_vehicle(
    blueprint: Blueprint,
    output: Path,
    timeout_s: float = builder.DEFAULT_TIMEOUT_S,
    progress: Progress = _nothing,
    rules: Iterable[Rule] = (),
) -> dict:
    """Builds, measures and writes everything into a new, flat folder. Returns the report.

    A part that fails is reported, and the others are still written. Only what makes a build
    impossible from the start is refused. `rules` are those of `ves.buildrules.book.present`; the
    report says which of them shaped the vehicle, and which the generator does not follow.
    """
    # The caller stops everything at timeout_s. Finished parts must be written before that.
    timeout_s *= OWN_SHARE
    deadline = time.monotonic() + timeout_s
    builder.check_purpose(blueprint)
    if gaps := _basic_gaps(blueprint):
        raise GeneratorError("missing_input", " ".join(f"{i.sentence}." for i in gaps)[:1000])
    builder.check_output(blueprint, output)
    rules = list(rules)
    made = _planned(blueprint, rules)
    total = len(made.recipes) + 3
    progress("Planning the parts", 0, total)
    if "body" not in made.recipes:
        items = _left_out(made.left_out())
        raise GeneratorError("nothing_to_build", " ".join(f"{i.sentence}." for i in items)[:1000])
    work = output / "work"
    output.mkdir(parents=True)
    try:
        record = builder.build(
            blueprint,
            work,
            timeout_s,
            rules=rules,
            one_by_one=True,
            deadline=deadline,
            progress=progress,
        )
        report = _report(blueprint, record)
        built = [n for n, b in record["build"].items() if b["result"] == "pass"]
        for name in built:
            shutil.copyfile(work / name / "part.step", output / f"{name}.step")
        if built:
            progress("Writing the assembly and the 3D view", total - 1, total)
            _export(report, {n: work / _brep(n) for n in built}, work, output, deadline)
            subject = _subject(blueprint, record, built, output, report)
            builder.write_json(output / SUBJECT, subject)
            report["files"]["subject"] = SUBJECT
    finally:
        shutil.rmtree(work, ignore_errors=True)
    (output / "blueprint.json").write_text(blueprint_text(blueprint), "utf-8", newline="\n")
    builder.write_json(output / "report.json", report)
    progress("Done", total, total)
    return report


def _subject(
    blueprint: Blueprint, record: dict, built: list[str], output: Path, report: dict | None = None
) -> dict:
    """The built parts and what each of them is, for the check against the build rules.

    Their files lie in vehicle coordinates. Accepted deviations are kept for a vehicle_id, so a
    blueprint without a project goes by its own name. `missing` has every planned part that is not
    there, and `left_out` every place that the build could not state, so that no rule passes for
    something that nobody could look at.
    """
    kinds = {name: panel["kind"] for name, panel in record["panels"].items()}

    def role(name: str) -> str:
        return role_of(kinds[name]) if name in kinds else name

    parts = []
    for name in built:
        file = f"{name}.step"
        parts.append(
            {
                "name": name,
                "role": role(name),
                "file": file,
                "sha256": "sha256:" + hashlib.sha256((output / file).read_bytes()).hexdigest(),
            }
        )
    missing = [
        {"name": p["name"], "role": role(p["name"]), "reason": (p["message"] or NO_REASON)[:2000]}
        for p in (report or {}).get("parts", [])
        if not p["built"]
    ]
    # A panel line from which no part could be made: the part was drawn, so it was planned.
    taken = {*built, *(p["name"] for p in missing)}
    for key, why in record.get("left_out", {}).items():
        name = key.removeprefix("panel: ")
        if key.startswith("panel: ") and name not in taken:
            line = blueprint.outlines.get(name)
            [item] = _left_out({key: why})
            reason = f"{item.sentence}."
            missing.append({"name": name, "role": role_of(line and line.panel), "reason": reason})
    return {
        "schema_version": "ves.buildrules.subject.v1",
        "vehicle": str(blueprint.vehicle_id or blueprint.slug),
        "parts": parts,
        "missing": missing,
        "places": record.get("places", []),
        "left_out": record.get("places_left_out", []),
    }


def _brep(part: str) -> str:
    return f"{part}/part.brep"


def _export(report: dict, parts: dict, work: Path, output: Path, deadline: float) -> None:
    try:
        export(parts, work, max(deadline - time.monotonic(), 1.0))
    except CadError as error:
        text = f"The assembly and the 3D view could not be written: {error.message}"
        report["checks"].append(_check_item("export", "fail", text))
        report["result"] = "fail"
        return
    for name, role in ((ASSEMBLY, "assembly"), (GLB, "glb")):
        shutil.move(work / name, output / name)
        report["files"][role] = name


# The report.


def _check_item(code: str, result: str, sentence: str, part=None, field=None) -> dict:
    return _item(code, sentence, field, part).model_dump() | {"result": result}


def _number(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".rstrip("0").rstrip(".") if abs(value) < 1e6 else f"{value:.3g}"


def _measured(check: dict) -> str:
    """The measured value with as many digits as show on which side of its limit it lies.

    1861.04 against a limit of 1861 would read as 1861, which looks like a pass.
    """
    value, limits = check["measured"], []  # The ends of what is allowed.
    wanted, tolerance = check.get("expected"), check.get("tolerance")
    if isinstance(wanted, int | float) and isinstance(tolerance, int | float):
        limits += [wanted - tolerance, wanted + tolerance]
    if isinstance(check.get("at_least"), int | float):
        limits.append(check["at_least"])
    for digits in (1, 2, 3):
        shown = round(value, digits)
        if all((shown > e) == (value > e) and (shown < e) == (value < e) for e in limits):
            break
    return _number(value, digits)


def _describe(check: dict, blueprint: Blueprint, names=PARTS) -> dict:
    """The check of the generator with a part, a code and one sentence."""
    title, result = check["check"], check["result"]
    part, _, text = title.partition(": ")
    if part not in names:
        part, text = None, title
    word = {"pass": "Good", "fail": "Failed", "not_measured": "Not measured"}[result]
    sentence = f"{word}: {text}"
    unit = "" if "overlap" in text or "control" in text else " mm"
    if check.get("measured") == -LOOK_MM and "distance to" in text:
        sentence += f": the body has no skin within {LOOK_MM:.0f} mm of the drawn place"
    elif isinstance(check.get("measured"), int | float):
        sentence += f" is {_measured(check)}{unit}"
        for key, before in (("expected", "expected"), ("at_least", "at least")):
            if isinstance(check.get(key), int | float):
                sentence += f", {before} {_number(check[key])}{unit}"
        if isinstance(check.get("tolerance"), int | float):
            sentence += f", limit {_number(check['tolerance'])}{unit}"
    if "asked" in check:
        sentence += f": asked {_number(check['asked'])} mm, used {_number(check['used'])} mm"
    if "largest_sideways_distance" in check:
        away = _number(check["largest_sideways_distance"])
        sentence += f"; their edges differ by up to {away} mm"
    if "places" in check:
        sentence += f" ({check['places_measured']} of {check['places']} places"
        if beside := check.get("places_beside_openings"):
            sentence += f", {beside} of them beside openings"
        sentence += ")"
    at = check.get("at") or check.get("seam_at")
    if at and result == "fail":
        named = (f"{a} {_number(v)}" for a, v in zip("xyz", at, strict=True) if v is not None)
        sentence += f", at {', '.join(named)}"
    if result != "pass" and check.get("reason"):
        sentence += f". {check['reason']}"
    field = None
    for view, target in (("side", SIDE), ("plan", PLAN)):
        if any(f" the {name} outline" in text for name in blueprint.traced("silhouette", view)):
            field = target
    code = re.sub(r"[^a-z]+", "-", re.split(r", (?:least|worst|average|largest)", text)[0].lower())
    return _check_item(code.strip("-")[:80] or "check", result, sentence, part, field)


def _views(blueprint: Blueprint, record: dict) -> list[dict]:
    """How far the body is from each outline that shapes it."""
    checks = {c["check"]: c for c in record.get("checks", [])}
    found = []
    for name, line in blueprint.outlines.items():
        if line.use not in ("silhouette", "section"):
            continue
        label = (
            f"body: distance to the {name if line.view in ('front', 'rear') else line.view} outline"
        )
        average, largest = (checks.get(f"{label}, {w}", {}) for w in ("average", "largest"))
        shown = average or checks.get(label, {})
        total, measured = shown.get("places"), shown.get("places_measured", 0)
        found.append(
            {
                "view": line.view,
                "outline": str(line.outline_id) if line.outline_id else name,
                "average_mm": average.get("measured"),
                "largest_mm": largest.get("measured"),
                "places": total,
                "not_measured": None if total is None else total - measured,
                "overlap": None,
                "depth_picture": None,
            }
        )
    return found


def _report(blueprint: Blueprint, record: dict) -> dict:
    left_out = _left_out(record["left_out"])
    titles = PARTS | {name: panel["title"] for name, panel in record["panels"].items()}
    checks = [_describe(c, blueprint, titles) for c in record.get("checks", [])]
    if "measuring_failed" in record:
        text = f"The parts could not be measured: {record['measuring_failed']}"
        checks.append(_check_item("measuring", "fail", text))
    # A gap must never read as passed, so each one is also a check without a result.
    checks += [
        i.model_dump() | {"result": "fail" if i.code == "part_missing" else "not_measured"}
        for i in left_out
    ]
    parts = []
    for name, title in titles.items():
        built = record["build"].get(name)
        own = [c for c in checks if c["part"] == name]
        good = built is not None and built["result"] == "pass"
        if built is None:
            result, message = "incomplete", None
            message = " ".join(f"{i.sentence}." for i in left_out if i.part == name) or None
        elif not good:
            result, message = "fail", next(iter(record["left_out"][f"build: {name}"]))
        else:
            results = {c["result"] for c in own}
            gaps = [i for i in left_out if i.part == name]
            result = "incomplete" if gaps or "not_measured" in results else "pass"
            result = "fail" if "fail" in results else result
            message = " ".join(f"{i.sentence}." for i in gaps) or None
        parts.append(
            {
                "name": name,
                "title": title,
                "built": good,
                "files": {"step": f"{name}.step" if good else None},
                "result": result,
                "message": message,
                "checks": len(own),
                "depth_source": None,
            }
        )
    changed = [
        _item(
            "changed",
            f"{c['name'].replace('_', ' ')}: {_number(c['given'])} mm given, "
            f"{_number(c['used'])} mm used. {c['reason']}",
            FIELDS.get(c["name"]),
            part,
        ).model_dump()
        for part, data in record["parts"].items()
        for c in data["changed"]
    ]
    # The record counts lengths from the front axle, the project from the middle of the axles.
    middle = (blueprint.size("wheelbase") or 0.0) / 2
    for m in record["moved_to_written_sizes"]:
        shift = middle if m["place"] in ("nose", "tail") else 0.0
        size = CALLED.get(m["size"], m["size"].replace("_", " "))
        size = size if m["size"] == FRONT else f"written {size}"
        text = (
            f"{m['outline'].replace('-', ' ')}, {m['place']}: drawn at "
            f"{_number(m['drawn_mm'] + shift)} mm, moved to {_number(m['used_mm'] + shift)} mm "
            f"to meet the {size} (scale {m['scale']:.4f})"
        )
        if m["asked_mm"] is not None:
            text += (
                f". It shows {_number(m['asked_mm'])} mm there, more than the vehicle has; the "
                "full width of the vehicle limits it"
            )
        field = {"plan": PLAN, "side": SIDE}.get(m["view"])
        changed.append(_item("moved_to_written_size", text, field, "body").model_dump())
    seen = record["side_view_tilt"]
    if seen and seen["corrected"]:
        name = seen["outline"].replace("-", " ")
        text = (
            f"{name}: seen {_number(seen['degrees'])} degrees from "
            f"above or below, give or take {_number(seen['error_degrees'])}. Heights moved up to "
            f"{seen['top_mm']:.0f} mm at the top and {seen['bottom_mm']:.0f} mm at the bottom, "
            f"and the line by up to {seen['smoothed_mm']:.1f} mm more to make it smooth"
        )
        changed.append(_item("side_view_tilt", text, SIDE, "body").model_dump())
    assumed = _measured_items(blueprint) + _assumption_items(record["parts"])
    return {
        "schema_version": REPORT_VERSION,
        "vehicle": blueprint.slug,
        "purpose": blueprint.purpose,
        "result": record["result"],
        "parts": parts,
        "checks": checks,
        "left_out": [i.model_dump() for i in left_out],
        "assumptions": [i.model_dump() for i in assumed],
        "changed": changed,
        "conflicts": [
            _conflict_item(c, blueprint).model_dump() | {"id": ident}
            for ident, c in conflict_ids([Conflict(**c) for c in record["conflicts"]])
        ],
        "rules_used": record["rules_used"],
        "rules_not_followed": record["rules_not_followed"],
        "concerns": record["concerns"],
        "not_modelled": not_modelled(record),
        "views": _views(blueprint, record),
        "files": {
            "assembly": None,
            "glb": None,
            "report": "report.json",
            "blueprint": "blueprint.json",
        },
        "details": record,
    }


def not_modelled(record: dict) -> list[dict]:
    """What the generator does not make yet, with the parts that hang loose without it.

    `waits_for` is the role that the missing part will have. Each loose part has its distance from
    the nearest other part, or null if that is not known. Only what this build leaves loose counts.
    """
    near: dict[str, list[float]] = {}
    for pair, value in record.get("measured", {}).get("pairs", {}).items():
        parts = pair.split("/")
        if not any(p.startswith("misplaced-") for p in parts):
            for part in parts:
                near.setdefault(part, []).append(value["gap_mm"])
    built = [n for n, b in record["build"].items() if b["result"] == "pass"]
    kinds = (
        (
            "mounts",
            "Body mounts",
            "No mounts are built yet, so the frame lies below the body without touching it",
            "body-mount",
            ["frame"] if "frame" in built and len(built) > 1 else [],
        ),
        (
            "wheel-hubs",
            "Wheel hubs and suspension",
            "No hubs and no suspension are built yet, so nothing holds the wheels",
            "wheel-hub",
            [t for t in TYRES if t in near],
        ),
    )
    found = []
    for name, title, reason, role, parts in kinds:
        loose = []
        for part in parts:
            gap = min(near.get(part, [NEAR_MM]))
            if gap > 0:
                known = round(gap, 2) if gap < NEAR_MM else None
                loose.append({"part": part, "gap_mm": known})
        if loose:
            texts = {"name": name, "title": title, "reason": reason}
            found.append(texts | {"waits_for": [role], "unattached": loose})
    return found


def summary(report: dict) -> dict:
    """The report without its raw numbers, short enough for the job list."""
    found = {k: v for k, v in report.items() if k != "details"}
    # The things that went wrong come first, so that a shortened list still has them.
    rank = {"fail": 0, "not_measured": 1, "pass": 2}
    found["checks"] = sorted(found["checks"], key=lambda c: rank[c["result"]])
    found["shortened"] = {}
    for key in ("assumptions", "changed", "conflicts", "left_out", "checks", "concerns"):
        size = len(json.dumps(found))  # As the job writes it, with escaped letters.
        if size <= SUMMARY_BYTES:
            break
        items = found[key]
        own = len(json.dumps(items))
        share = max(1 - (size - SUMMARY_BYTES) / max(own, 1), 0.0)
        kept = math.floor(len(items) * share * 0.9)
        found[key] = items[:kept]
        found["shortened"][key] = len(items) - kept
    return found
