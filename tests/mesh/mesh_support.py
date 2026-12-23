"""Test helpers: a tiny reference GLB writer, and deliberate damage that the check must find."""

import json
import struct

from ves.assembly import Bounds
from ves.mesh.check import read_glb
from ves.mesh.job import JobPart, MeshJob, Tolerance

# Asymmetric tetrahedron, outward winding, so mirroring or reversed winding is visible.
CORNERS = [(0, 0, 0), (120, 0, 0), (0, 70, 0), (0, 0, 35)]
FACES = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]


def simple_job(assembly) -> MeshJob:
    parts = []
    for number, part in enumerate(assembly.parts, 1):
        points = [tuple(float(v * number) for v in c) for c in CORNERS]
        columns = list(zip(*points, strict=True))
        parts.append(
            JobPart(
                part_id=part.part_id,
                revision=part.revision,
                slug=part.slug,
                material_slots=part.material_slots,
                bounds=Bounds(
                    minimum_mm=tuple(map(min, columns)), maximum_mm=tuple(map(max, columns))
                ),
                positions_mm=[v for p in points for v in p],
                normals=[0.0, 0.0, 1.0] * 4,
                triangles=[i for face in FACES for i in face],
                triangle_slots=[min(i, len(part.material_slots) - 1) for i in range(4)],
            )
        )
    return MeshJob(
        tolerance=Tolerance(),
        materials=assembly.materials,
        parts=parts,
        instances=assembly.instances,
    )


def pack(document, binary: bytes) -> bytes:
    text = json.dumps(document).encode()
    text += b" " * (-len(text) % 4)
    binary += b"\0" * (-len(binary) % 4)
    body = struct.pack("<I4s", len(text), b"JSON") + text
    body += struct.pack("<I4s", len(binary), b"BIN\0") + binary
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body


def write_reference(job: MeshJob, digest: str) -> bytes:
    """Written from the glTF 2.0 text, separately from both Blender and ves.mesh.check."""
    binary, views, accessors = b"", [], []

    def store(values, layout, component, kind):
        nonlocal binary
        data = b"".join(struct.pack("<" + layout, *v) for v in values)
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
        accessors.append(
            {
                "bufferView": len(views) - 1,
                "componentType": component,
                "count": len(values),
                "type": kind,
            }
        )
        binary += data
        return len(accessors) - 1

    def triples(flat, scale):
        rows = [flat[i : i + 3] for i in range(0, len(flat), 3)]
        return [(x * scale, z * scale, -y * scale) for x, y, z in rows]

    numbers = {m.material_id: i for i, m in enumerate(job.materials)}
    meshes, mesh_numbers = [], {}
    for part in job.parts:
        position = store(triples(part.positions_mm, 0.001), "3f", 5126, "VEC3")
        normal = store(triples(part.normals, 1), "3f", 5126, "VEC3")
        primitives, names = [], []
        for slot in sorted(set(part.triangle_slots)):
            indices = [
                (part.triangles[3 * i + k],)
                for i, s in enumerate(part.triangle_slots)
                if s == slot
                for k in range(3)
            ]
            primitive = {
                "attributes": {"POSITION": position, "NORMAL": normal},
                "indices": store(indices, "I", 5125, "SCALAR"),
            }
            target = part.material_slots[slot].material_id
            if target:
                primitive["material"] = numbers[target]
            primitives.append(primitive)
            names.append({"name": part.material_slots[slot].name})
        mesh_numbers[part.part_id] = len(meshes)
        extras = {
            "ves_part_id": str(part.part_id),
            "ves_part_revision": part.revision,
            "ves_primitive_slots": names,
        }
        meshes.append({"primitives": primitives, "extras": extras})
    order = {item.instance_id: i for i, item in enumerate(job.instances)}
    nodes = []
    for item in job.instances:
        x, y, z = item.transform.translation_mm
        qx, qy, qz, qw = item.transform.rotation_xyzw
        node = {
            "mesh": mesh_numbers[item.part_id],
            "translation": [x / 1000, z / 1000, -y / 1000],
            "rotation": [qx, qz, -qy, qw],
            "extras": {
                "ves_instance_id": str(item.instance_id),
                "ves_part_id": str(item.part_id),
                "ves_part_revision": item.part_revision,
                "ves_slug": item.slug,
                "ves_visible": item.visible,
                "ves_collision_role": item.collision_role,
            },
        }
        children = [order[c.instance_id] for c in job.instances if c.parent_id == item.instance_id]
        if children:
            node["children"] = children
        nodes.append(node)
    roots = [order[i.instance_id] for i in job.instances if i.parent_id is None]
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": roots, "extras": {"ves_job_sha256": digest, "ves_forward": "+X"}}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": [
            {
                "extras": {"ves_material_id": str(m.material_id)},
                "alphaMode": "BLEND" if m.base_color_rgba[3] < 1 else "OPAQUE",
                "emissiveFactor": m.emissive_rgb,
                "pbrMetallicRoughness": {
                    "baseColorFactor": m.base_color_rgba,
                    "metallicFactor": m.metallic,
                    "roughnessFactor": m.roughness,
                },
                "extensions": {
                    "KHR_materials_transmission": {"transmissionFactor": m.transmission}
                },
            }
            for m in job.materials
        ],
        "extensionsUsed": ["KHR_materials_transmission"],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(binary)}],
    }
    return pack(document, binary)


def _node(document, slug):
    return next(n for n in document["nodes"] if n["extras"]["ves_slug"] == slug)


def _hub(document):
    return next(n for n in document["nodes"] if n["extras"]["ves_slug"].startswith("synthetic"))


def _millimetres(d, _):
    for node in d["nodes"]:
        node["translation"] = [v * 1000 for v in node["translation"]]


def _z_up(d, _):
    for node in d["nodes"]:
        x, y, z = node["translation"]
        node["translation"] = [x, -z, y]


def _converted_twice(d, _):
    # A second Z-up to Y-up turn, left on the root node.
    root = d["nodes"][d["scenes"][0]["nodes"][0]]
    root["rotation"] = [0.7071067811865476, 0, 0, 0.7071067811865476]


def _reversed_rotation(d, _):
    x, y, z, w = _hub(d)["rotation"]
    _hub(d)["rotation"] = [-x, -y, -z, w]


def _transform_order(d, _):
    # Rotating before translating moves the pivot itself: t becomes R * t.
    node = _node(d, "arm")
    (x, y, z, w), v = node["rotation"], node["translation"]
    t = [2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])]
    node["translation"] = [
        v[0] + w * t[0] + y * t[2] - z * t[1],
        v[1] + w * t[1] + z * t[0] - x * t[2],
        v[2] + w * t[2] + x * t[1] - y * t[0],
    ]


def _reparent(d, _):
    index = d["nodes"].index(_hub(d))
    del _node(d, "arm")["children"]
    _node(d, "bracket")["children"].append(index)


def _duplicate(d, _):
    _node(d, "arm")["extras"]["ves_instance_id"] = _hub(d)["extras"]["ves_instance_id"]


def _anonymous(d, _):
    del _node(d, "arm")["extras"]["ves_instance_id"]


def _revision(d, _):
    _node(d, "arm")["extras"]["ves_part_revision"] = 2


def _wrong_mesh(d, _):
    _node(d, "arm")["mesh"] = _hub(d)["mesh"]


def _materials(d, _):
    primitives = d["meshes"][_hub(d)["mesh"]]["primitives"]
    a, b = primitives[0], primitives[1]
    a["material"], b["material"] = b["material"], a["material"]


def _colour(d, _):
    d["materials"][0].setdefault("pbrMetallicRoughness", {})["roughnessFactor"] = 0.77


def _mirrored_node(d, _):
    _node(d, "arm")["scale"] = [1, 1, -1]


def _scaled_node(d, _):
    _node(d, "arm")["scale"] = [1.001, 1.001, 1.001]


def _digest(d, _):
    d["scenes"][0]["extras"]["ves_job_sha256"] = "0" * 64


def _offset(d, primitive, name):
    index = primitive["indices"] if name == "indices" else primitive["attributes"][name]
    accessor = d["accessors"][index]
    view = d["bufferViews"][accessor["bufferView"]]
    return accessor, view.get("byteOffset", 0) + accessor.get("byteOffset", 0)


def _mirrored_mesh(d, binary):
    primitive = d["meshes"][_node(d, "arm")["mesh"]]["primitives"][0]
    accessor, start = _offset(d, primitive, "POSITION")
    for i in range(accessor["count"]):
        at = start + 12 * i + 8
        struct.pack_into("<f", binary, at, -struct.unpack_from("<f", binary, at)[0])


def _reversed_winding(d, binary):
    primitive = d["meshes"][_node(d, "arm")["mesh"]]["primitives"][0]
    accessor, start = _offset(d, primitive, "indices")
    size = {5123: 2, 5125: 4}[accessor["componentType"]]
    for i in range(accessor["count"] // 3):
        a = start + 3 * i * size
        b = a + size
        binary[a : a + size], binary[b : b + size] = binary[b : b + size], binary[a : a + size]


def _arm_vectors(d, name):
    """Accessor, byte offset and spacing of an arm attribute. Blender packs each one tightly."""
    accessor, start = _offset(d, d["meshes"][_node(d, "arm")["mesh"]]["primitives"][0], name)
    return [start + 12 * i for i in range(accessor["count"])]


def _tilted_normals(d, binary):
    # About half a degree, far more than Blender's own rounding.
    for at in _arm_vectors(d, "NORMAL"):
        x, y, z = struct.unpack_from("<3f", binary, at)
        struct.pack_into("<3f", binary, at, x - 0.01 * y, y + 0.01 * x, z)
        if abs(x) + abs(y) < 0.1:
            struct.pack_into("<3f", binary, at, x + 0.01 * z, y, z - 0.01 * x)


def _zero_normals(d, binary):
    for at in _arm_vectors(d, "NORMAL"):
        struct.pack_into("<3f", binary, at, 0, 0, 0)


def _long_normals(d, binary):
    for at in _arm_vectors(d, "NORMAL"):
        values = [2 * v for v in struct.unpack_from("<3f", binary, at)]
        struct.pack_into("<3f", binary, at, *values)


def _extra_mesh(d, _):
    d["meshes"].append(dict(d["meshes"][0]))


def _morph_target(d, _):
    primitive = d["meshes"][0]["primitives"][0]
    primitive["targets"] = [{"POSITION": primitive["attributes"]["POSITION"]}]


def _skin(d, _):
    d["skins"] = [{"joints": [0]}]


def _animation(d, _):
    d["animations"] = [{"channels": [], "samplers": []}]


def _bright_lamp(d, _):
    material = d["materials"][0].setdefault("extensions", {})
    material["KHR_materials_emissive_strength"] = {"emissiveStrength": 50}


def _other_forward(d, _):
    d["scenes"][0]["extras"]["ves_forward"] = "+Z"


def _hidden_node_data(d, _):
    _node(d, "arm")["weights"] = [1.0]


DAMAGE = [
    (_millimetres, "local-position"),
    (_z_up, "local-position"),
    (_converted_twice, "world-angle"),
    (_reversed_rotation, "local-angle"),
    (_transform_order, "local-position"),
    (_reparent, "hierarchy"),
    (_duplicate, "instance-id"),
    (_anonymous, "instance-id"),
    (_revision, "part-id"),
    (_wrong_mesh, "part-id"),
    (_materials, "material-id"),
    (_colour, "material-value"),
    (_mirrored_node, "local-angle"),
    (_scaled_node, "local-scale"),
    (_digest, "job-digest"),
    (_mirrored_mesh, "vertex-position"),
    (_reversed_winding, "vertex-position"),
    (_tilted_normals, "vertex-normal"),
    (_zero_normals, "normal-length"),
    (_long_normals, "normal-length"),
    (_extra_mesh, "unexpected-content"),
    (_morph_target, "unexpected-content"),
    (_skin, "unexpected-content"),
    (_animation, "unexpected-content"),
    (_bright_lamp, "unexpected-content"),
    (_other_forward, "unexpected-content"),
    (_hidden_node_data, "unexpected-content"),
]


def _put(name, value, position):
    def change(d, binary):
        at = _arm_vectors(d, name)[position]
        struct.pack_into("<f", binary, at + 4, value)

    return change


def _all_normals_nan(d, binary):
    for at in _arm_vectors(d, "NORMAL"):
        struct.pack_into("<3f", binary, at, *[float("nan")] * 3)


def _nan_translation(d, _):
    _node(d, "arm")["translation"][1] = float("nan")


def _huge_translation(d, _):
    _node(d, "arm")["translation"][1] = float("inf")


# Not numbers at all, so the reader must refuse the file instead of measuring it.
UNREADABLE = {
    "nan-position-first": _put("POSITION", float("nan"), 0),
    "nan-position-interior": _put("POSITION", float("nan"), 2),
    "infinite-position": _put("POSITION", float("inf"), 1),
    "nan-normal": _put("NORMAL", float("nan"), 1),
    "all-normals-nan": _all_normals_nan,
    "nan-translation": _nan_translation,
    "infinite-translation": _huge_translation,
}


def damaged(data: bytes, change) -> bytes:
    document, binary = read_glb(data)
    binary = bytearray(binary)
    change(document, binary)
    return pack(document, bytes(binary))
