"""Independent GLB check. Reads the file with the standard library only, never Blender.

Identity, hierarchy, transforms and materials are compared with the source assembly. Geometry is
compared with the tessellated job, and mesh bounds with the exact CAD bounds.

glTF is Y-up in metres, so a VES point (x, y, z) mm must appear at (x, z, -y) / 1000.
"""

from __future__ import annotations

import json
import math
import struct
from uuid import UUID

from ves.assembly import Assembly, Finding, Transform, rotate, world_transforms
from ves.mesh.job import MeshJob

POSITION_MM = 0.01
ANGLE_RAD = 1e-5
NORMAL_RAD = 2e-3
SCALE = 1e-5
COLOUR = 1e-5
NORMAL_LENGTH = 1e-4
EXTENSIONS = {"KHR_materials_transmission"}

_COMPONENTS = {5121: ("B", 1), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
# Everything the worker is meant to write. Anything else is reported, never ignored.
_KNOWN = {
    "document": {
        *("asset", "scene", "scenes", "nodes", "meshes", "materials"),
        *("accessors", "bufferViews", "buffers", "extensionsUsed"),
    },
    "scene": {"name", "nodes", "extras"},
    "node": {
        *("name", "mesh", "children", "extras"),
        *("translation", "rotation", "scale", "matrix"),
    },
    "mesh": {"name", "primitives", "extras"},
    "primitive": {"attributes", "indices", "material", "mode"},
    "attributes": {"POSITION", "NORMAL"},
    "material": {
        *("name", "extras", "extensions", "pbrMetallicRoughness"),
        *("emissiveFactor", "alphaMode", "doubleSided"),
    },
    "pbrMetallicRoughness": {"baseColorFactor", "metallicFactor", "roughnessFactor"},
    "material extensions": EXTENSIONS,
}
_AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


class GlbError(ValueError):
    """The file is not a GLB this reader can trust."""


def _number(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise GlbError(f"GLB JSON holds a value that is not finite: {text}")
    return value


def read_glb(data: bytes) -> tuple[dict, bytes]:
    if len(data) < 20 or data[:4] != b"glTF":
        raise GlbError("Not a GLB file")
    version, length = struct.unpack_from("<II", data, 4)
    if version != 2 or length != len(data):
        raise GlbError("Unsupported GLB version or wrong file length")
    chunks, offset = [], 12
    while offset < length:
        if offset + 8 > length:
            raise GlbError("Truncated GLB chunk")
        size, kind = struct.unpack_from("<I4s", data, offset)
        body = data[offset + 8 : offset + 8 + size]
        if len(body) != size:
            raise GlbError("Truncated GLB chunk")
        chunks.append((kind, body))
        offset += 8 + size
    if not chunks or chunks[0][0] != b"JSON":
        raise GlbError("GLB has no JSON chunk")
    try:
        # Python accepts NaN, Infinity and 1e999 by default. JSON and glTF do not.
        document = json.loads(chunks[0][1], parse_constant=_number, parse_float=_number)
    except GlbError:
        raise
    except ValueError as error:
        raise GlbError("GLB JSON is invalid") from error
    if document.get("asset", {}).get("version") != "2.0":
        raise GlbError("Not glTF 2.0")
    if document.get("extensionsRequired"):
        raise GlbError(f"Unsupported extensions: {document['extensionsRequired']}")
    return document, next((body for kind, body in chunks[1:] if kind == b"BIN\0"), b"")


def _accessor(document: dict, binary: bytes, index: int) -> list[tuple]:
    accessor = document["accessors"][index]
    if "sparse" in accessor or "bufferView" not in accessor or accessor.get("normalized"):
        raise GlbError("Sparse, empty and normalized accessors are not supported")
    code, size = _COMPONENTS[accessor["componentType"]]
    width = _WIDTHS[accessor["type"]]
    view = document["bufferViews"][accessor["bufferView"]]
    if document["buffers"][view["buffer"]].get("uri"):
        raise GlbError("External buffers are not supported")
    stride = view.get("byteStride", size * width)
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    end = start + stride * (accessor["count"] - 1) + size * width
    if end > min(len(binary), view.get("byteOffset", 0) + view["byteLength"]):
        raise GlbError("Accessor reaches outside its buffer")
    layout = struct.Struct(f"<{width}{code}")
    rows = [layout.unpack_from(binary, start + stride * i) for i in range(accessor["count"])]
    if code == "f" and not all(math.isfinite(v) for row in rows for v in row):
        raise GlbError(f"Accessor {index} holds a value that is not finite")
    return rows


def _to_ves(point) -> tuple[float, float, float]:
    return point[0], -point[2], point[1]


def _to_gltf(point) -> tuple[float, float, float]:
    return point[0], point[2], -point[1]


def _matrix(node: dict) -> list[list[float]]:
    """3x4 row-major local matrix, from either form that glTF allows."""
    if "matrix" in node:
        m = node["matrix"]
        return [[m[c * 4 + r] for c in range(4)] for r in range(3)]
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    s = node.get("scale", (1, 1, 1))
    t = node.get("translation", (0, 0, 0))
    r = (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )
    return [[r[i][0] * s[0], r[i][1] * s[1], r[i][2] * s[2], t[i]] for i in range(3)]


def _combine(a, b):
    return [
        [sum(a[r][k] * b[k][c] for k in range(3)) + (a[r][3] if c == 3 else 0) for c in range(4)]
        for r in range(3)
    ]


def _apply(m, p) -> tuple[float, float, float]:
    return tuple(m[r][0] * p[0] + m[r][1] * p[1] + m[r][2] * p[2] + m[r][3] for r in range(3))


def _angle(a, b) -> float:
    cross = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    return math.atan2(math.hypot(*cross), sum(x * y for x, y in zip(a, b, strict=True)))


def _worst(values) -> float:
    """Largest value. max() alone can drop a NaN, so anything not finite becomes infinity."""
    worst = 0.0
    for value in values:
        if not math.isfinite(value):
            return math.inf
        worst = max(worst, value)
    return worst


def _bounds(points) -> tuple[list[float], list[float]]:
    columns = list(zip(*points, strict=True))
    return [min(c) for c in columns], [max(c) for c in columns]


def _bounds_error(a, b) -> float:
    return _worst(abs(x - y) for i in (0, 1) for x, y in zip(a[i], b[i], strict=True))


class _Check:
    def __init__(self):
        self.findings: list[Finding] = []
        self.measured: dict[str, float | None] = {}

    def add(self, rule, subjects, message, measured=None, allowed=None, units=None):
        self.findings.append(
            Finding(
                rule=rule,
                severity="error",
                subject_ids=subjects,
                message=message,
                measured=measured,
                allowed=allowed,
                units=units,
            )
        )

    def limit(self, rule, subjects, label, measured, allowed, units=None):
        if not math.isfinite(measured):
            # JSON has no infinity, so the report holds null for it.
            self.measured[rule] = None
            self.add(rule, subjects, f"{label} could not be measured", None, allowed, units)
            return
        if self.measured.get(rule, 0.0) is not None:
            self.measured[rule] = max(self.measured.get(rule, 0.0), measured)
        if measured > allowed:
            self.add(rule, subjects, f"{label} differs from the source", measured, allowed, units)

    def only_known(self, kind, label, content):
        extra = sorted(set(content) - _KNOWN[kind])
        if extra:
            self.add("unexpected-content", [], f"{label} holds unexpected {', '.join(extra)}")


def _uuid(extras: dict, key: str) -> UUID | None:
    try:
        return UUID(extras[key])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _compare_transform(check, rule, item, matrix, expected: Transform):
    """Compare a glTF matrix with a VES transform by moving the origin and the three axes."""
    origin = tuple(1000 * v for v in _to_ves([matrix[r][3] for r in range(3)]))
    check.limit(
        f"{rule}-position",
        [item.instance_id],
        f"{item.slug} {rule} position",
        math.dist(origin, expected.translation_mm),
        POSITION_MM,
        "mm",
    )
    linear = [[*row[:3], 0.0] for row in matrix]
    axes = [_to_ves(_apply(linear, _to_gltf(axis))) for axis in _AXES]
    wanted = [rotate(expected.rotation_xyzw, axis) for axis in _AXES]
    check.limit(
        f"{rule}-angle",
        [item.instance_id],
        f"{item.slug} {rule} orientation",
        _worst(_angle(a, b) for a, b in zip(axes, wanted, strict=True)),
        ANGLE_RAD,
        "rad",
    )
    check.limit(
        f"{rule}-scale",
        [item.instance_id],
        f"{item.slug} {rule} scale",
        _worst(abs(math.hypot(*axis) - 1) for axis in axes),
        SCALE,
    )


def _check_material(check, part, slot, material, assembly):
    subjects = [part.part_id]
    label = f"{part.slug} slot {slot.name}"
    if slot.material_id is None:
        if material is not None:
            check.add("material-id", subjects, f"{label} should have no material")
        return
    if material is None or _uuid(material.get("extras", {}), "ves_material_id") != slot.material_id:
        check.add("material-id", subjects, f"{label} has the wrong or no material")
        return
    source = next(m for m in assembly.materials if m.material_id == slot.material_id)
    pbr = material.get("pbrMetallicRoughness", {})
    extension = material.get("extensions", {}).get("KHR_materials_transmission", {})
    actual = (
        *pbr.get("baseColorFactor", (1, 1, 1, 1)),
        pbr.get("metallicFactor", 1),
        pbr.get("roughnessFactor", 1),
        extension.get("transmissionFactor", 0),
        *material.get("emissiveFactor", (0, 0, 0)),
    )
    wanted = (
        *source.base_color_rgba,
        source.metallic,
        source.roughness,
        source.transmission,
        *source.emissive_rgb,
    )
    error = _worst(abs(a - b) for a, b in zip(actual, wanted, strict=True))
    check.limit("material-value", [part.part_id, source.material_id], label, error, COLOUR)
    if (source.base_color_rgba[3] < 1) != (material.get("alphaMode", "OPAQUE") == "BLEND"):
        check.add("material-alpha", subjects, f"{label} has the wrong alpha mode")


def _check_mesh(check, document, binary, mesh, part, source, assembly, chordal) -> list[tuple]:
    """Compare one glTF mesh with its job part. Returns its vertices in the VES part frame, mm."""
    subjects = [part.part_id]
    extras = mesh.get("extras", {})
    identity = (_uuid(extras, "ves_part_id"), extras.get("ves_part_revision"))
    if identity != (part.part_id, part.revision):
        check.add("part-id", subjects, f"{part.slug} mesh carries another part identity")
    rows = [source.triangles[i : i + 3] for i in range(0, len(source.triangles), 3)]
    used = sorted(set(source.triangle_slots))
    primitives = mesh["primitives"]
    names = [entry.get("name") for entry in extras.get("ves_primitive_slots", [])]
    if names != [part.material_slots[i].name for i in used if i >= 0]:
        check.add("material-slot", subjects, f"{part.slug} slot names differ from the source")
    vertices: list[tuple] = []
    if len(primitives) != len(used):
        check.add("material-slot", subjects, f"{part.slug} has the wrong number of primitives")
    for primitive, slot in zip(primitives, used, strict=False):
        if primitive.get("mode", 4) != 4 or "indices" not in primitive:
            raise GlbError(f"{part.slug} is not an indexed triangle list")
        attributes = primitive["attributes"]
        points = [
            tuple(1000 * v for v in _to_ves(p))
            for p in _accessor(document, binary, attributes["POSITION"])
        ]
        normals = [_to_ves(n) for n in _accessor(document, binary, attributes["NORMAL"])]
        flat = [i[0] for i in _accessor(document, binary, primitive["indices"])]
        if len(normals) != len(points) or len(flat) % 3 or max(flat) >= len(points):
            raise GlbError(f"{part.slug} has inconsistent vertex data")
        vertices.extend(points)
        check.limit(
            "normal-length",
            subjects,
            f"{part.slug} normal length",
            _worst(abs(math.hypot(*n) - 1) for n in normals),
            NORMAL_LENGTH,
        )
        if slot >= 0:
            index = primitive.get("material")
            material = None if index is None else document["materials"][index]
            _check_material(check, part, part.material_slots[slot], material, assembly)
        expected = [r for r, s in zip(rows, source.triangle_slots, strict=True) if s == slot]
        if len(flat) != 3 * len(expected):
            check.add("triangle-count", subjects, f"{part.slug} lost or gained triangles")
            continue
        # Triangles keep their order. Corners may start anywhere but must keep the same winding.
        position_error = normal_error = 0.0
        for i, corners in enumerate(expected):
            found = flat[3 * i : 3 * i + 3]
            wanted = [tuple(source.positions_mm[3 * c : 3 * c + 3]) for c in corners]
            error, shift = min(
                (max(math.dist(points[found[(k + n) % 3]], wanted[k]) for k in range(3)), n)
                for n in range(3)
            )
            position_error = _worst((position_error, error))
            for k, corner in enumerate(corners):
                normal = source.normals[3 * corner : 3 * corner + 3]
                angle = _angle(normals[found[(k + shift) % 3]], normal)
                normal_error = _worst((normal_error, angle))
        check.limit(
            "vertex-position", subjects, f"{part.slug} mesh", position_error, POSITION_MM, "mm"
        )
        check.limit(
            "vertex-normal", subjects, f"{part.slug} normals", normal_error, NORMAL_RAD, "rad"
        )
    if vertices:
        declared = [source.bounds] + ([part.bounds] if part.bounds else [])
        for bounds in declared:
            error = _bounds_error(_bounds(vertices), (bounds.minimum_mm, bounds.maximum_mm))
            allowed = chordal + POSITION_MM
            check.limit("cad-bounds", subjects, f"{part.slug} bounds", error, allowed, "mm")
    return vertices


def check_glb(data: bytes, assembly: Assembly, job: MeshJob, job_sha256: str) -> dict:
    """Return measured differences and findings. status is pass only without findings."""
    document, binary = read_glb(data)
    try:
        return _check(document, binary, assembly, job, job_sha256)
    except (KeyError, IndexError, TypeError, struct.error) as error:
        raise GlbError(f"GLB structure is invalid: {error!r}") from error


def _check_content(check, document):
    """Report anything the worker does not write, such as animation, skins or unused meshes."""
    scene = document["scenes"][0]
    check.only_known("document", "The file", document)
    check.only_known("scene", "The scene", scene)
    if scene.get("extras", {}).get("ves_forward") != "+X":
        check.add("unexpected-content", [], "The scene does not state +X as vehicle forward")
    unknown = sorted(set(document.get("extensionsUsed", [])) - EXTENSIONS)
    if unknown:
        check.add("unexpected-content", [], f"The file uses extensions {', '.join(unknown)}")
    for index, node in enumerate(document.get("nodes", [])):
        check.only_known("node", f"Node {index}", node)
    used = set()
    for index, mesh in enumerate(document.get("meshes", [])):
        check.only_known("mesh", f"Mesh {index}", mesh)
        for primitive in mesh["primitives"]:
            check.only_known("primitive", f"Mesh {index}", primitive)
            check.only_known("attributes", f"Mesh {index}", primitive["attributes"])
            used.add(primitive.get("material"))
    for index, material in enumerate(document.get("materials", [])):
        label = f"Material {index}"
        check.only_known("material", label, material)
        pbr = material.get("pbrMetallicRoughness", {})
        check.only_known("pbrMetallicRoughness", label, pbr)
        check.only_known("material extensions", label, material.get("extensions", {}))
        if index not in used:
            check.add("unexpected-content", [], f"{label} is not used")
    placed = {node.get("mesh") for node in document.get("nodes", [])}
    for index in range(len(document.get("meshes", []))):
        if index not in placed:
            check.add("unexpected-content", [], f"Mesh {index} is not used")


def _check(document, binary, assembly, job, job_sha256) -> dict:
    check = _Check()
    nodes, meshes = document.get("nodes", []), document.get("meshes", [])
    scenes = document.get("scenes", [])
    if len(scenes) != 1:
        raise GlbError("Expected exactly one scene")
    if scenes[0].get("extras", {}).get("ves_job_sha256") != job_sha256:
        check.add("job-digest", [], "The GLB was not made from this mesh job")
    _check_content(check, document)
    parents: dict[int, int] = {}
    for index, node in enumerate(nodes):
        for child in node.get("children", []):
            if child in parents:
                raise GlbError("A node has two parents")
            parents[child] = index
    world: dict[int, list] = {}
    stack = [(root, None) for root in scenes[0].get("nodes", [])]
    while stack:
        index, above = stack.pop()
        if index in world:
            raise GlbError("Node hierarchy has a cycle or a repeated root")
        local = _matrix(nodes[index])
        world[index] = _combine(above, local) if above else local
        stack.extend((child, world[index]) for child in nodes[index].get("children", []))

    found: dict[UUID, int] = {}
    for index, node in enumerate(nodes):
        identity = _uuid(node.get("extras", {}), "ves_instance_id")
        if identity is None:
            check.add("instance-id", [], f"Node {index} has no instance ID")
        elif identity in found:
            check.add("instance-id", [identity], "Instance ID appears on two nodes")
        else:
            found[identity] = index
    sources = {i.instance_id: i for i in assembly.instances}
    for identity in found.keys() - sources.keys():
        check.add("instance-id", [identity], "Instance is not in the source assembly")

    parts = {(p.part_id, p.revision): p for p in assembly.parts}
    job_parts = {(p.part_id, p.revision): p for p in job.parts}
    expected_world = world_transforms(assembly)
    read: dict[tuple, list[tuple]] = {}
    total: list[tuple] = []
    for item in assembly.instances:
        subjects = [item.instance_id]
        index = found.get(item.instance_id)
        if index is None or index not in world:
            check.add("instance-id", subjects, f"{item.slug} is missing from the scene")
            continue
        node = nodes[index]
        extras = node.get("extras", {})
        key = (item.part_id, item.part_revision)
        if (_uuid(extras, "ves_part_id"), extras.get("ves_part_revision")) != key:
            check.add("part-id", subjects, f"{item.slug} has another part or revision")
        details = tuple(extras.get(k) for k in ("ves_slug", "ves_visible", "ves_collision_role"))
        if details != (item.slug, item.visible, item.collision_role):
            check.add("instance-data", subjects, f"{item.slug} name, visibility or role differs")
        above = parents.get(index)
        parent = None if above is None else _uuid(nodes[above].get("extras", {}), "ves_instance_id")
        if parent != item.parent_id or (above is not None and parent is None):
            check.add("hierarchy", subjects, f"{item.slug} has the wrong parent")
        _compare_transform(check, "local", item, _matrix(node), item.transform)
        placed = expected_world[item.instance_id]
        _compare_transform(check, "world", item, world[index], placed)
        if "mesh" not in node:
            check.add("part-id", subjects, f"{item.slug} has no mesh")
            continue
        pair = (node["mesh"], key)
        if pair not in read:
            read[pair] = _check_mesh(
                check,
                document,
                binary,
                meshes[node["mesh"]],
                parts[key],
                job_parts[key],
                assembly,
                job.tolerance.chordal_mm,
            )
        if not read[pair]:
            continue
        # World bounds are measured from both sides: GLB matrices here, VES quaternions there.
        actual = [
            tuple(
                1000 * v for v in _to_ves(_apply(world[index], [v / 1000 for v in _to_gltf(point)]))
            )
            for point in read[pair]
        ]
        flat = job_parts[key].positions_mm
        wanted = [
            tuple(
                a + b
                for a, b in zip(
                    rotate(placed.rotation_xyzw, tuple(flat[i : i + 3])),
                    placed.translation_mm,
                    strict=True,
                )
            )
            for i in range(0, len(flat), 3)
        ]
        limits = _bounds(actual)
        check.limit(
            "world-bounds",
            subjects,
            f"{item.slug} world bounds",
            _bounds_error(limits, _bounds(wanted)),
            POSITION_MM,
            "mm",
        )
        total.extend(limits)
    low, high = _bounds(total) if total else (None, None)
    return {
        "status": "fail" if check.findings else "pass",
        "instances": len(found),
        "meshes": len(meshes),
        "triangles": sum(len(p.triangle_slots) for p in job.parts),
        "requested_chordal_mm": job.tolerance.chordal_mm,
        "requested_angular_rad": job.tolerance.angular_rad,
        "world_minimum_mm": low,
        "world_maximum_mm": high,
        "largest_differences": check.measured,
        "findings": [f.model_dump(mode="json") for f in check.findings],
    }
