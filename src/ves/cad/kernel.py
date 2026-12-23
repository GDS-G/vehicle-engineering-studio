"""Evaluates a validated recipe with build123d/OCP. Imported only inside the worker process."""

from __future__ import annotations

import hashlib
import math
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from build123d import (
    Axis,
    Compound,
    Edge,
    Face,
    GeomType,
    Location,
    Plane,
    Solid,
    Transition,
    Vector,
    Wire,
    export_brep,
    export_step,
    import_brep,
    import_step,
)
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.gp import gp_Quaternion, gp_Trsf, gp_Vec

from ves.cad.recipe import Recipe, recipe_digest
from ves.cad.report import TOLERANCES, CadError

MAX_FACES = 5000
MIN_VOLUME_MM3 = 1e-6
STEP_TIMESTAMP = "1970-01-01T00:00:00"  # Fixed so that it never adds digest noise.


def location(transform) -> Location:
    trsf = gp_Trsf()
    trsf.SetTransformation(
        gp_Quaternion(*transform.rotation_xyzw), gp_Vec(*transform.translation_mm)
    )
    return Location(trsf)


def _profile_wire(profile) -> Wire:
    if profile.kind == "rectangle":
        x, y = profile.center
        w, h = profile.width / 2, profile.height / 2
        corners = [(x - w, y - h), (x + w, y - h), (x + w, y + h), (x - w, y + h)]
        return Wire.make_polygon([Vector(*p, 0) for p in corners], close=True)
    if profile.kind == "circle":
        return Wire([Edge.make_circle(profile.radius, Plane((*profile.center, 0)))])
    if profile.kind == "ellipse":
        plane = Plane((*profile.center, 0))
        return Wire([Edge.make_ellipse(profile.x_radius, profile.y_radius, plane)])
    if profile.kind == "polygon":
        return Wire.make_polygon([Vector(*p, 0) for p in profile.points], close=True)
    edges, current = [], profile.start
    for segment in profile.segments:
        a, b = Vector(*current, 0), Vector(*segment.to, 0)
        if segment.kind == "line":
            edges.append(Edge.make_line(a, b))
        elif segment.kind == "arc":
            edges.append(Edge.make_three_point_arc(a, Vector(*segment.through, 0), b))
        else:
            edges.append(Edge.make_spline([a, *(Vector(*p, 0) for p in segment.through), b]))
        current = segment.to
    return Wire(edges)


def profile_face(profile) -> Face:
    wire = _profile_wire(profile)
    if not wire.is_closed:
        raise CadError("invalid_profile", "Profile is not closed")
    face = Face(wire)
    if not face.is_valid or face.area < MIN_VOLUME_MM3:
        raise CadError("invalid_profile", "Profile crosses itself or encloses no area")
    if not BRepAlgoAPI_Check(face.wrapped, False, True).IsValid():
        raise CadError("invalid_profile", "Profile crosses itself")
    return face


def _revolve(step) -> Solid:
    face = profile_face(step.profile).moved(location(step.placement))
    origin, direction = Vector(*step.axis.origin), Vector(*step.axis.direction)
    normal = face.normal_at()
    offset = abs((origin - face.center()).dot(normal))
    if abs(direction.dot(normal)) > 1e-6 or offset > 1e-4:
        raise CadError("invalid_axis", "Revolve axis must lie in the profile plane")
    # Measure in a frame whose Z is the axis and X is radial within the profile plane.
    frame = Plane(origin, x_dir=direction.cross(normal), z_dir=direction)
    box = face.moved(frame.location.inverse()).bounding_box()
    if box.min.X < -1e-4 and box.max.X > 1e-4:
        raise CadError("invalid_axis", "Profile crosses the revolve axis")
    return Solid.revolve(face, math.degrees(step.angle_rad), Axis(origin, direction))


def _sweep(step) -> Solid:
    points = [Vector(*p) for p in step.path.points]
    if step.path.kind == "polyline":
        path = Wire.make_polygon(points, close=False)
    else:
        path = Wire([Edge.make_spline(points)])
    tangent, x_axis = path.tangent_at(0), Vector(*step.x_axis)
    across = x_axis - tangent * x_axis.dot(tangent)
    if across.length < 1e-3:
        raise CadError("invalid_axis", "Sweep x_axis is parallel to the path start")
    plane = Plane(points[0], x_dir=across, z_dir=tangent)
    face = profile_face(step.profile).moved(plane.location)
    return Solid.sweep(face, path, transition=Transition.RIGHT)


def _union(solids: list[Solid]) -> list[Solid]:
    return solids if len(solids) == 1 else list(solids[0].fuse(*solids[1:]).solids())


def _volume(solids: list[Solid]) -> float:
    return sum(s.volume for s in solids)


def _boolean(step, bodies) -> list[Solid]:
    target = bodies[step.target]
    if step.op == "union":
        return _union([*target, *(s for name in step.tools for s in bodies[name])])
    if step.op == "cut":
        tools = [s for name in step.tools for s in bodies[name]]
        result = [part for body in target for part in body.cut(*tools).solids()]
    else:
        result = target
        for name in step.tools:
            result = [
                part
                for body in result
                for tool in bodies[name]
                for common in body.intersect(tool) or []
                for part in common.solids()
            ]
    if not result:
        raise CadError("empty_result", f"The {step.op} left no solid")
    if step.op == "cut":
        for name in step.tools:
            if not any(
                common.volume > MIN_VOLUME_MM3
                for body in target
                for tool in bodies[name]
                for common in body.intersect(tool) or []
            ):
                raise CadError("no_effect", f"Cut tool {name} does not touch {step.target}")
    return result


def _treat_edges(step, solids: list[Solid]) -> list[Solid]:
    if len(solids) != 1:
        raise CadError("invalid_target", f"A {step.op} needs a target with exactly one solid")
    rule, chosen, slack = step.edges, [], 1e-4
    kinds = {"line": GeomType.LINE, "circle": GeomType.CIRCLE}
    for edge in solids[0].edges():
        if rule.curve != "any" and edge.geom_type != kinds[rule.curve]:
            continue
        box = edge.bounding_box()
        low, high = tuple(box.min), tuple(box.max)
        if all(a - slack <= v for a, v in zip(rule.minimum_mm, low, strict=True)) and all(
            v <= b + slack for b, v in zip(rule.maximum_mm, high, strict=True)
        ):
            chosen.append(edge)
    if len(chosen) != rule.expected_count:
        raise CadError(
            "edge_selection", f"Selected {len(chosen)} edges; expected {rule.expected_count}"
        )
    body = solids[0]
    if step.op == "fillet":
        return list(body.fillet(step.size, chosen).solids())
    return list(body.chamfer(step.size, None, chosen).solids())


def _evaluate(step, bodies) -> list[Solid]:
    if step.op == "extrude":
        placed = location(step.placement)
        face = profile_face(step.profile).moved(placed)
        return [Solid.extrude(face, Plane(placed).z_dir * step.distance)]
    if step.op == "revolve":
        return [_revolve(step)]
    if step.op == "loft":
        wires = [
            profile_face(s.profile).outer_wire().moved(location(s.placement)) for s in step.sections
        ]
        return [Solid.loft(wires, ruled=step.ruled)]
    if step.op == "sweep":
        return [_sweep(step)]
    if step.op in ("union", "cut", "intersect"):
        return _boolean(step, bodies)
    if step.op in ("fillet", "chamfer"):
        return _treat_edges(step, bodies[step.target])
    if step.op == "place":
        return [s.moved(location(step.transform)) for s in bodies[step.target]]
    axis = Axis(step.axis.origin, step.axis.direction)
    turn = 360 / step.count
    return _union(
        [
            s.rotate(axis, turn * i) if i else s
            for i in range(step.count)
            for s in bodies[step.target]
        ]
    )


def check_solids(solids: list[Solid]):
    if not solids:
        raise CadError("empty_result", "The step produced no solid")
    faces = sum(len(s.faces()) for s in solids)
    if faces > MAX_FACES:
        raise CadError("too_complex", f"The step has {faces} faces; the limit is {MAX_FACES}")
    if any(not s.is_valid for s in solids):
        raise CadError("invalid_solid", "The kernel reports an invalid solid")
    if any(s.volume < MIN_VOLUME_MM3 for s in solids):
        raise CadError("invalid_solid", "The step has a solid with no positive volume")
    # is_valid accepts some self-intersecting sweeps, so run the Boolean argument checker too.
    if not BRepAlgoAPI_Check(Compound(solids).wrapped, True, True).IsValid():
        raise CadError("self_intersection", "The solid intersects itself or another solid")


def evaluate(recipe: Recipe) -> list[Solid]:
    bodies: dict[str, list[Solid]] = {}
    for step in recipe.steps:
        try:
            solids = _evaluate(step, bodies)
            check_solids(solids)
        except CadError as error:
            raise CadError(error.code, error.message, step.id) from error
        except Exception as error:  # OCP raises many unrelated exception types.
            detail = str(error).strip().splitlines()[:1] or ["no detail"]
            raise CadError(
                "kernel_error", f"{step.op} failed: {type(error).__name__}: {detail[0]}", step.id
            ) from error
        bodies[step.id] = solids
    result = bodies[recipe.steps[-1].id]
    if len(result) != recipe.expected_solids:
        raise CadError(
            "solid_count",
            f"The result has {len(result)} solids; expected {recipe.expected_solids}",
            recipe.steps[-1].id,
        )
    return result


def measure(shape) -> dict:
    solids = list(shape.solids())
    if not solids:
        raise CadError("empty_result", "No solid was found")
    volume = _volume(solids)
    centers = [(s.volume, s.center()) for s in solids]
    box = shape.bounding_box()
    return {
        "valid": bool(shape.is_valid) and all(s.is_valid for s in solids),
        "solids": len(solids),
        "faces": len(shape.faces()),
        "volume_mm3": volume,
        "area_mm2": sum(s.area for s in solids),
        "centroid_mm": [sum(v * tuple(c)[i] for v, c in centers) / volume for i in range(3)],
        "bounds": {"minimum_mm": tuple(box.min), "maximum_mm": tuple(box.max)},
    }


def compare(source: dict, restored: dict) -> dict:
    """Deviation of a file read back from disk. Raises when a stated tolerance is exceeded."""
    if not restored["valid"]:
        raise CadError("roundtrip_mismatch", "The file read back as an invalid solid")
    for key in ("solids", "faces"):
        if restored[key] != source[key]:
            raise CadError(
                "roundtrip_mismatch", f"{key} changed from {source[key]} to {restored[key]}"
            )
    a, b = source["bounds"], restored["bounds"]
    found = {
        "volume_relative": abs(restored["volume_mm3"] / source["volume_mm3"] - 1),
        "area_relative": abs(restored["area_mm2"] / source["area_mm2"] - 1),
        "centroid_mm": math.dist(source["centroid_mm"], restored["centroid_mm"]),
        "bounds_mm": max(abs(x - y) for k in a for x, y in zip(a[k], b[k], strict=True)),
    }
    for key, value in found.items():
        if not value <= TOLERANCES[key]:
            raise CadError(
                "roundtrip_mismatch", f"{key} deviates by {value:.3g}; limit {TOLERANCES[key]:.3g}"
            )
    return found


def _kernel_version() -> str:
    for name in ("cadquery-ocp-novtk", "cadquery-ocp"):
        try:
            return f"{name} {version(name)}"
        except PackageNotFoundError:
            continue
    return "unknown"


def build(recipe: Recipe, output: Path) -> dict:
    solids = evaluate(recipe)
    shape = solids[0] if len(solids) == 1 else Compound(solids)
    shape.label = recipe.slug
    source = measure(shape)
    artifacts = []
    for role, writer, reader in (
        ("step", lambda s, p: export_step(s, p, timestamp=STEP_TIMESTAMP), import_step),
        ("brep", lambda s, p: export_brep(s, p, triangulation=False), import_brep),
    ):
        path = output / f"part.{role}"
        try:
            written = writer(shape, path)
        except Exception as error:  # OCP raises many unrelated exception types.
            raise CadError(
                "export_failed", f"Writing {path.name} failed: {type(error).__name__}"
            ) from error
        if not written:
            raise CadError("export_failed", f"The kernel did not write {path.name}")
        restored = measure(reader(path))
        artifacts.append(
            {
                "role": role,
                "file": path.name,
                "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
                "size_bytes": path.stat().st_size,
                "measured": restored,
                "deviation": compare(source, restored),
            }
        )
    return {
        "recipe_digest": recipe_digest(recipe),
        "purpose": recipe.purpose,
        "build123d": version("build123d"),
        "kernel": _kernel_version(),
        "measured": source,
        "artifacts": artifacts,
    }
