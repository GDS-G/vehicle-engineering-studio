"""Blender worker: build a scene from one VES mesh job, then export it as GLB or render views.

Run by ves.mesh.bridge inside Blender's own Python. It reads only the given JSON job and evaluates
nothing from it. Conversion happens once each: millimetres to metres in this file (MM_TO_M), and
Z-up to Y-up in Blender's glTF exporter (export_yup). Views keep the VES axes.
"""

import argparse
import hashlib
import json
import os
import struct
import sys
import tempfile
import zlib

import bpy
import numpy as np
from mathutils import Matrix, Quaternion

SCHEMA = "ves.mesh-job.v1"
VIEWS_SCHEMA = "ves.view-settings.v1"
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


def write_png(path, image):
    """Grey (H, W) in 8 or 16 bits, or 8-bit RGB (H, W, 3), top row first, not colour managed."""
    height, width = image.shape[:2]
    bits = 8 * image.itemsize
    if bits == 16:  # PNG stores the high byte first.
        image = image.astype(">u2").view(np.uint8)

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", width, height, bits, 2 if image.ndim == 3 else 0, 0, 0, 0)
    rows = image.reshape(height, -1)
    filtered = np.hstack([np.zeros((height, 1), np.uint8), rows])
    with open(path, "xb") as stream:
        stream.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header))
        stream.write(chunk(b"IDAT", zlib.compress(filtered.tobytes(), 6)) + chunk(b"IEND", b""))


def prepare_render(folder):
    """Cycles on the CPU with one ray through each pixel centre. It needs no graphics card."""
    scene = bpy.context.scene
    for number, node in enumerate(scene.objects, 1):
        node.pass_index = number  # Blender keeps this in 16 bits. render.py refuses more.
        node.hide_render = not node["ves_visible"]
    for material in bpy.data.materials:  # Every surface is solid here, glass and metal too.
        shader = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        shader.inputs["Alpha"].default_value = 1.0
        shader.inputs["Metallic"].default_value = 0.0
        shader.inputs["Transmission Weight"].default_value = 0.0
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = 0
    scene.cycles.pixel_filter_type = "BOX"
    scene.cycles.filter_width = 0.01
    scene.render.film_transparent = True
    scene.render.resolution_percentage = 100
    layer = bpy.context.view_layer
    layer.use_pass_position = layer.use_pass_normal = True
    layer.use_pass_object_index = layer.use_pass_diffuse_color = True
    scene.use_nodes = True
    tree = scene.node_tree
    tree.nodes.clear()
    source = tree.nodes.new("CompositorNodeRLayers")
    target = tree.nodes.new("CompositorNodeOutputFile")
    target.base_path = folder
    target.format.file_format = "OPEN_EXR"
    target.format.color_mode = "RGB"
    target.format.color_depth = "32"
    target.format.exr_codec = "NONE"
    target.file_slots.clear()
    for name in ("Position", "Normal", "IndexOB", "DiffCol"):
        target.file_slots.new(name)
        tree.links.new(source.outputs[name], target.inputs[name])
    camera = bpy.data.cameras.new("view")
    camera.type = "ORTHO"
    camera.sensor_fit = "HORIZONTAL"
    scene.camera = bpy.data.objects.new("view", camera)
    scene.collection.objects.link(scene.camera)


def read_pass(folder, name, width, height):
    path = os.path.join(folder, f"{name}{bpy.context.scene.frame_current:04d}.exr")
    image = bpy.data.images.load(path)
    if tuple(image.size) != (width, height):
        raise SystemExit(f"{name} has the wrong size")
    values = np.empty(width * height * 4, np.float32)
    image.pixels.foreach_get(values)
    bpy.data.images.remove(image)
    os.remove(path)
    return values.reshape(height, width, 4)[::-1, :, :3]  # Blender stores the bottom row first.


def find_edges(ids, position, normal, right, down, settings):
    """Mark the nearer pixel of each neighbouring pair that the surface does not join smoothly.

    A pixel with several kinds of edge keeps the highest value.
    """
    values, back = settings["edge_values"], np.cross(right, -down)
    height, facing = position @ back, np.maximum(normal @ back, 1e-3)
    depth = np.where(ids > 0, height, -np.inf)
    edges = np.zeros(ids.shape, np.uint8)
    limit = np.cos(np.radians(settings["crease_deg"]))
    for axis, across in ((0, down), (1, right)):
        # Rise of the tangent plane of each pixel over the distance to the next pixel.
        slope = -(normal @ across) / facing * settings["mm_per_pixel"]
        a = tuple(slice(None, -1) if i == axis else slice(None) for i in (0, 1))
        b = tuple(slice(1, None) if i == axis else slice(None) for i in (0, 1))
        both = (ids[a] > 0) & (ids[b] > 0)
        crease = np.einsum("ijk,ijk->ij", normal[a], normal[b]) < limit
        # The two tangent planes meet between the pixels on a smooth surface and at a fold. At a
        # step they stay apart, by the smaller of their distances at the two pixels.
        rise = height[b] - height[a]
        at_a, at_b = slope[b] - rise, slope[a] - rise
        gap = np.where(at_a * at_b > 0, np.minimum(np.abs(at_a), np.abs(at_b)), 0)
        gap = gap * np.maximum(facing[a], facing[b])
        # Near an outline a facet differs from its smooth normal, more so over a long distance.
        distance = np.hypot(rise, settings["mm_per_pixel"])
        step = gap > np.maximum(settings["step_mm"], 0.3 * distance)
        found = np.zeros(both.shape, np.uint8)
        found[both & crease] = values["crease"]
        found[both & (step | (ids[a] != ids[b]))] = values["boundary"]
        found[(ids[a] > 0) != (ids[b] > 0)] = values["outline"]
        nearer = depth[a] >= depth[b]
        np.maximum(edges[a], found * nearer, out=edges[a])
        np.maximum(edges[b], found * ~nearer, out=edges[b])
    return edges


def shade(colour, normal, light):
    linear = np.clip(colour * (0.25 + 0.75 * np.clip(normal @ light, 0, 1))[..., None], 0, 1)
    return np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)


def render_view(view, settings, folder, output):
    scene, camera = bpy.context.scene, bpy.context.scene.camera
    scale, width, height = settings["mm_per_pixel"], view["width_px"], view["height_px"]
    right, down = np.array(view["right"], float), np.array(view["down"], float)
    back = np.cross(right, -down)  # From the vehicle towards the viewer.
    column, row = view["origin_px"]
    near, far = view["depth_mm"]  # Along back: the closest and the most distant point.
    centre = (width / 2 - column) * scale * right + (height / 2 - row) * scale * down
    place = np.eye(4)
    place[:3, :3] = np.stack([right, -down, back], axis=1)
    place[:3, 3] = (centre + (near + 1000) * back) * MM_TO_M
    camera.matrix_world = Matrix(place.tolist())
    camera.data.ortho_scale = width * scale * MM_TO_M
    camera.data.clip_start = 0.1
    camera.data.clip_end = (near - far + 2000) * MM_TO_M
    scene.render.resolution_x, scene.render.resolution_y = width, height
    bpy.ops.render.render()

    ids = np.rint(read_pass(folder, "IndexOB", width, height)[..., 0]).astype(np.int32)
    position = read_pass(folder, "Position", width, height) / np.float32(MM_TO_M)
    normal = read_pass(folder, "Normal", width, height).copy()
    normal /= np.maximum(np.linalg.norm(normal, axis=2, keepdims=True), 1e-6)
    normal[normal @ back < 0] *= -1
    colour = read_pass(folder, "DiffCol", width, height)
    hit = ids > 0
    result = {"pixels": int(hit.sum()), "bounds_px": None, "mapping_error_px": None}
    depth, coding = np.zeros(ids.shape, np.uint16), view["depth"]
    if hit.any():
        # The surface point under each pixel must be where the stated scale and origin put it.
        across = position @ right / scale + column - (np.arange(width) + 0.5)
        along = position @ down / scale + row - (np.arange(height) + 0.5)[:, None]
        error = np.maximum(np.abs(across), np.abs(along))[hit]
        result["mapping_error_px"] = float(error.max())
        steps = np.rint((position[hit] @ back - coding["offset_mm"]) / coding["mm_per_step"])
        result["depth_steps"] = [int(steps.min()), int(steps.max())]
        depth[hit] = np.clip(steps, 1, 65535)
        columns, rows_hit = np.flatnonzero(hit.any(axis=0)), np.flatnonzero(hit.any(axis=1))
        result["bounds_px"] = [int(columns[0]), int(rows_hit[0])]
        result["bounds_px"] += [int(columns[-1]) + 1, int(rows_hit[-1]) + 1]
    edges = find_edges(ids, position, normal, right, down, settings)
    shaded = np.where(hit[..., None], shade(colour, normal, np.array(view["light"])), 1.0)
    base = os.path.join(output, view["view"])
    write_png(base + ".shaded.png", np.rint(shaded * 255).astype(np.uint8))
    write_png(base + ".mask.png", hit.astype(np.uint8) * 255)
    write_png(base + ".edges.png", edges)
    write_png(base + ".depth.png", depth)
    return result


def render_views(settings, output):
    if settings.get("schema_version") != VIEWS_SCHEMA or settings.get("units") != "mm":
        raise SystemExit("Unsupported view settings")
    with tempfile.TemporaryDirectory() as folder:
        prepare_render(folder)
        measured = {
            v["view"]: render_view(v, settings, folder, os.path.dirname(output))
            for v in settings["views"]
        }
    with open(output, "x", encoding="utf-8") as stream:
        json.dump(measured, stream, allow_nan=False)


def export_glb(output):
    partial = output + ".partial.glb"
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
    os.replace(partial, output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--views")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    if os.path.exists(args.output):
        raise SystemExit("Output already exists")
    with open(args.job, "rb") as stream:
        data = stream.read()
    job = json.loads(data)
    if job.get("schema_version") != SCHEMA or job.get("units") != "mm":
        raise SystemExit("Unsupported mesh job")
    build_scene(job, hashlib.sha256(data).hexdigest())
    if args.views:
        with open(args.views, encoding="utf-8") as stream:
            render_views(json.load(stream), args.output)
    else:
        export_glb(args.output)
    print("VES_BLENDER_VERSION " + bpy.app.version_string)


if __name__ == "__main__":
    main()
