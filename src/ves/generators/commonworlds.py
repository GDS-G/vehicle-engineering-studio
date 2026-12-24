"""Importer for the CommonWorlds blueprint and chassis outline files.

Source axes: origin on the ground below the front axle, X rearward, Y left, Z up. The change to
the axes of the blueprint, x = -x_source with the same origin, happens here and nowhere else. The
result is always `preliminary_test`.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from pydantic import ValidationError

from ves.generators.blueprint import Blueprint, BlueprintError, explain

BLUEPRINTS = "commonworlds.vehicle-blueprints.v1"
OUTLINES = "commonworlds.vehicle-chassis-outlines.v1"
MAX_BYTES = 16 * 1024 * 1024
DATUM = {
    "units": "mm",
    "origin": "front-axle centre on the vehicle centreline at ground",
    "x": "rearward",
    "y": "vehicle left",
    "z": "up",
}

SUPPLIED = {
    "length": "length",
    "body_width": "body_width",
    "height": "height",
    "wheelbase": "wheelbase",
    "front_track": "front_track",
    "rear_track": "rear_track",
}
PACKAGING = {
    "front_overhang": "body_overhang_front",
    "rear_overhang": "body_overhang_rear",
    "ground_clearance": "ground_clearance",
    "tyre_diameter": "tyre_outside_diameter",
    "belt_height": "belt_line_height",
    "hood_front_height": "hood_front_edge_height",
    "floor_height": "floor_heel_point_z",
}
PANELS = {
    "hood_width": ("HOD", "a"),
    "roof_width": ("ROF", "a"),
    "roof_length": ("ROF", "b"),
}
MARKERS = {
    "a_pillar_base": "A-pillar base",
    "hood_hinge": "hood hinge",
    "rear_closure_hinge": "rear closure hinge",
}
STATIONS = {
    "windshield_base": ("windshield_base_x", "windshield_base_z"),
    "a_pillar_top": ("a_pillar_roof_x", "a_pillar_roof_z"),
    "roof_peak": ("roof_peak_x", "roof_peak_z"),
    "front_door_front": ("front_door_front_edge_x", None),
    "front_door_rear": ("front_door_rear_edge_x", None),
    "rear_door_rear": ("rear_door_rear_edge_x", None),
    "firewall": ("firewall_x", None),
}
ON_CENTRE = {"windshield_base", "roof_peak"}
UNIBODY_SIZES = {
    "sill_bottom_height": "z_sill_bot",
    "sill_top_height": "z_sill_top",
    "sill_half_width": "y_sill",
}
UNIBODY_POINTS = {"floor_kick_up": "x_ku", "floor_kick_end": "x_kick_end"}
BODY_TYPES = {
    "three_box": ("sedan", "coupe", "roadster", "convertible", "supercar", "compact car"),
    "two_box": ("suv", "sport utility", "crossover", "wagon", "minivan", "hatchback"),
    "van": ("cargo van", "passenger van"),
    "pickup": ("pickup",),
}
NOT_GIVEN = "The source has no value for this"


def _read(path: Path, schema: str) -> tuple[dict, str]:
    try:
        if path.stat().st_size > MAX_BYTES:
            raise BlueprintError(f"{path.name} is larger than 16 MiB")
        raw = path.read_bytes()
        data = json.loads(raw)
    except OSError as error:
        raise BlueprintError(f"Cannot read {path.name}: {error.strerror}") from error
    except ValueError as error:
        raise BlueprintError(f"{path.name} is not valid JSON") from error
    found = data.get("schema") if isinstance(data, dict) else None
    if found != schema:
        raise BlueprintError(f"{path.name} has schema {found!r}; expected {schema!r}")
    return data, "sha256:" + hashlib.sha256(raw).hexdigest()


def _back(x):
    return None if x is None else -float(x) + 0.0  # + 0.0 turns -0.0 into 0.0.


def _dimension(value, source: str, basis: str) -> dict:
    item = {"value": value, "source": source, "basis": basis}
    return item if value is not None else {**item, "reason": NOT_GIVEN}


def _point(x, y, z, source: str, basis: str) -> dict:
    item = {"x": x, "y": y, "z": z, "source": source, "basis": basis}
    missing = [axis for axis in "xyz" if item[axis] is None]
    return {**item, "reason": f"{NOT_GIVEN}: {', '.join(missing)}"} if missing else item


def vehicle_names(blueprints: Path) -> list[str]:
    data, _ = _read(blueprints, BLUEPRINTS)
    return sorted(v["name"] for v in _vehicles(data))


def _vehicles(data: dict) -> list[dict]:
    found = data["vehicles"]
    return list(found.values()) if isinstance(found, dict) else found


def _body_type(label: str) -> str | None:
    label = label.lower()
    for kind, words in BODY_TYPES.items():
        if any(word in label for word in words):
            return kind
    return None


def _stretch(shown: float, actual: float, start: float, end: float):
    """The outline shows one wheelbase. Move what lies behind the constant middle section."""
    extra = actual - shown
    if end <= start:
        raise BlueprintError("The section of the frame that may be stretched has no length")
    if end - start + extra <= 0:
        raise BlueprintError(
            f"The wheelbase is {-extra:.0f} mm shorter than in the frame drawing, but only "
            f"{end - start:.0f} mm of the frame may be shortened"
        )

    def move(x: float) -> float:
        if x <= start:
            return x
        return x + extra * (min(x, end) - start) / (end - start)

    return move


def _outline_part(platform: dict, wheelbase: float, ladder: bool) -> dict:
    """Traced structure. Read stations only; the artwork outlines have no use here yet."""
    stations, conflicts, sizes, points, members = platform["stations"], [], {}, {}, []
    shown, traced = platform["shown_wheelbase"], "chassis-tracing"
    basis = "traced" if shown == wheelbase else "derived"
    for name, pair in (("tyre diameter", "tyre_od"), ("track", "track")):
        real, drawn = platform[pair], platform["drawn"][pair]
        real, drawn = (v[0] if isinstance(v, list) else v for v in (real, drawn))
        if abs(real - drawn) > 0.02 * real:
            conflicts.append(
                {
                    "subject": "chassis-drawing",
                    "detail": f"The chassis drawing shows a {name} of {drawn} mm; "
                    f"its label says {real} mm. Heights traced from it are uncertain",
                }
            )
    if ladder:
        span = stations.get("stretch")
        if shown != wheelbase and not span:
            return {
                "conflicts": conflicts,
                "skipped": ["frame tracing: other wheelbase and no section that may be stretched"],
            }
        left_out = []
        move = _stretch(shown, wheelbase, *span) if span else float
        rail = [[_back(move(x)), y, z] for x, y, z in stations["rail"]]
        given = len(rail)
        rail = [p for i, p in enumerate(rail) if i == 0 or p[0] < min(q[0] for q in rail[:i])]
        if len(rail) < given:
            left_out = [f"frame rail: {given - len(rail)} points that do not run rearward"]
        sizes["rail_width"] = _dimension(stations.get("rail_width"), traced, "traced")
        sizes["rail_height"] = _dimension(stations.get("rail_height"), traced, "traced")
        for x, width in stations.get("cross", []):
            item = {"kind": "crossmember", "x": _back(move(x)), "width": width}
            members.append({**item, "source": traced, "basis": basis})
        for x, y in stations.get("mounts", []):
            item = {"kind": "body_mount", "x": _back(move(x)), "y": y}
            members.append({**item, "source": traced, "basis": basis})
        path = {"points": rail, "source": traced, "basis": basis}
        return {
            "sizes": sizes,
            "members": members,
            "rail_path": path,
            "conflicts": conflicts,
            "skipped": left_out,
        }
    for name, key in UNIBODY_SIZES.items():
        sizes[name] = _dimension(stations.get(key), traced, "traced")
    tunnel = stations.get("tunnel")
    # Pairs of station and half width.
    half = max(w for _, w in tunnel) if tunnel else None
    sizes["tunnel_half_width"] = _dimension(half, traced, "traced")
    # The rear floor belongs to the rear axle, so it moves with a longer wheelbase.
    for name, key in UNIBODY_POINTS.items():
        x = stations.get(key)
        x = None if x is None else _back(x + wheelbase - shown)
        points[name] = _point(x, None, None, traced, basis)
    start, end = (points[n]["x"] for n in UNIBODY_POINTS)
    if None not in (start, end) and end >= start:
        points["floor_kick_end"] = {
            **_point(None, None, None, traced, basis),
            "reason": "The traced end of the rise lies ahead of its start",
        }
        conflicts.append(
            {"subject": "floor-kick-up", "detail": "The traced floor rise ends before it starts"}
        )
    return {"sizes": sizes, "points": points, "conflicts": conflicts}


def import_vehicle(blueprints: Path, vehicle: str, outlines: Path | None = None) -> Blueprint:
    data, digest = _read(blueprints, BLUEPRINTS)
    if data.get("datum") != DATUM:
        raise BlueprintError("The file does not use the expected axes, origin and units")
    found = [v for v in _vehicles(data) if v["name"] == vehicle]
    if len(found) != 1:
        raise BlueprintError(f"Found {len(found)} vehicles with that name; expected 1")
    try:
        return _convert(data, digest, found[0], outlines)
    except BlueprintError:
        raise
    except ValidationError as error:
        raise BlueprintError(explain(error)) from error
    except (KeyError, IndexError, AttributeError) as error:
        raise BlueprintError(f"The file lacks a field this importer needs: {error}") from error
    except (TypeError, ValueError, ArithmeticError) as error:
        raise BlueprintError(f"The file has a value this importer cannot use: {error}") from error


def _convert(data: dict, digest: str, entry: dict, outlines: Path | None) -> Blueprint:
    supplied, stations, spec = entry["supplied"], entry["stations"], "vehicle-specification"
    platform = data["platforms"][entry["platform"]]
    ladder = platform["architecture"].startswith("ladder")
    sizes = {n: _dimension(supplied.get(k), spec, "stated") for n, k in SUPPLIED.items()}
    sizes |= {n: _dimension(stations.get(k), spec, "proposed") for n, k in PACKAGING.items()}
    sizes["tyre_width"] = _dimension(entry["wheel"].get("section_width"), spec, "proposed")
    for name, (code, key) in PANELS.items():
        panel = entry["body_parts"].get(code) or {}
        value = panel.get(key) if panel.get("exists") else None
        sizes[name] = _dimension(value, spec, "proposed")
    points = {}
    for name, (x, z) in STATIONS.items():
        y = 0.0 if name in ON_CENTRE else None
        z = stations.get(z) if z else None
        points[name] = _point(_back(stations.get(x)), y, z, spec, "proposed")
    for name, key in MARKERS.items():
        mark = entry["markers"].get(key) or {}
        points[name] = _point(_back(mark.get("x")), mark.get("y"), mark.get("z"), spec, "proposed")
    record = {
        "purpose": "preliminary_test",
        "slug": re.sub(r"[^a-z0-9]+", "-", entry["name"].lower()).strip("-"),
        "construction": "ladder" if ladder else "unibody",
        "body_type": _body_type(entry["class"]),
        "sources": [
            {
                "source_id": spec,
                "kind": "specification",
                "title": f"{BLUEPRINTS}, vehicle entry",
                "sha256": digest,
                "note": "Supplied sizes are stated; packaging stations and panels are proposals",
            }
        ],
        "not_imported": [
            f"vehicle.{k}"
            for k in ("front", "rear", "interior", "style", "design_language", "paint")
            if k in entry
        ],
    }
    if outlines is not None:
        traces, trace_digest = _read(outlines, OUTLINES)
        record["sources"].append(
            {
                "source_id": "chassis-tracing",
                "kind": "tracing",
                "title": f"{OUTLINES}, platform entry",
                "sha256": trace_digest,
            }
        )
        shape = traces["platforms"].get(entry["platform"])
        if shape is None:
            record["not_imported"].append("chassis outline: the platform has none")
        else:
            part = _outline_part(shape, float(supplied["wheelbase"]), ladder)
            sizes |= part.get("sizes", {})
            points |= part.get("points", {})
            record["not_imported"] += part.get("skipped", []) + [
                "platform.side_top",
                "platform.parts",
            ]
            record |= {k: part[k] for k in ("members", "rail_path", "conflicts") if k in part}
    return Blueprint.model_validate({**record, "dimensions": sizes, "points": points})
