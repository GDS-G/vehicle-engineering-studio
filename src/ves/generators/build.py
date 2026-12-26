"""Blueprint to recipes, and recipes to checked solids."""

from __future__ import annotations

import json
import math
import tempfile
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import get_args
from uuid import UUID, uuid5

from ves.buildrules.rules import Rule
from ves.cad.recipe import Recipe
from ves.cad.report import CadError
from ves.cad.worker import load_recipe, run_recipe
from ves.generators import body as body_generator
from ves.generators import body_shape, outlines, panels, skin, square
from ves.generators import frame as frame_generator
from ves.generators import places as rule_places
from ves.generators.accents import outward
from ves.generators.blueprint import (
    Blueprint,
    PlacedBlueprint,
    blueprint_text,
    drawn_sizes,
    find_conflicts,
    placed,
)
from ves.generators.body_shape import ARCH_MM
from ves.generators.concerns import concerns
from ves.generators.fit import WRITTEN, Moved, fitted
from ves.generators.inputs import GeneratorError, Inputs, MissingInput
from ves.generators.measure import LOOK_MM, MESH_MM, NO_GAP, measure
from ves.generators.ruled import Rules, role
from ves.generators.tilt import Straightened, straightened

REPORT_VERSION = "ves.generators.report.v1"
GENERATOR_VERSION = "1"
NAMESPACE = UUID("5a3f3f0e-0f0b-5b0c-9a53-6f6d1c0a7e26")
DEFAULT_TIMEOUT_S = 600.0
SIZE_TOLERANCE_MM = 3.0
WRITTEN_TOLERANCE_MM = 1.0  # Of a traced body against a written size.
SURFACE_TOLERANCE_MM = 5.0  # Between sections, a loft may leave the feature lines this far.
WAVE_MM = 3.0  # Highest wave between stations that the blueprint does not have.
MIRROR_MM = 0.05
LEAST_FLANGE_MM = 5.0  # Of the 10 mm that are planned.
FLANGE_DEPTH_MM = 10.0  # The built skin runs up to a few millimetres beside the planned one.
CORNER_TOLERANCE_MM = 1.0
SHEET_TOLERANCE_MM = 0.1
BUILDER = panels.BUILDER
NO_BODY = panels.NO_BODY
TYRES = tuple(f"tyre-{end}-{side}" for end in ("front", "rear") for side in ("left", "right"))
TOUCH_MM = 0.05  # Parts that belong together lie no further apart than this,
TOUCH_MM3 = 10.0  # and share no more than the rounding of the kernel.
SEEN_FROM_MM = 5.0
STEP_TOLERANCE_MM = 0.5  # Two neighbours must be flush.
CHANGE_LIMIT_MM = 100.0  # A blueprint value changed by more is no longer that blueprint's vehicle.
OUTLINE_AVERAGE_MM = 2.0
OUTLINE_LARGEST_MM = outlines.OUTLINE_CLOSE_MM
LEAST_WALL_MM = 20.0  # The body is planned with 30 mm; no cavity or opening may leave less.
OPENING_MM = 40.0  # The middle of a window must be at least this far from the body,
OPENING_SHARE = 0.8  # or this share of the way to its own edge.
LEAST_PLACES = 0.5  # Of the side and plan outline. With fewer measured there is no result.
LEAST_SECTION = 0.25  # The same for a section, which doors and arches cut away more often.
UNEVEN_MM = 15.0  # Left and right half of a traced window may differ by this much.
MINIMUM_OVERLAP_MM3 = 1000.0  # A control must find at least this much.


REASONS = {
    "invalid_solid": "its shape came out broken",
    "self_intersection": "its surfaces cross each other",
    "empty_result": "nothing was left of it after the cuts",
    "too_complex": "its shape has too many details",
    "timeout": "it took too long to build",
    "cancelled": "the build was stopped",
}

# A drawing cannot cause these.
OWN_FAULTS = {"invalid_recipe", "invalid_request", "invalid_report", "output_exists"}


CHANGED = {
    "centroid_mm": ("its centre moved by", " mm"),
    "bounds_mm": ("its size changed by", " mm"),
    "volume_relative": ("its volume changed by a share of", ""),
    "area_relative": ("its surface changed by a share of", ""),
}


def _changed_by_its_file(message: str) -> str:
    key, _, rest = message.partition(" deviates by ")
    value, _, limit = rest.partition("; limit ")
    how = ""
    if key in CHANGED and limit:
        what, unit = CHANGED[key]
        how = f": {what} {float(value):.6f}{unit}, limit {float(limit):.6f}{unit}"
    return (
        f"writing it to its file and reading it back changed it{how}. This is a fault of the "
        "program that makes the shapes. Another design can avoid it, but none is sure to"
    )


def in_words(error: CadError) -> str:
    """Why a part is missing, for a person who does not know the kernel. The plan keeps its own
    message. A line or profile that cannot be used is said by the kernel in plain words already."""
    if error.code in OWN_FAULTS:
        at = f", step {error.step_id}" if error.step_id else ""
        return (
            "the program asked for a shape in a way that cannot work. That is a fault of the "
            f"program, not of the drawings ({error.code}{at})"
        )
    if error.code == "roundtrip_mismatch":
        return _changed_by_its_file(error.message)
    if error.code.startswith("invalid_") and error.code != "invalid_solid":
        return "one of its lines or profiles cannot be used"
    return REASONS.get(error.code, "the program that makes the shapes could not finish it")


@dataclass
class Plan:
    """What one blueprint gives, before any geometry is built."""

    blueprint: Blueprint  # As given, with its own origin.
    placed: PlacedBlueprint  # Fitted to the written sizes, in the project frame like all below.
    moved: list[Moved] = field(default_factory=list)  # What the written sizes changed.
    recipes: dict[str, dict] = field(default_factory=dict)
    inputs: dict[str, Inputs] = field(default_factory=dict)
    failed: dict[str, list[str]] = field(default_factory=dict)  # Part to its missing inputs.
    body: body_shape.BodyShape | None = None
    frame: frame_generator.FrameShape | None = None
    panels: dict[str, tuple[panels.Seam, int]] = field(default_factory=dict)  # Part to line, side.
    straight: Blueprint | None = None  # As given, with a tilted side view corrected.
    no_section: outlines.Traced | None = None  # The body whose widths gave no section outline.
    # Views from the front or rear that are left out: the view, and where it is far off.
    unused: dict[str, tuple[str, outlines.Place]] = field(default_factory=dict)
    tilt: Straightened | None = None
    rules: Rules = field(default_factory=Rules)

    def left_out(self) -> dict[str, list[str]]:
        """Parts and steps that a complete vehicle needs, with what is missing for each."""
        found = dict(self.failed)
        if self.body is not None:
            if self.body.traced is not None and not self.placed.traced("silhouette", "plan"):
                found["outline: plan"] = ["a silhouette in the top view"]
            for name, line in sorted(self.placed.traced("panel").items()):
                if line.view not in ("side", "plan"):
                    found[f"panel: {name}"] = [line.view]
                elif line.panel is not None and not line.closed:
                    found[f"panel: {name}"] = ["open"]
            found |= {f"panel: {seam.name}": ["unusable"] for seam in self.body.unusable}
        for part, inputs in self.inputs.items():
            if part not in self.failed:
                found |= {f"{part}: {s.step}": s.missing for s in inputs.skipped if s.needed}
        for name, (view, place) in self.unused.items():
            found[f"view: {name}"] = [" ".join(outlines.unused_view(name, view, place))]
        return found

    def record(self) -> dict:
        parts = {}
        for name, inputs in self.inputs.items():
            parts[name] = {
                "generated": name in self.recipes,
                "missing": self.failed.get(name, []),
                "used": dict(sorted(inputs.used.items())),
                "changed": [c.model_dump() for c in inputs.changed],
                "assumptions": [a.model_dump() for a in inputs.assumptions],
                "skipped": [s.model_dump() for s in inputs.skipped],
            }
        if self.body is not None:
            parts["body"]["feature_lines"] = {
                name: {
                    "origin": "outline"
                    if self.body.traced
                    else self.blueprint.feature_lines[name].basis
                    if line.traced
                    else "assumed",
                    "crease": line.crease,
                }
                for name, line in self.body.lines.items()
            }
            if (traced := self.body.traced) is not None:
                parts["body"]["outline_corners"] = {
                    "traced": [list(p) for p in traced.marked],
                    "derived": [list(p) for p in traced.derived],
                }
            parts["body"]["closed_over"] = outlines.closed_over(self.body, self.blueprint.body_type)
            parts["body"]["regions"] = {k: list(v) for k, v in body_shape.REGIONS.items()}
        return {
            "schema_version": REPORT_VERSION,
            "generator_version": GENERATOR_VERSION,
            "purpose": self.blueprint.purpose,
            "vehicle": self.blueprint.slug,
            "frame": "X forward, Y left, Z up, mm; origin on the ground midway between the axles",
            "conflicts": [c.model_dump() for c in find_conflicts(self.straight or self.blueprint)],
            "not_imported": self.blueprint.not_imported,
            "moved_to_written_sizes": [asdict(m) for m in self.moved],
            "panels": {
                part: {
                    "title": seam.title(side),
                    "outline": seam.name,
                    "view": seam.view,
                    "kind": seam.kind,
                }
                for part, (seam, side) in self.panels.items()
            },
            "rules_used": self.rules.used(),
            "rules_not_followed": self.rules.not_followed(),
            "side_view_tilt": self.tilt and asdict(self.tilt),
            "left_out": self.left_out(),
            "parts": parts,
        }


def _recipe(blueprint: Blueprint, part: str, inputs: Inputs, steps: list[dict]) -> dict:
    parameters = {k: round(v, 4) for k, v in sorted(inputs.used.items())}
    parameters |= {f"changed.{c.name}": c.used for c in inputs.changed}
    parameters |= {f"assumed.{a.name}": a.value for a in inputs.assumptions}
    note = (
        "SYNTHETIC blueprint with invented sizes."
        if blueprint.purpose == "synthetic_test"
        else "PRELIMINARY blueprint. Not approved for production."
    )
    family = {"frame": f"{blueprint.construction}-frame", "body": "master-body"}
    return {
        "schema_version": "ves.cad.recipe.v1",
        "purpose": blueprint.purpose,
        "part_id": str(uuid5(NAMESPACE, f"{blueprint.slug}/{part}")),
        "slug": f"{blueprint.slug[:80]}-{part}",
        "family": family.get(part, "outer-panel"),
        "provenance": f"{note} ves.generators {GENERATOR_VERSION}; see the generator report.",
        "parameters": parameters,
        "steps": steps,
    }


def _traced(fit: Blueprint):
    """The body that a fitted blueprint gives, and that blueprint in the project frame."""
    there = placed(fit)
    try:
        body = body_shape.shape(Inputs(there))
    except MissingInput:
        return None  # Planning the body says what is missing.
    return body.traced and (body.traced, there)


def plan(blueprint: Blueprint, relief: dict | None = None, rules: Iterable[Rule] = ()) -> Plan:
    """Pure Python. A part whose inputs are missing is left out and says what it needs.

    `relief` is what `looked` found of the built skin along the panel lines, `rules` are the build
    rules that count, as `ves.buildrules.book.present` gives them.
    """
    rules = tuple(rules)
    active = Rules(rules, str(blueprint.vehicle_id or blueprint.slug))
    straight, tilt = blueprint, None
    try:
        straight, tilt = straightened(blueprint, _traced)
        fit, moved = fitted(straight)
    except ValueError:
        fit, moved = straight, []  # The outline cannot be read; planning the body says why.
    result = Plan(blueprint, placed(fit), moved, straight=straight, tilt=tilt, rules=active)
    for part in ("frame", "body"):
        inputs = result.inputs[part] = Inputs(result.placed)
        inputs.relief, inputs.rules = relief or {}, active
        try:
            inputs.axles(part)  # Without the wheelbase nothing can be placed in a project.
            if part == "frame":
                result.frame, steps = frame_generator.recipe_steps(inputs)
            else:
                result.body, steps = body_generator.recipe_steps(inputs)
                if (missed := square.fit(result.body, steps)) > square.MISSED_MM[0]:
                    why = "The body needs so many points that its cuts leave their lines this far"
                    inputs.assume("cuts_leave_their_lines_by", missed, why)
        except MissingInput as error:
            result.failed[part] = error.missing
            inputs.skip(error.step, error.missing)
            if isinstance(error, outlines.NoSection):
                result.no_section = error.traced
            continue
        result.recipes[part] = _recipe(blueprint, part, inputs, steps)
    if (rest := _without_front_view(result, relief, rules)) is not None:
        return rest
    seams, added = (result.body.seams, result.body.added) if "body" in result.recipes else ([], [])
    # The bar comes first, because nobody chose its name.
    for name, called in panels.named(
        [*added, *seams], {"frame", "body", "assembly", *TYRES}
    ).items():
        why = f"Another part is called {name}, so the part from this outline is called {called}"
        result.inputs["body"].assume(f"{name}_part_name", called, why, unit="name")
    for seam in [*seams, *added]:
        for side in seam.sides:
            part = seam.part(side)
            inputs = result.inputs[part] = Inputs(result.placed)
            steps = panels.recipe_steps(inputs, result.body, seam, side)
            result.panels[part] = seam, side
            result.recipes[part] = _recipe(blueprint, part, inputs, steps)
    active.built({role(seam.kind) for seam in seams})
    return result


def _without_front_view(failed: Plan, relief: dict | None, rules: tuple[Rule, ...]) -> Plan | None:
    """The plan without the view from the front or rear that cost the body, if the rest gives one.

    That view sets the widths of the whole body. Where it is far from plan outline and sections,
    the widths at one station can give no outline at all. A drawing that cannot be used must not
    cost the body, so the view is left out, and the plan says which and where it is far off.
    """
    traced, given = failed.no_section, failed.blueprint
    if traced is None or traced.face is None:
        return None
    views = [n for v in ("front", "rear") for n in failed.placed.traced("silhouette", v)]
    name, line = views[0], given.outlines[views[0]]
    kept = {n: o for n, o in given.outlines.items() if n != name}
    rest = plan(given.model_copy(update={"outlines": kept}), relief, rules)
    if "body" not in rest.recipes:
        return None
    rest.blueprint = given
    rest.unused = {name: (line.view, traced.furthest_from_front())} | rest.unused
    return rest


def check_purpose(blueprint: Blueprint):
    allowed = get_args(Recipe.model_fields["purpose"].annotation)
    if blueprint.purpose not in allowed:
        raise GeneratorError(
            "purpose_refused",
            f"The CAD kernel accepts only {', '.join(allowed)} recipes, not {blueprint.purpose}",
        )


def check_output(blueprint: Blueprint, output: Path):
    """Drawings and sizes of real vehicles must never reach a repository by accident."""
    if output.exists():
        raise GeneratorError("output_exists", f"{output.name} already exists; use a new path")
    if reason := private_output(blueprint.purpose, output):
        raise GeneratorError("private_output", reason)


def private_output(purpose: str, output: Path) -> str | None:
    """Why this place is refused for what is built from such a blueprint, or None."""
    if purpose == "synthetic_test":
        return None
    if any((folder / ".git").exists() for folder in output.resolve().parents):
        return "Output from a real blueprint must stay outside any Git checkout"
    return None


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")


def write_plan(made: Plan, output: Path) -> dict:
    check_output(made.blueprint, output)
    output.mkdir(parents=True)
    (output / "blueprint.json").write_text(blueprint_text(made.blueprint), "utf-8", newline="\n")
    for name, recipe in made.recipes.items():
        write_json(output / f"{name}-recipe.json", recipe)
    record = made.record()
    write_json(output / "plan.json", record)
    return record


def _tyres(made: Plan) -> dict[str, dict]:
    try:
        found = body_generator.wheels(Inputs(made.placed))
    except MissingInput:
        return {}
    return {
        f"tyre-{w.name}": {
            "centre": [w.x, w.centre_y, w.radius],
            "radius": w.radius,
            "width": w.width,
        }
        for w in found
    }


ON_PANEL_MM = 60.0  # A drawn place further from the planned skin does not lie on the panel.
END_MM = 250.0  # The rounded nose and tail cut the lines off here.


def _clear(made: Plan, point) -> bool:
    """Whether no wheel arch, rounded end or extra line changes the skin at a point."""
    body = made.body
    if not body.tail + END_MM < point[0] < body.nose - END_MM:
        return False
    return not _blocked(made, point)


def _shown(made: Plan, point) -> bool:
    """The same, but a closed panel shows the skin that its opening takes away."""
    if not made.body.tail + END_MM < point[0] < made.body.nose - END_MM:
        return False
    return _clear(made, point) or bool(_panel_at(made, point, ARCH_MM + 20))


def _blocked(
    made: Plan, point, opening: float | None = outlines.CUT_MARGIN, arch: float = ARCH_MM + 20
) -> str:
    """What changes the skin at a point, or an empty text."""
    body, (x, _, z) = made.body, point
    if opening is not None and outlines.in_opening(body, point, opening):
        return "opening"
    for t in _tyres(made).values():
        room = t["radius"] + arch
        if math.hypot(x - t["centre"][0], max(z - t["centre"][2], 0.0)) < room:
            return "wheel arch"
    lines = made.placed.accent_lines
    near = any(
        math.dist(point, crest) <= lines[name].reach + 80
        for name, crests in body.accents.items()
        for crest in crests
    )
    return "extra line" if near else ""


def _panel_at(made: Plan, point, arch: float) -> str:
    """The panel whose skin has this place, clear of its edges and windows, or an empty text."""
    x, y, z = point
    for part, (seam, side) in made.panels.items():
        if part not in made.recipes or side * y < 0:
            continue
        flat = (x, z) if seam.view == "side" else (x, y)
        if outlines.clearance(flat, seam.ring) > -outlines.CUT_EDGE:
            continue
        if any(outlines.clearance(flat, w) < outlines.CUT_EDGE for w in seam.windows.values()):
            continue
        if math.dist(panels.on_skin(made.body, seam, flat, side or 1), point) > ON_PANEL_MM:
            continue  # Another surface below or behind the panel.
        own = f"opening-{seam.name}"
        if any(c.near(point, outlines.CUT_EDGE) for c in made.body.cuts if c.name != own):
            continue
        return "" if _blocked(made, point, None, arch) else part
    return ""


def _on_roof(body: body_shape.BodyShape, x: float) -> bool:
    end = body.backlight[1][0] if body.backlight else body.tail + END_MM
    return end + 40 < x < body.windshield[1][0] - 40


def _surface_points(made: Plan) -> dict[str, dict]:
    """Places halfway between sections where the skin must meet the feature lines."""
    return {
        n: {
            "part": _panel_at(made, at, ARCH_MM + 20) or "body",
            "at": at,
            "out": list(outward(made.body, at)),
            "along": "",
        }
        for n, at in _line_points(made).items()
        if at
    }


def _unmeasured(made: Plan) -> dict[str, dict]:
    """Lines with places that cannot be measured, because something else changes the skin there."""
    counts: dict[str, dict] = {}
    places = {n: "" if at else "changed skin" for n, at in _line_points(made).items()}
    for name, why in (places | {n: s.why for n, s in _outline_spots(made).items()}).items():
        count = counts.setdefault(name.partition("@")[0], {"places": 0, "not_measured": 0})
        count["places"] += 1
        count["not_measured"] += bool(why)
        if why and name.startswith("outline "):
            count[why] = count.get(why, 0) + 1
    return {name: c for name, c in counts.items() if c["not_measured"]}


def _cut_away(made: Plan, name: str) -> bool:
    """Whether a line on the skin lies in an opening with all its places."""
    line = made.body.panels.get(name) or made.body.accents.get(name)
    return bool(line) and all(outlines.in_opening(made.body, at) for at in line)


def _outline_spots(made: Plan) -> dict[str, outlines.Spot]:
    """Every place of a traced outline, also those that cannot be measured."""
    if made.body.traced is None:
        return {}

    def blocked(at) -> str:
        return _blocked(made, at, outlines.CUT_EDGE, ARCH_MM + 5)

    arches = []
    for t in _tyres(made).values():
        x, room = t["centre"][0], t["radius"] + ARCH_MM + 5
        arches.append((x - room, x + room))
    compared = outlines.comparison(made.placed, made.body, blocked, arches)
    found = {f"outline {n}@{i}": s for n, spots in compared.items() for i, s in spots.items()}
    for name, spot in found.items():
        # A closed hood or door has the skin that its opening takes from the body.
        if spot.why == "opening" and (part := _panel_at(made, spot.at, ARCH_MM + 5)):
            found[name] = replace(spot, why="", part=part)
    return found


def _proposed(made: Plan) -> set[str]:
    """Sections that nobody traced. A body that differs from a guess is not wrong for that."""
    lines = made.placed.traced("section").items()
    return {name for name, line in lines if line.basis == "proposed"}


def _seen_places(made: Plan) -> dict[str, outlines.Seen]:
    """Places of the front and rear outline, against the body as a whole."""
    if made.body is None or made.body.traced is None:
        return {}

    def blocked(at) -> str:
        return _blocked(made, at, outlines.CUT_EDGE, ARCH_MM + 5)

    found = outlines.seen_from_ends(made.placed, made.body, blocked)
    return {f"{name}@{i}": s for name, places in found.items() for i, s in places.items()}


def _seen_checks(made: Plan, measured: dict[str, float | None]) -> list[dict]:
    """The body as a whole against the outlines from the front and the rear."""
    values: dict[str, dict[str, float]] = {}
    places = _seen_places(made)
    for name, place in places.items():
        off = -LOOK_MM if measured.get(name) is None else measured[name] - place.drawn
        off = max(min(off * place.slant, LOOK_MM), -LOOK_MM)
        # An opening may take the widest place away. It can never make the body wider.
        if not place.cut or off > 0:
            values.setdefault(name.partition("@")[0], {})[name] = off
    checks = []
    for outline in sorted({name.partition("@")[0] for name in places}):
        name, found = f"body: distance to the {outline} outline", values.get(outline, {})
        total = sum(n.partition("@")[0] == outline for n in places)
        share = {"places": total, "places_measured": len(found)}
        if len(found) < LEAST_SECTION * total or not found:
            checks.append({"check": name, "result": "not_measured", **share})
            continue
        average = math.fsum(map(abs, found.values())) / len(found)
        checks.append({**_near(f"{name}, average", average, 0.0, OUTLINE_AVERAGE_MM), **share})
        worst = max(found, key=lambda k: abs(found[k]))
        largest = _near(f"{name}, largest", found[worst], 0.0, OUTLINE_LARGEST_MM)
        place = places[worst]
        at = [None, *((place.at, place.drawn) if place.up else (place.drawn, place.at))]
        at = [v if v is None else round(v, 1) for v in at]
        checks.append({**largest, "at": at, "body_is": _side(found[worst]), **share})
    return checks


def _measured_share(counts: dict[str, dict], outline: str) -> tuple[int, int, bool]:
    """Measured places of an outline, all its places, and whether that is enough for a result."""
    count = counts.get(f"outline {outline}")
    if count is None:
        return 0, 0, True
    left = count["places"] - count["not_measured"]
    least = LEAST_PLACES if outline in ("side", "plan") else LEAST_SECTION
    return left, count["places"], left >= least * count["places"]


def _missing_checks(counts: dict[str, dict]) -> dict[str, list[str]]:
    """Lines and outlines that could not be compared, and what that would take."""
    left = {}
    for name, count in counts.items():
        outline = name.removeprefix("outline ")
        if outline in ("side", "plan") and name != outline:
            # These two make the shape. Without them nobody knows whether it is right.
            if not _measured_share(counts, outline)[2]:
                share = f"at least {LEAST_PLACES:.0%} of its places clear of openings and arches"
                left[f"check: {name}"] = [share]
        elif name == outline and count["not_measured"] == count["places"]:
            left[f"check: {name}"] = ["a place clear of arches and extra lines"]
    return left


def _line_points(made: Plan) -> dict[str, list[float] | None]:
    """Every place that belongs to a line; None where it cannot be measured."""
    body, points = made.body, {}
    for x in [(a + b) / 2 for s in body.spans for a, b in zip(s, s[1:], strict=False)]:
        for line in ("lower_crease", "shoulder", "glass_base"):
            at = (x, *body.at(line, x))
            points[f"{line}@{x:.0f}"] = list(at) if _shown(made, at) else None
        if _on_roof(body, x):
            at = [x, 0.0, body.at("centre", x)[1]]
            points[f"roof@{x:.0f}"] = None if outlines.in_opening(body, at) else at
    for name, line in body.panels.items():
        for i, at in enumerate(line):
            points[f"{name}@{i}"] = list(at) if _shown(made, at) else None
    for name, crests in body.accents.items():
        # The ends sink into the skin, so only the middle of an extra line is a fixed place.
        for i in (8, 12, 16):
            inside = body.tail + END_MM < crests[i][0] < body.nose - END_MM
            inside = inside and not outlines.in_opening(body, crests[i])
            points[f"{name}@{i}"] = list(crests[i]) if inside else None
    return points


def _surface_lines(made: Plan) -> dict[str, list]:
    """Rays through the skin, five for each gap between stations, along lines and panels."""
    body, lines = made.body, {}
    for number, span in enumerate(body.spans, 1):
        xs = [a + (b - a) * i / 5 for a, b in zip(span, span[1:], strict=False) for i in range(5)]
        for name in ("side_panel", "shoulder", "top"):
            samples = []
            for x in xs:
                line = name in body.lines
                at = body.at(name, x) if line else body_shape.region_points(body, x)[name]
                point = (x, *at)
                if _clear(made, point) and (name != "top" or _on_roof(body, x)):
                    samples.append([list(point), list(outward(body, point))])
            if len(samples) >= 3:
                lines[f"{name}-{number}"] = samples
    return lines


def _wall_rays(made: Plan) -> dict[str, list]:
    """Rays through the skin along the sides and roof, and straight into the nose and the tail."""
    body, rays = made.body, {}
    for line, samples in _surface_lines(made).items():
        for (x, *rest), direction in samples[::3]:
            rays[f"{line}@{x:.0f}"] = [[x, *rest], direction]
    for end, sign in (("nose", 1), ("tail", -1)):
        tip = body.nose if sign > 0 else body.tail
        near = tip - sign * 150
        low, high = body.at("rocker", near)[1] + 60, body.at("shoulder", near)[1]
        half = body.at("shoulder", near)[0]
        for share in (0.0, 0.35, 0.7):
            for i in range(5):
                z = low + (high - low) * i / 4
                at = [tip - sign * 100, share * half, z]
                if outlines.in_opening(body, at):
                    continue
                rays[f"{end}@{share * half:.0f}, {z:.0f}"] = [at, [float(sign), 0.0, 0.0]]
    for seam in body.seams:
        if seam.view == "side":
            places = panels.flange_places(body, seam)
            rays |= {n: [list(at), list(out)] for n, (at, out) in places.items()}
    return rays


def _covers(made: Plan, parts) -> dict[str, str]:
    """The closed door over each place of a flange, which is the skin that its depth counts from."""
    return {
        name: part
        for part, (seam, side) in made.panels.items()
        if part in parts and seam.view == "side" and side > 0
        for name in panels.flange_places(made.body, seam)
    }


def _stated_points(made: Plan) -> dict[str, dict]:
    bp, points = made.placed, {}
    if made.body.traced is not None:
        return {}  # The outline is what the body follows; differences are listed as changed.
    for name in ("windshield_base", "roof_peak"):
        x, z = bp.coordinate(name, "x"), bp.coordinate(name, "z")
        if None not in (x, z) and "centre" not in bp.feature_lines:
            points[name] = {"part": "body", "at": [x, 0.0, z]}
    foot = [bp.coordinate("a_pillar_base", a) for a in "xyz"]
    if None not in foot and "glass_base" not in bp.feature_lines:
        points["a_pillar_base"] = {"part": "body", "at": foot}
    return points


def _check(name: str, good: bool, **values) -> dict:
    return {"check": name, "result": "pass" if good else "fail", **values}


def _side(value: float) -> str:
    return "too large there" if value > 0 else "too small there"


def _near(name: str, measured: float, expected: float, limit: float) -> dict:
    return _check(
        name,
        abs(measured - expected) <= limit,
        measured=round(measured, 3),
        expected=round(expected, 3),
        tolerance=limit,
    )


def _change_checks(made: Plan) -> list[dict]:
    """Whether the vehicle still has the values of its blueprint, apart from small corrections.

    An outline that was moved to a written size is listed and never a fault: the size counts.
    """
    changed = {c.name: c for inputs in made.inputs.values() for c in inputs.changed}
    return [
        _near(f"blueprint: {name} used as given", c.used, c.given, CHANGE_LIMIT_MM)
        | {"cause": c.cause}
        for name, c in sorted(changed.items())
        # How far down an opening is cut is no measure of the vehicle; it is listed as changed.
        if not (name.startswith("opening-") and name.endswith("_depth"))
    ]


def _size_checks(
    blueprint: Blueprint,
    parts: dict[str, dict],
    taken: tuple[float, float] = (0.0, 0.0),
    outside: Iterable[str] = (),
) -> list[dict]:
    """parts holds what was measured on the mesh of each part, outside names the outer panels.

    taken is what openings in nose and tail take off its length, because the foremost place of a
    rounded nose may lie in the middle of the grille.
    """
    size, checks = blueprint.size, []
    less = {"length": taken[0] + taken[1], "front_overhang": taken[0]}
    # Outlines are moved to the written sizes, so those are what the body must have. Where nothing
    # is written it must have the size of its outlines.
    drawn = drawn_sizes(blueprint)
    written = {n for n, d in blueprint.dimensions.items() if d.basis in WRITTEN and d.value}
    bounds = {n: (p["minimum_mm"], p["maximum_mm"]) for n, p in parts.items()}
    if "body" in bounds:
        # The widest place of a car often lies on a door, so the panels count with the body.
        shell = [b for n, b in bounds.items() if n == "body" or n in outside]
        low = [min(b[0][i] for b in shell) for i in range(3)]
        high = [max(b[1][i] for b in shell) for i in range(3)]
        for name, measured in (
            ("length", high[0] - low[0]),
            ("body_width", high[1] - low[1]),
            ("height", high[2]),
            ("ground_clearance", low[2]),
            ("front_overhang", high[0] - (size("wheelbase") or 0.0) / 2),
        ):
            if name == "front_overhang" and drawn:
                continue  # The nose of the outline is where it is; its length is checked.
            expected = size(name) if name in written else drawn.get(name, size(name))
            if expected is not None:
                gone = less.get(name, 0.0)
                exact = drawn and name in written and not gone
                limit = WRITTEN_TOLERANCE_MM if exact else SIZE_TOLERANCE_MM
                found = _near(f"body: {name}", measured, expected - gone, limit)
                if gone:
                    found["taken_by_openings"] = round(gone, 1)
                checks.append({**found, "mesh_tolerance": MESH_MM})
    if "frame" in bounds and size("ground_clearance") is not None:
        low = bounds["frame"][0][2]
        limit = size("ground_clearance") - SIZE_TOLERANCE_MM
        name = "frame: not below the ground clearance"
        found = _check(name, low >= limit, measured=round(low, 3), at_least=limit)
        checks.append({**found, "mesh_tolerance": MESH_MM})
    for name, part in parts.items():
        if name not in ("frame", "body"):
            continue  # A door is compared with the line it shares with its neighbours.
        error = part["mirror_mm"]
        checks.append(_near(f"{name}: left and right mirror", error, 0.0, MIRROR_MM))
    return checks


def _frame_checks(made: Plan, found: dict) -> list[dict]:
    """Compares the finished frame with its ends and with every place it must have a surface."""
    low, high = (found["parts"]["frame"][k][0] for k in ("minimum_mm", "maximum_mm"))
    checks = [
        _near("frame: front end", high, made.frame.front, SIZE_TOLERANCE_MM),
        _near("frame: rear end", low, made.frame.rear, SIZE_TOLERANCE_MM),
    ]
    groups = {}
    for name in made.frame.marks:
        group = groups.setdefault(name.partition("@")[0], {})
        group[name] = found["points"][f"frame {name}"]
    for group, gaps in groups.items():
        worst = max(gaps, key=gaps.get)
        name = f"frame: {group}" + (f", worst at {worst.partition('@')[2]}" if "@" in worst else "")
        checks.append(_near(name, gaps[worst], 0.0, SIZE_TOLERANCE_MM))
    return checks


def wave_height(heights: list[float]) -> float:
    """Largest rise that is followed by an equal fall, or the reverse."""
    worst = 0.0
    for sign in (1, -1):
        values = [sign * h for h in heights]
        for i in range(1, len(values) - 1):
            before, after = min(values[:i]), min(values[i + 1 :])
            worst = max(worst, min(values[i] - before, values[i] - after))
    return worst


def _wave_checks(heights: dict[str, list[float | None]]) -> list[dict]:
    checks, waves = [], {}
    for name, found in heights.items():
        if None in found:
            checks.append(_check(f"body: the surface is found along {name}", False))
        else:
            waves[name] = wave_height(found)
    if waves:
        worst = max(waves, key=waves.get)
        name = f"body: no waves between stations, worst at {worst}"
        checks.append(_near(name, waves[worst], 0.0, WAVE_MM))
        # The same measurement must see a bump of twice the limit in the middle of the samples.
        bent = list(heights[worst])
        bent[len(bent) // 2] += 2 * WAVE_MM + waves[worst]
        name = "control: a wave of twice the limit must be reported"
        height = wave_height(bent)
        checks.append(_check(name, height > WAVE_MM, measured=round(height, 3)))
    return checks


def _wall_check(walls: dict[str, float | None], rays: dict[str, list]) -> dict:
    """A place without a wall counts as thickness 0."""
    worst = min(walls, key=lambda name: walls[name] or 0.0)
    least = walls[worst] or 0.0
    return _check(
        f"body: wall thickness, least at {worst}",
        least >= LEAST_WALL_MM,
        measured=round(least, 3),
        at_least=LEAST_WALL_MM,
        at=[round(v, 1) for v in rays[worst][0]],
    )


def _flange_checks(
    made: Plan, walls: dict[str, float | None], depths: dict[str, float | None]
) -> list[dict]:
    """The flange that a door closes against, all round where no arch or window takes it.

    How deep it lies says whether the step was cut. How thick it is does not, because the wall
    itself is thicker below a windshield, for example.
    """
    checks = []
    for seam in made.body.seams:
        if seam.view != "side" or not (places := panels.flange_places(made.body, seam)):
            continue
        thick = {name: walls.get(name) or 0.0 for name in places}
        # Nothing met at all: the flange is missing, and the ray has gone on into the vehicle.
        deep = {name: math.inf if depths.get(name) is None else depths[name] for name in places}
        deepest = max(deep, key=lambda name: abs(deep[name] - panels.STEP_MM))
        seen = sum(depths.get(name) is not None for name in places)
        thin = min(thick, key=thick.get)
        least = thick[thin]
        for title, good, worst, values in (
            (
                f"flange round the opening {seam.name}, thinnest place",
                least >= LEAST_FLANGE_MM,
                thin,
                {"measured": round(least, 1), "at_least": LEAST_FLANGE_MM},
            ),
            (
                f"depth of the flange round the opening {seam.name}, worst place",
                abs(deep[deepest] - panels.STEP_MM) <= FLANGE_DEPTH_MM,
                deepest,
                {
                    "measured": None if seen < len(deep) else round(deep[deepest], 1),
                    "expected": panels.STEP_MM,
                    "tolerance": FLANGE_DEPTH_MM,
                },
            ),
        ):
            values |= {"places": len(places), "places_measured": seen}
            values["at"] = [round(v, 1) for v in places[worst][0]]
            checks.append(_check(f"body: {title}", good, **values))
    return checks


def _strip_checks(made: Plan) -> list[dict]:
    """Material that stays between two traced openings."""
    checks = []
    for window, (left, z, place) in outlines.pillars(made.body).items():
        name = f"body: pillar beside the {window}, least at z = {z:.0f}"
        good = left >= LEAST_WALL_MM
        if not z:
            # The window is not where the outline has its glass, so nobody looked at the pillar.
            checks.append({"check": f"body: pillar beside the {window}", "result": "not_measured"})
            continue
        at = {"at": [round(v, 1) for v in place]} if place else {}
        checks.append(_check(name, good, measured=round(left, 1), at_least=LEAST_WALL_MM, **at))
    lines = sorted(made.placed.traced("opening").items())
    lines = [(n, o) for n, o in lines if any(c.name == f"opening-{n}" for c in made.body.cuts)]
    glazed = {c.name for c in made.body.cuts if c.glass}
    for (bay, other), (left, y) in sorted(outlines.strips(made.body).items()):
        # An opening may run on from the top into the nose or tail, but never into the glass.
        joined = left < 1 and other not in glazed
        name = f"body: material between {bay} and {other}, least at y = {y:.0f}"
        values = {"measured": round(left, 1), "at_least": LEAST_WALL_MM, "joined": joined}
        checks.append(_check(name, joined or left >= LEAST_WALL_MM, **values))
    for c in made.inputs["body"].changed:
        if c.name.startswith("opening-") and c.name.endswith("_depth"):
            name = f"body: {c.name.removesuffix('_depth')} is cut less deep than the drawing asks"
            checks.append(_check(name, True, asked=c.given, used=c.used, reason=c.reason))
    for (bay, window), apart in sorted(made.body.joined.items()):
        # The window is not cut on its own, so no skin is left between the two to be measured.
        name = f"body: {bay} and {window} are one opening"
        checks.append(_check(name, True, joined=True, largest_sideways_distance=round(apart, 1)))
    for bay, (left, (x, y)) in sorted(outlines.rims(made.body).items()):
        name = f"body: rim around {bay}, least at {x:.0f}, {y:.0f}"
        good = left >= LEAST_WALL_MM
        checks.append(_check(name, good, measured=round(left, 1), at_least=LEAST_WALL_MM))
    for i, (first, a) in enumerate(lines):
        for second, b in lines[i + 1 :]:
            if a.view == b.view:
                left = outlines.apart(outlines.opening_line(a), outlines.opening_line(b))
                name = f"body: material between {first} and {second}"
                good = left >= LEAST_WALL_MM
                checks.append(_check(name, good, measured=round(left, 3), at_least=LEAST_WALL_MM))
    return checks


def _fit_checks(made: Plan, found: dict, request: dict, controls: dict[str, str]) -> list[dict]:
    checks, points = _wave_checks(found["heights"]), found["points"]
    if found["walls"]:
        flanges = {n: v for n, v in found["walls"].items() if n.startswith("flange ")}
        rest = found["walls"].keys() - flanges.keys()
        walls = {n: v for n, v in found["walls"].items() if n in rest}
        checks.append(_wall_check(walls, request["walls"]))
        checks += _flange_checks(made, flanges, found["depths"])
        checks += _strip_checks(made)
    stated = _stated_points(made) if made.body else {}
    openings = made.body.openings if made.body else {}
    for name in sorted(stated.keys() & points.keys()):
        checks.append(_near(f"body: distance to {name}", points[name], 0.0, SIZE_TOLERANCE_MM))
    for name in sorted(openings.keys() & points.keys()):
        clear = points[name]
        # A small window has less room around its middle.
        least = min(OPENING_MM, OPENING_SHARE * made.body.room.get(name, math.inf))
        good = clear >= least
        if name in made.body.uneven:
            uneven, title = made.body.uneven[name], f"body: {name} is even left and right"
            checks.append(_near(title, uneven, 0.0, UNEVEN_MM))
        name = f"body: {name} is open"
        checks.append(_check(name, good, measured=round(clear, 3), at_least=round(least, 3)))
    skin = {k: -LOOK_MM if v is None else v for k, v in found["skin"].items()}
    surface = {k: v for k, v in skin.items() if not k.startswith("outline ")}
    if surface:
        worst = max(surface, key=lambda k: abs(surface[k]))
        name = f"body: feature lines, worst at {worst}"
        checks.append(_near(name, surface[worst], 0.0, SURFACE_TOLERANCE_MM))
    behind = {k: v for k, v in points.items() if k.startswith("inside ")}
    if behind:
        worst = max(behind, key=behind.get)
        name = f"body: floor and housings below the openings are whole, worst at {worst[7:]}"
        checks.append(_near(name, behind[worst], 0.0, SIZE_TOLERANCE_MM))
    followed: dict[str, dict[str, float]] = {}
    spots = _outline_spots(made) if made.body else {}
    for name in spots:
        followed.setdefault(name[8:].rpartition("@")[0], {})
    for name, value in skin.items():
        if name.startswith("outline "):
            followed[name[8:].rpartition("@")[0]][name] = value
    counts = _unmeasured(made) if made.body else {}
    for outline, values in sorted(followed.items()):
        name = f"body: distance to the {outline} outline"
        _, total, enough = _measured_share(counts, outline)
        share = {"places": total or len(values), "places_measured": len(values)}
        if reduced := sum(spots[name].reduced for name in values):
            # Compared with the skin that stays beside an opening, not with the outline itself.
            share["places_beside_openings"] = reduced
        if not enough or not values:
            checks.append({"check": name, "result": "not_measured", **share})
            continue
        average = math.fsum(map(abs, values.values())) / len(values)
        checks.append({**_near(f"{name}, average", average, 0.0, OUTLINE_AVERAGE_MM), **share})
        worst = max(values, key=lambda k: abs(values[k]))
        largest = _near(f"{name}, largest", values[worst], 0.0, OUTLINE_LARGEST_MM)
        place = [round(v, 1) for v in spots[worst].at]
        checks.append({**largest, "at": place, "body_is": _side(values[worst]), **share})
    checks += _seen_checks(made, found.get("seen", {}))
    with_body = "body" in request.get("parts", ("body",))
    checks += _seam_checks(made, found.get("seams", {}), found.get("seam_lines", {}), with_body)
    # A welded part goes on from the wall of the body and is as thick as that.
    single = {p: s for p, s in found.get("skins", {}).items() if not made.panels[p][0].touching}
    checks += _sheet_checks(single)
    guessed = {f"body: distance to the {name} outline" for name in _proposed(made)}
    for check in checks:
        if check["check"].partition(",")[0] in guessed:
            check["only_compared"] = True
    joined = {f"body/{part}" for part, (seam, _) in made.panels.items() if seam.touching}
    for pair, value in found["pairs"].items():
        gap, overlap = value["gap_mm"], value["overlap_mm3"]
        doubt = value.get("doubt") if overlap <= TOUCH_MM3 else None
        more = {"at": [round(v, 1) for v in value["at"]]} if "at" in value else {}
        if pair in joined:
            name, good = f"touch: {pair}", gap <= TOUCH_MM and overlap <= TOUCH_MM3
        elif pair in controls:
            name, good = f"control: {controls[pair]}", overlap > MINIMUM_OVERLAP_MM3
        else:
            # The measuring error where two parts only touch is no shared space. As in rule S5.
            name, good = f"no overlap: {pair}", overlap <= TOUCH_MM3
            if good and gap <= 0:
                values = {"gap_mm": 0.0, "overlap_mm3": round(overlap, 1)}
                checks.append(_check(f"does not touch: {pair}", False, **values))
        found_here = _check(name, good, gap_mm=round(gap, 3), overlap_mm3=round(overlap, 1), **more)
        if good and doubt:
            found_here |= {"result": "not_measured", "reason": doubt}
        checks.append(found_here)
    return checks


def _seam_places(made: Plan, parts: dict) -> dict[str, dict]:
    """Places on the line of each panel where the gap to its neighbour is measured."""
    found = {}
    for part, (seam, side) in made.panels.items():
        if part not in parts:
            continue
        beside = [
            name
            for name, (other, half) in made.panels.items()
            if name in parts and other is not seam and half == side and other.view == seam.view
        ]
        for name, (at, flat) in panels.places(made.body, seam, side).items():
            out = panels.normal(made.body, seam, flat, side)
            # From a little outside, the outer edges are the nearest, not a wall behind them.
            at = [a + SEEN_FROM_MM * n for a, n in zip(at, out, strict=True)]
            found[f"{part}@{name}"] = {
                "part": part,
                "others": [n for n in ("body", *beside) if n in parts],
                "at": at,
                "out": list(out),
            }
    return {k: v for k, v in found.items() if v["others"]}


def _seam_lines(made: Plan, parts: dict) -> dict[str, dict]:
    """What the measurement of rule S1 needs to know about the edge of each panel."""
    found = {}
    for part, (seam, side) in made.panels.items():
        if part in parts and "body" in parts and not seam.touching:
            corners, bends = rule_places.edge_shape(made, seam)
            found[part] = {
                "others": [n for n in ("body", *made.panels) if n in parts and n != part],
                "facing": rule_places.outward(made.body, seam, side),
                "depth_mm": rule_places.LOOK_MM,
                "corners": corners,
                "inward_bends": bends,
                "each": bool(seam.beside),
            }
    return found


def _whole_gap(
    part: str, line: dict, gap: body_shape.Gap, seam=None, with_body: bool = True
) -> list[dict]:
    """Narrowest and widest gap along the whole edge, measured and limited as in rule S1.

    Beside a neighbour with another width it is the place that is furthest from its own width.
    Without the body most of an edge has no neighbour; that is no limit of the builder.
    """
    checks, usual = [], gap
    for word, way in (("least", -1), ("largest", 1)):
        name, worst, gap = f"{part}: gap to its neighbours, {word}", line.get(word), usual
        if worst is not None and seam and seam.beside:
            worst, gap = _furthest(line, usual, seam, way)
        if worst is None:
            reason = line.get("reason", "Nowhere along the edge a gap was found")
            checks.append({"check": name, "result": "not_measured", "part": part, "reason": reason})
            continue
        found = _near(name, worst["value"], gap.width, gap.tolerance)
        share = {"places": line["places"], "places_measured": line["places_measured"]}
        at = [round(v, 1) for v in worst["at_mm"]]
        checks.append({**found, **share, "part": part, "seam": "gap", "seam_at": at})
        if found["result"] == "fail" and gap is not usual and gap.words:
            checks[-1]["reason"] = f"What counts here is {gap.words}"
        if found["result"] == "pass" and (lost := line["lost"]):
            # A gap that is right where it could be read says nothing about the rest.
            why = (
                f"At {f['count']} of {line['places']} places {NO_GAP[f['kind']]}, first at "
                + ", ".join(f"{a} {v:.0f}" for a, v in zip("xyz", f["at_mm"], strict=True))
                for f in lost
            )
            why = [*why, BUILDER] if with_body else [NO_BODY, *why]
            checks[-1] |= {"result": "not_measured", "reason": ". ".join(why)}
            checks[-1]["seam_at"] = [round(v, 1) for v in lost[0]["at_mm"]]
    return checks


def _beside(made: Plan, part: str) -> dict[str, body_shape.Gap]:
    """The gap to each neighbour where it is not the one to the body."""
    seam, side = made.panels[part]
    return {
        name: near.gap
        for near in seam.beside
        for name, (other, half) in made.panels.items()
        if other.ring is near.ring and half == side
    }


def _furthest(line: dict, usual: body_shape.Gap, seam, way: int) -> tuple[dict, body_shape.Gap]:
    """The place that is most too wide (1) or too narrow (-1), and the gap that counts there."""
    found = [(one["value"], one["at_mm"]) for one in (line["least"], line["largest"])]
    found += [(value, at) for *at, value in line.get("each", ())]
    best = None
    for value, at in found:
        flat = at[0], abs(at[1]) if seam.view == "plan" else at[2]
        # Where the widths change, a place at a corner can belong to either of them.
        counts = panels.counting_at(seam, flat)
        gap = min(counts, key=lambda g: abs(value - g.width) - g.tolerance)
        gap = usual if gap is seam.gap else gap
        # The limits can differ too, so what counts is how far a place is beyond them.
        beyond = way * (value - gap.width) - gap.tolerance
        if best is None or beyond > best[0]:
            best = beyond, {"value": value, "at_mm": at}, gap
    return best[1:]


def _seam_checks(
    made: Plan, found: dict[str, dict], lines: dict[str, dict], with_body: bool = True
) -> list[dict]:
    """The gap around each panel, how even it is, and whether both edges are flush."""
    checks = []
    for part in made.panels:
        looked = {k: v for k, v in found.items() if k.partition("@")[0] == part}
        values = {k: v for k, v in looked.items() if v["gap_mm"] is not None}
        if part not in made.recipes or not values:
            checks.append({"check": f"{part}: gap to its neighbours", "result": "not_measured"})
            continue
        share = {"places": len(looked), "places_measured": len(values), "part": part}
        touches = bool(made.panels[part][0].touching)
        own = made.panels[part][0].gap
        gap, spare = (0.0, body_shape.GAP_TOLERANCE_MM) if touches else (own.width, own.tolerance)
        places = _seam_places(made, {part: "", "body": ""})
        # In a corner two gaps meet, so the shortest way across it differs a little.
        corners = {k: values.pop(k) for k in list(values) if "@corner-" in k}
        share |= {"places": len(looked) - sum("@corner-" in k for k in looked)}
        share |= {"places_measured": len(values)}
        whole = lines.get(part)
        if whole is not None:
            checks += _whole_gap(part, whole, own, made.panels[part][0], with_body)
        beside = _beside(made, part)
        for seam, word, size, pick, wanted, limit, those in (
            ("gap", "least", "gap_mm", min, gap, spare, values),
            ("gap", "largest", "gap_mm", max, gap, spare, values),
            ("step", "largest", "step_mm", max, 0.0, STEP_TOLERANCE_MM, values),
            ("gap", "least in a corner", "gap_mm", min, gap, CORNER_TOLERANCE_MM, corners),
            ("gap", "largest in a corner", "gap_mm", max, gap, CORNER_TOLERANCE_MM, corners),
        ):
            if not those or (seam == "gap" and whole is not None and "reason" not in whole):
                continue
            size = {k: abs(v[size]) for k, v in those.items()}
            far = size
            if seam == "gap" and beside:  # Each place against the gap to the part that it faces.
                wants = {k: beside.get(v["to"], own) for k, v in those.items()}
                far = {k: v - wants[k].width for k, v in size.items()}
            worst = pick(far, key=far.get)
            if far is not size:
                wanted = wants[worst].width
                limit = wants[worst].tolerance if those is values else limit
            name = f"{part}: {seam} to its neighbours, {word}"
            if whole is not None and seam == "gap":
                name += " of the places that could be measured"
            at = [round(v, 1) for v in places[worst]["at"]]
            count = {}
            if those is corners:
                asked = sum("@corner-" in k for k in looked)
                count = {"places": asked, "places_measured": len(those)}
            found_here = _near(name, size[worst], wanted, limit)
            checks.append({**found_here, **share, **count, "seam": seam, "seam_at": at})
            unread = checks[-1]["places"] - checks[-1]["places_measured"]
            if unread and found_here["result"] == "pass":
                reason = f"At {unread} places nothing lies beside the edge"
                reason = reason if with_body else f"{NO_BODY}. {reason}"
                checks[-1] |= {"result": "not_measured", "reason": reason}
    return checks


def _sheet_checks(skins: dict[str, dict]) -> list[dict]:
    """The outer sheet of each panel, straight through it at its thinnest and thickest place."""
    checks = []
    for part, found in skins.items():
        for word in ("least", "largest"):
            name, sheet = f"{part}: thickness of its sheet, {word}", found["sheet"]
            if not sheet:
                reason = "Nowhere its inner side lies about 1 mm behind the skin"
                check = {"check": name, "result": "not_measured", "reason": reason}
                checks.append({**check, "part": part})
                continue
            check = _near(name, sheet[word]["value"], panels.SHEET_MM, SHEET_TOLERANCE_MM)
            check |= {k: sheet[k] for k in ("places", "places_measured")}
            check |= {"part": part, "at": [round(v, 1) for v in sheet[word]["at"]]}
            if (unread := sheet["places"] - sheet["places_measured"]) and check["result"] == "pass":
                reason = f"At {unread} places no inner side lies behind the skin"
                check |= {"result": "not_measured", "reason": reason}
            if check["result"] == "fail":  # The place alone does not say why.
                check["reason"] = f"{panels.ONE_WAY}. {BUILDER}"
            checks.append(check)
    return checks


def _request(made: Plan, output: Path) -> tuple[dict, dict[str, str]]:
    parts = {n: str((output / n / "part.brep").resolve()) for n in made.recipes}
    tyres = _tyres(made)
    names = list(parts)
    pairs = [[a, b] for i, a in enumerate(names) for b in names[i + 1 :]]
    pairs += [[part, tyre] for part in parts for tyre in tyres]
    # Prove in every run that an overlap would be found: put one tyre where it cannot fit.
    controls, cylinders = {}, dict(tyres)
    if tyres:
        first = tyres["tyre-front-left"]
        x, y, z = first["centre"]
        moved = {
            "body": (x, y, z + 150.0),
            "frame": (x, 0.0, z + 150.0),
        }
        for part in moved.keys() & parts.keys():
            name = f"misplaced-tyre-{part}"
            cylinders[name] = {**first, "centre": list(moved[part])}
            if part == "frame":
                cylinders[name]["width"] = 2 * y
            pairs.append([part, name])
            controls[f"{part}/{name}"] = f"a misplaced tyre must overlap the {part}"
    points, skin = {}, {}
    if "body" in parts:
        openings = {k: {"part": "body", "at": list(v)} for k, v in made.body.openings.items()}
        points = {**_stated_points(made), **openings}
        skin = _surface_points(made) | {
            name: {
                "part": spot.part or "body",
                "at": list(spot.at),
                "out": list(spot.out),
                "along": spot.along,
            }
            for name, spot in _outline_spots(made).items()
            if not spot.why and (spot.part or "body") in parts
        }
        points |= {
            f"inside {name}": {"part": "body", "at": list(at)}
            for name, at in made.body.inside.items()
        }
    if "frame" in parts:
        points |= {
            f"frame {name}": {"part": "frame", "at": list(at)}
            for name, at in made.frame.marks.items()
        }
    request = {
        "parts": parts,
        "cylinders": cylinders,
        "points": points,
        "skin": skin,
        "pairs": pairs,
        "overlap_limit_mm3": TOUCH_MM3,
        "lines": _surface_lines(made) if "body" in parts else {},
        "walls": _wall_rays(made) if "body" in parts else {},
        "covers": _covers(made, parts) if "body" in parts else {},
        "seen": {n: [s.up, s.at] for n, s in _seen_places(made).items()} if "body" in parts else {},
        "seams": _seam_places(made, parts),
        "seam_lines": _seam_lines(made, parts),
        "skins": {
            part: rule_places.outward(made.body, seam, side)
            for part, (seam, side) in made.panels.items()
            if part in parts
        },
    }
    return request, controls


def _silent(step: str, done: int, total: int) -> None:
    pass


def looked(made: Plan, timeout_s: float) -> dict[str, tuple[float, float, float]]:
    """Height and slopes of the skin along the panel lines. Without them the planned skin counts."""
    if timeout_s < 1:
        return {}
    inputs = made.inputs["body"]
    recipe = _recipe(made.placed, "skin", inputs, panels.skin_steps(inputs, made.body)[0])
    places = {}
    for seam in made.body.seams:
        places |= panels.looked_at(made.body, seam)
    try:
        with tempfile.TemporaryDirectory(prefix="ves-skin-") as folder:
            found = skin.look(recipe, places, Path(folder), timeout_s)
    except CadError:
        return {}
    return {name: tuple(place) for name, place in found.items() if place is not None}


def build(
    blueprint: Blueprint,
    output: Path,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    *,
    rules: Iterable[Rule] = (),
    one_by_one: bool = False,
    deadline: float = math.inf,
    progress: Callable[[str, int, int], None] = _silent,
) -> dict:
    """Build every part that has its inputs, then measure them together.

    timeout_s limits each part and the measuring, deadline (time.monotonic) all of it together.
    `one_by_one` keeps the memory of a small computer free.
    """
    check_purpose(blueprint)
    rules = list(rules)
    made = plan(blueprint, rules=rules)
    if made.panels:
        progress("Looking at the skin along the panel lines", 0, len(made.recipes) + 3)
        made = plan(blueprint, looked(made, min(timeout_s, deadline - time.monotonic())), rules)
    recipes = {name: load_recipe(data) for name, data in made.recipes.items()}
    record = write_plan(made, output)
    if not recipes:
        raise GeneratorError("nothing_to_build", "No part has the inputs it needs; see plan.json")

    def left() -> float:
        seconds = min(timeout_s, deadline - time.monotonic())
        if seconds < 1:
            raise CadError("timeout", "The time for the whole build is used up")
        return seconds

    def run(name: str):
        try:
            if one_by_one:
                progress(f"Building the {name}", list(recipes).index(name) + 1, len(recipes) + 3)
            return run_recipe(recipes[name], output / name, timeout_s=left())
        except CadError as error:
            return error

    with ThreadPoolExecutor(1 if one_by_one else len(recipes)) as pool:
        results = dict(zip(recipes, pool.map(run, recipes), strict=True))
    record["build"] = {
        name: (
            {"result": "fail", "code": r.code, "step": r.step_id, "message": r.message}
            if isinstance(r, CadError)
            else {"result": "pass", "artifacts": {a.role: a.sha256 for a in r.report.artifacts}}
        )
        for name, r in results.items()
    }
    built = {n for n, r in results.items() if not isinstance(r, CadError)}
    failed = {n: in_words(r) for n, r in results.items() if isinstance(r, CadError)}
    # A part that failed is missing from the vehicle, and nothing below measures it.
    record["left_out"] |= {f"build: {name}": [why] for name, why in failed.items()}
    made.recipes = {n: r for n, r in made.recipes.items() if n in built}
    # A gap lies between a panel and the body, so without one of them no rule shaped it.
    made.rules.built(
        {role(s.kind) for n, (s, _) in made.panels.items() if n in built and "body" in built}
    )
    record |= {
        "rules_used": made.rules.used(),
        "rules_not_followed": made.rules.not_followed(),
    }
    record["checks"] = _change_checks(made)
    if "body" in built:
        # A check without anything to measure must not read as passed.
        record["not_measured"] = _unmeasured(made)
        guessed = {f"outline {name}" for name in _proposed(made)}
        counts = {
            n: c
            for n, c in record["not_measured"].items()
            if n not in guessed and not _cut_away(made, n)
        }
        record["left_out"] |= _missing_checks(counts)
    if built:
        request, controls = _request(made, output)
        progress("Measuring the parts", len(recipes) + 1, len(recipes) + 3)
        try:
            found = measure(request, output, left())
        except CadError as error:
            record["measuring_failed"] = error.message
            record["places"], record["places_left_out"] = rule_places.found(
                made, None, built, error.message
            )
        else:
            record["measured"] = found
            record["places"], record["places_left_out"] = rule_places.found(made, found)
            taken = (0.0, 0.0)
            if "body" in built and any(c.view == "front" and not c.glass for c in made.body.cuts):
                taken = outlines.ends_left(made.body)
            record["checks"] += _size_checks(made.placed, found["parts"], taken, made.panels)
            if "frame" in built:
                record["checks"] += _frame_checks(made, found)
            fit = _fit_checks(made, found, request, controls)
            record["compared"] = [c for c in fit if c.pop("only_compared", False)]
            record["checks"] += [c for c in fit if c not in record["compared"]]
            for check in record["checks"]:
                if "pillar" in check["check"] and check["result"] == "not_measured":
                    record["left_out"][f"check: {check['check']}"] = [
                        "a window that lies where the outline has its glass"
                    ]
    good = (
        "measured" in record
        and all(b["result"] == "pass" for b in record["build"].values())
        and all(c["result"] != "fail" for c in record["checks"])
    )
    # What nobody could measure is not known to be good.
    whole = not record["left_out"] and all(c["result"] == "pass" for c in record["checks"])
    # Every check can pass on what was built while something is still missing from the vehicle.
    record["result"] = ("pass" if whole else "incomplete") if good else "fail"
    disagree = find_conflicts(made.straight or blueprint)
    compared = record.get("compared", [])
    record["concerns"] = concerns(made, record["checks"], compared, failed, disagree)
    write_json(output / "report.json", record)
    return record
