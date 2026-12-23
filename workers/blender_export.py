"""Blender worker: build a scene from one VES mesh job and export it as GLB.

Run by ves.mesh.bridge inside Blender's own Python. It reads only the given JSON job and evaluates
nothing from it. Conversion happens once each: millimetres to metres in this file (MM_TO_M), and
Z-up to Y-up in Blender's glTF exporter (export_yup).
"""

import argparse
import hashlib
import json
import os
import sys

import bpy
from mathutils import Quaternion

SCHEMA = "ves.mesh-job.v1"
MM_TO_M = 0.001


def rows(flat, size=3):
    return [tuple(flat[i : i + size]) for i in range(0, len(flat), size)]


def build_material(data):
    material = bpy.data.materials.new(data["slug"])
    material["ves_material_id"] = data["material_id"]
    material["ves_slug"] = data["slug"]
    material.use_nodes = True
    shader = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    red, green, blue, alpha = data["base_color_rgba"]
    shader.inputs["Base Color"].default_value = (red, green, blue, 1.0)
    shader.inputs["Alpha"].default_value = alpha
    shader.inputs["Metallic"].default_value = data["metallic"]
    shader.inputs["Roughness"].default_value = data["roughness"]
    shader.inputs["Transmission Weight"].default_value = data["transmission"]
    shader.inputs["Emission Color"].default_value = (*data["emissive_rgb"], 1.0)
    shader.inputs["Emission Strength"].default_value = 1.0 if any(data["emissive_rgb"]) else 0.0
    return material


def build_mesh(data, materials):
    mesh = bpy.data.meshes.new(data["slug"])
    positions = [tuple(v * MM_TO_M for v in row) for row in rows(data["positions_mm"])]
    mesh.from_pydata(positions, [], rows(data["triangles"]))
    for slot in data["material_slots"]:
        mesh.materials.append(materials.get(slot["material_id"]))
    slots = data["triangle_slots"]
    mesh.polygons.foreach_set("material_index", [max(0, s) for s in slots])
    mesh.polygons.foreach_set("use_smooth", [True] * len(slots))
    mesh.normals_split_custom_set_from_vertices(rows(data["normals"]))
    mesh.update()
    mesh["ves_part_id"] = data["part_id"]
    mesh["ves_part_revision"] = data["revision"]
    mesh["ves_slug"] = data["slug"]
    # The exporter writes one primitive per used slot, in slot order.
    used = [data["material_slots"][i]["name"] for i in sorted(set(slots)) if i >= 0]
    if used:
        mesh["ves_primitive_slots"] = [{"name": name} for name in used]
    return mesh


def build_scene(job, digest):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene["ves_job_sha256"] = digest
    scene["ves_forward"] = "+X"
    scene["ves_chordal_mm"] = job["tolerance"]["chordal_mm"]
    scene["ves_angular_rad"] = job["tolerance"]["angular_rad"]
    materials = {m["material_id"]: build_material(m) for m in job["materials"]}
    meshes = {(p["part_id"], p["revision"]): build_mesh(p, materials) for p in job["parts"]}
    objects = {}
    for item in job["instances"]:
        node = bpy.data.objects.new(item["slug"], meshes[item["part_id"], item["part_revision"]])
        node["ves_instance_id"] = item["instance_id"]
        node["ves_part_id"] = item["part_id"]
        node["ves_part_revision"] = item["part_revision"]
        node["ves_slug"] = item["slug"]
        node["ves_visible"] = item["visible"]
        node["ves_collision_role"] = item["collision_role"]
        x, y, z, w = item["transform"]["rotation_xyzw"]
        node.rotation_mode = "QUATERNION"
        node.rotation_quaternion = Quaternion((w, x, y, z))
        node.location = [v * MM_TO_M for v in item["transform"]["translation_mm"]]
        scene.collection.objects.link(node)
        objects[item["instance_id"]] = node
    for item in job["instances"]:
        if item["parent_id"] is not None:
            # Plain assignment keeps the parent inverse at identity, so transforms stay local.
            objects[item["instance_id"]].parent = objects[item["parent_id"]]
    bpy.context.view_layer.update()


def limit_memory(megabytes):
    """Cap this process on Linux. Windows has no equivalent, and macOS ignores it."""
    if megabytes and sys.platform == "linux":
        import resource

        size = megabytes * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (size, size))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--memory-mb", type=int, default=0)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    limit_memory(args.memory_mb)
    if os.path.exists(args.output):
        raise SystemExit("Output already exists")
    with open(args.job, "rb") as stream:
        data = stream.read()
    job = json.loads(data)
    if job.get("schema_version") != SCHEMA or job.get("units") != "mm":
        raise SystemExit("Unsupported mesh job")
    build_scene(job, hashlib.sha256(data).hexdigest())
    partial = args.output + ".partial.glb"
    bpy.ops.export_scene.gltf(
        filepath=partial,
        export_format="GLB",
        export_yup=True,
        export_extras=True,
        export_normals=True,
        export_texcoords=False,
        export_materials="EXPORT",
        export_image_format="NONE",
        export_animations=False,
        export_skins=False,
        export_morph=False,
        export_cameras=False,
        export_lights=False,
        export_apply=False,
    )
    os.replace(partial, args.output)
    print("VES_BLENDER_VERSION " + bpy.app.version_string)


if __name__ == "__main__":
    main()
