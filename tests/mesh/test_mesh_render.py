"""Orthographic views: sizes are measured in the PNG files, not taken from the renderer."""

import importlib.util
import json
import os
import struct
import zlib
from pathlib import Path
from uuid import UUID

import pytest

from ves.assembly import Assembly, Material, MaterialSlot, PartDefinition, PartInstance, Transform
from ves.mesh import render, toolchain
from ves.mesh.bridge import WORKER, BridgeError, export_assembly
from ves.mesh.fixture import synthetic_assembly, synthetic_shapes
from ves.mesh.render import DEFAULT_VIEWS, VIEWS, render_views
from ves.mesh.tessellate import PartShape

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


def read_png(path: Path):
    import numpy as np

    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    at, packed = 8, b""
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + size]
        assert zlib.crc32(kind + body) == struct.unpack(">I", data[at + 8 + size :][:4])[0]
        if kind == b"IHDR":
            width, height, bits, colour = struct.unpack(">IIBB", body[:10])
        packed += body if kind == b"IDAT" else b""
        at += size + 12
    assert bits == 8 or (bits, colour) == (16, 0)
    channels = {0: 1, 2: 3}[colour]
    rows = np.frombuffer(zlib.decompress(packed), np.uint8).reshape(height, -1)
    assert rows.shape[1] == 1 + width * channels * bits // 8
    assert not rows[:, 0].any()  # Unfiltered rows.
    if bits == 16:
        return rows[:, 1:].copy().view(">u2")
    pixels = rows[:, 1:].reshape(height, width, channels)
    return pixels[..., 0] if channels == 1 else pixels


def scene(*shapes, visible=None):
    """One instance per shape, placed at the origin."""
    parts, instances, supplied = [], [], {}
    for number, shape in enumerate(shapes, 1):
        part = PartDefinition(
            part_id=UUID(int=number),
            revision=1,
            slug=f"part-{number}",
            family="synthetic",
            generator="tests",
            generator_version="1",
            geometry_kind="cad",
            unknown_reasons={"bounds": "Synthetic", "mass_kg": "Synthetic"},
            provenance="Synthetic render fixture",
        )
        parts.append(part)
        supplied[part.part_id, 1] = PartShape(shape)
        instances.append(
            PartInstance(
                instance_id=UUID(int=100 + number),
                slug=f"instance-{number}",
                part_id=part.part_id,
                part_revision=1,
                transform=Transform(),
                visible=visible is None or number in visible,
            )
        )
    return Assembly(parts=parts, instances=instances), supplied


def block(low, high):
    from build123d import Align, Box, Pos

    size = [b - a for a, b in zip(low, high, strict=True)]
    return Pos(*low) * Box(*size, align=(Align.MIN, Align.MIN, Align.MIN))


# A plate with a post at its front left corner. All sizes and offsets differ, so a swapped or
# mirrored axis, a wrong origin and a wrong scale each give other numbers.
PLATE = ((-310, -75, 40), (190, 165, 170))
POST = ((130, 105, 170), (190, 165, 260))


def measure(folder: Path, name: str, kind="mask"):
    """Extent of the set pixels in mm: least and greatest along right, then along down."""
    import numpy as np

    view = json.loads((folder / f"{name}.json").read_text("utf-8"))
    pixels = read_png(folder / view["images"][kind]["file"])
    assert pixels.shape == (view["height_px"], view["width_px"])
    assert set(np.unique(pixels)) <= {0, 255}
    found = []
    for axis, origin in ((0, view["origin_px"][0]), (1, view["origin_px"][1])):
        used = np.flatnonzero(pixels.any(axis=axis))
        found += [(v - origin) * view["mm_per_pixel"] for v in (used[0], used[-1] + 1)]
    return found


@pytest.mark.parametrize("scale", [0.5, 2.5])
def test_known_part_measures_correctly_in_every_view(blender, tmp_path, scale):
    assembly, shapes = scene(block(*PLATE) + block(*POST))
    out = tmp_path / "out"
    report = render_views(assembly, shapes, out, mm_per_pixel=scale, views=tuple(VIEWS))
    assert report["status"] == "pass"
    x, y, z = (-310, 190), (-75, 165), (40, 260)
    expected = {
        "left": [-x[1], -x[0], -z[1], -z[0]],
        "right": [*x, -z[1], -z[0]],
        "front": [*y, -z[1], -z[0]],
        "rear": [-y[1], -y[0], -z[1], -z[0]],
        "top": [-x[1], -x[0], *y],
        "underside": [-x[1], -x[0], -y[1], -y[0]],
    }
    for name, size in expected.items():
        assert measure(out, name) == pytest.approx(size, abs=scale / 2 + 1e-6), name

    def covered(name, x, y, z):
        view = json.loads((out / f"{name}.json").read_text("utf-8"))
        at = [
            origin + sum(a * b for a, b in zip((x, y, z), view[axis], strict=True)) / scale
            for origin, axis in zip(view["origin_px"], ("right", "down"), strict=True)
        ]
        return read_png(out / f"{name}.mask.png")[int(at[1]), int(at[0])] == 255

    # The post stands at the front (+X) and on the left (+Y).
    for name in ("left", "right", "front", "rear"):
        assert covered(name, 160, 135, 215)
        assert not covered(name, -200, -40, 215)


@pytest.mark.parametrize(
    "good,bad",
    [
        ("ortho_scale = width * scale", "ortho_scale = 1.01 * width * scale"),
        ("(width / 2 - column) * scale", "(width / 2 - column + 1) * scale"),
        ("scene.objects, 1):", "[], 1):"),
    ],
    ids=["scale-1-percent", "origin-1-pixel", "nothing-drawn"],
)
def test_wrong_camera_is_refused(blender, tmp_path, good, bad):
    source = WORKER.read_text("utf-8")
    assert source.count(good) == 1
    worker = tmp_path / "worker.py"
    worker.write_text(source.replace(good, bad), encoding="utf-8")
    assembly, shapes = scene(block(*PLATE) + block(*POST))
    out = tmp_path / "out"
    report = render_views(assembly, shapes, out, views=["left"], worker=worker)
    rule = "empty" if "[]" in bad else "scale"
    assert report["status"] == "fail" and rule in {f["rule"] for f in report["findings"]}
    assert not (out / "left.json").exists()
    if "1.01" in bad:  # The image itself is wrong too, by more than the measuring limit.
        width = read_png(out / "left.mask.png").any(axis=0).sum()
        assert abs(int(width) - 500) > 2


def test_edges_are_features_and_not_mesh_facets(blender, tmp_path):
    import numpy as np
    from build123d import Cylinder, Pos, Rot

    # A cylinder along X, a plate with a 3 mm step at x = 50, and two flush blocks that meet at 300.
    shapes = (
        Pos(-200, 0, 0) * Rot(0, 90, 0) * Cylinder(60, 200),
        block((0, -60, 0), (100, 60, 20)) + block((50, -60, 20), (100, 60, 23)),
        block((200, -60, 0), (300, 60, 20)),
        block((300, -60, 0), (400, 60, 20)),
    )
    assembly, supplied = scene(*shapes)
    render_views(assembly, supplied, tmp_path / "out", views=["right", "top"])
    view = json.loads((tmp_path / "out" / "top.json").read_text("utf-8"))
    edges = read_png(tmp_path / "out" / "top.edges.png")
    left, top = view["origin_px"]
    middle = edges[top]  # The image row at y = 0. Column c shows x = left - c.
    lines = sorted(left - np.flatnonzero(middle))
    expected = [-300, -100, 0, 50, 100, 200, 300, 400]
    assert len(lines) == len(expected)
    assert np.abs(np.array(lines) - expected).max() <= 1
    # Outlines, the 3 mm step at 50 and the flush joint at 300 have their own values.
    kinds = [int(middle[left - x]) for x in lines]
    assert view["edge_values"] == {"outline": 255, "boundary": 170, "crease": 85}
    assert kinds == [255, 255, 255, 170, 255, 255, 170, 255]
    # Nothing is drawn between the outlines of the cylinder.
    inside = edges[top - 57 : top + 57, left + 103 : left + 297]
    assert inside.size and not inside.any()


@pytest.mark.parametrize("crease,seen", [(20, True), (40, False)])
def test_crease_angle_is_an_input(blender, tmp_path, crease, seen):
    from build123d import Plane, Polyline, extrude, make_face

    # A ridge at x = 100 where the top turns by 30 degrees.
    drop = 100 * 0.5773502691896257
    outline = Polyline((0, -80), (0, 0), (100, 0), (200, -drop), (200, -80), close=True)
    ridge = extrude(Plane.XZ * make_face(outline), amount=120)
    assembly, shapes = scene(ridge)
    render_views(assembly, shapes, tmp_path / "out", views=["top"], crease_deg=crease)
    view = json.loads((tmp_path / "out" / "top.json").read_text("utf-8"))
    edges = read_png(tmp_path / "out" / "top.edges.png")
    assert view["crease_deg"] == crease
    column = view["origin_px"][0] - 100
    rows = edges[20:-20, column - 2 : column + 2].max(axis=1)
    assert (rows == (view["edge_values"]["crease"] if seen else 0)).all()


def test_folds_of_a_turned_block_are_creases_and_not_steps(blender, tmp_path):
    import numpy as np
    from build123d import Box, Rot

    # A lone convex block has outlines and folds only, seen here at uneven, partly flat angles.
    for number, angles in enumerate([(25, 40, 10), (3, 80, 5), (50, 5, 70)]):
        assembly, shapes = scene(Rot(*angles) * Box(300, 200, 120))
        out = tmp_path / str(number)
        render_views(assembly, shapes, out, views=tuple(VIEWS))
        for name in VIEWS:
            assert set(np.unique(read_png(out / f"{name}.edges.png"))) == {0, 85, 255}, name


def pixel_at(folder, name, kind, point):
    """The view document and the pixel under a point in the VES frame."""
    view = json.loads((folder / f"{name}.json").read_text("utf-8"))
    column, row = (
        origin + sum(a * b for a, b in zip(point, view[axis], strict=True)) / view["mm_per_pixel"]
        for origin, axis in zip(view["origin_px"], ("right", "down"), strict=True)
    )
    return view, read_png(folder / view["images"][kind]["file"])[int(row), int(column)]


def test_depth_gives_the_place_of_the_surface(blender, tmp_path):
    out = tmp_path / "block"
    assembly, shapes = scene(block(*PLATE) + block(*POST))
    render_views(assembly, shapes, out, views=tuple(VIEWS))
    # A point on the outer face in each view, and the coordinate that the depth must give.
    seen = {
        "left": ((-100, 165, 100), 165),
        "right": ((-100, -75, 100), 75),
        "front": ((190, 0, 100), 190),
        "rear": ((-310, 0, 100), 310),
        "top": ((160, 135, 260), 260),
        "underside": ((0, 0, 40), -40),
    }
    for name, (point, expected) in seen.items():
        view, value = pixel_at(out, name, "depth", point)
        coding = view["depth"]
        assert coding["mm_per_step"] == 0.01
        toward = sum(a * b for a, b in zip(point, coding["toward_viewer"], strict=True))
        assert toward == expected
        found = coding["offset_mm"] + int(value) * coding["mm_per_step"]
        assert found == pytest.approx(expected, abs=0.01), name
        depth = read_png(out / f"{name}.depth.png")
        assert ((depth > 0) == (read_png(out / f"{name}.mask.png") > 0)).all()
    view, value = pixel_at(out, "top", "depth", (-100, 0, 170))  # The plate below the post.
    assert view["depth"]["offset_mm"] + int(value) * 0.01 == pytest.approx(170, abs=0.01)


def test_depth_of_a_curved_part_matches_its_triangles(blender, tmp_path):
    import numpy as np
    from build123d import Sphere

    # Too deep for steps of 0.01 mm. Each triangle is intersected here without Blender.
    out, scale = tmp_path / "ball", 4
    assembly, shapes = scene(Sphere(800))
    render_views(assembly, shapes, out, views=["front"], mm_per_pixel=scale)
    view = json.loads((out / "front.json").read_text("utf-8"))
    (part,) = json.loads((out / "job.json").read_text("utf-8"))["parts"]
    axes = np.array([view["right"], view["down"], view["depth"]["toward_viewer"]], float)
    points = np.array(part["positions_mm"]).reshape(-1, 3) @ axes.T
    points[:, :2] = points[:, :2] / scale + view["origin_px"]
    expected = np.full((view["height_px"], view["width_px"]), -np.inf)
    facing = np.zeros(expected.shape)
    for a, b, c in points[np.array(part["triangles"]).reshape(-1, 3)]:
        u, v = b - a, c - a
        area = u[0] * v[1] - u[1] * v[0]
        if abs(area) < 1e-9:
            continue
        low = np.floor(np.minimum(np.minimum(a, b), c)[:2]).astype(int)
        high = np.ceil(np.maximum(np.maximum(a, b), c)[:2]).astype(int)
        x = np.arange(low[0], high[0]) + 0.5 - a[0]
        y = (np.arange(low[1], high[1]) + 0.5 - a[1])[:, None]
        s, t = (x * v[1] - y * v[0]) / area, (y * u[0] - x * u[1]) / area
        depth = np.where((s >= 0) & (t >= 0) & (s + t <= 1), a[2] + s * u[2] + t * v[2], -np.inf)
        place = expected[low[1] : high[1], low[0] : high[0]]
        normal = np.cross(u * (scale, scale, 1), v * (scale, scale, 1))
        nearest = depth > place
        place[nearest] = depth[nearest]
        turned = abs(normal[2]) / np.linalg.norm(normal)
        facing[low[1] : high[1], low[0] : high[0]][nearest] = turned

    values, coding = read_png(out / "front.depth.png"), view["depth"]
    assert coding["mm_per_step"] == 0.05
    both = (values > 0) & np.isfinite(expected)
    assert (both != (values > 0)).sum() + (both != np.isfinite(expected)).sum() <= 5
    found = coding["offset_mm"] + values * coding["mm_per_step"]
    # Square to the surface: half a step, and Blender's 0.005 pixel around each centre.
    error = np.abs(found - expected)[both] * facing[both]
    assert both.sum() > 120_000 and error.max() < 0.025 + 0.005 * 2**0.5 * scale + 0.002


def test_wrong_depth_is_refused(blender, tmp_path):
    good = 'position[hit] @ back - coding["offset_mm"]'
    source = WORKER.read_text("utf-8")
    assert source.count(good) == 1
    worker = tmp_path / "worker.py"
    worker.write_text(source.replace(good, good.replace("@ back", "@ -back")), encoding="utf-8")
    assembly, shapes = scene(block(*PLATE))
    report = render_views(assembly, shapes, tmp_path / "out", views=["left"], worker=worker)
    assert [f["rule"] for f in report["findings"]] == ["depth"]


@pytest.mark.parametrize("beside", [True, False], ids=["beside", "in-front"])
def test_a_missing_part_is_refused(blender, tmp_path, beside):
    good = 'not node["ves_visible"]'
    source = WORKER.read_text("utf-8")
    assert source.count(good) == 1
    worker = tmp_path / "worker.py"
    worker.write_text(source.replace(good, f"{good} or number == 2"), encoding="utf-8")
    low = (300, 0, 0) if beside else (40, 40, 100)
    second = block(low, [v + 20 for v in low])
    assembly, shapes = scene(block((0, 0, 0), (100, 100, 100)), second)
    assert render_views(assembly, shapes, tmp_path / "good", views=["top"])["status"] == "pass"
    report = render_views(assembly, shapes, tmp_path / "bad", views=["top"], worker=worker)
    missing = {"view": "top", "rule": "missing", "instances": ["instance-2"]}
    assert report["findings"] == [missing] and not (tmp_path / "bad" / "top.json").exists()


def test_light_direction_moves_the_shading(blender, tmp_path):
    from build123d import Rot

    # Seen from above, a roof whose slopes face image left (+X) and image right (-X).
    roof = Rot(0, 45, 0) * block((-50, -50, -50), (50, 50, 50))
    assembly, shapes = scene(roof)
    found = {}
    for name, light in (("left", (-3, 0, 3)), ("right", (3, 0, 3)), ("up", (0, 0.6, 1))):
        out = tmp_path / name
        render_views(assembly, shapes, out, views=["top"], light=light)
        found[name] = [int(pixel_at(out, "top", "shaded", (x, 0, 0))[1][0]) for x in (30, -30)]
        view = pixel_at(out, "top", "shaded", (0, 0, 0))[0]
        if name == "left":  # Image left is +X in the top view.
            assert view["light"] == pytest.approx([0.5**0.5, 0, 0.5**0.5])
    assert found["left"][0] > found["left"][1] + 50
    assert found["right"][1] > found["right"][0] + 50
    assert abs(found["up"][0] - found["up"][1]) <= 1


def test_same_input_gives_the_same_files(blender, tmp_path):
    runs = []
    for name in ("one", "two"):
        report = render_views(synthetic_assembly(), synthetic_shapes(), tmp_path / name)
        assert report["status"] == "pass"
        files = {p.name: p.read_bytes() for p in (tmp_path / name).iterdir()}
        assert files.pop("blender.log")
        runs.append(files)
    assert runs[0] == runs[1]
    assert {f"{v}.json" for v in DEFAULT_VIEWS} <= set(runs[0])


def test_moving_the_mesh_never_moves_the_pixel_grid(blender, tmp_path):
    for name, shift in (("a", 0), ("b", 0.4)):
        low, high = PLATE
        moved = block((low[0] + shift, *low[1:]), (high[0] + shift, *high[1:]))
        assembly, shapes = scene(moved)
        render_views(assembly, shapes, tmp_path / name, views=["left"], mm_per_pixel=1)
        view = json.loads((tmp_path / name / "left.json").read_text("utf-8"))
        assert all(isinstance(v, int) for v in view["origin_px"])
        assert measure(tmp_path / name, "left")[0] == pytest.approx(-190 - shift, abs=0.5)


def test_only_visible_parts_are_drawn_and_glass_is_solid(blender, tmp_path):
    near, far = block((0, 0, 0), (50, 50, 50)), block((400, 0, 0), (450, 50, 50))
    assembly, shapes = scene(near, far, visible={1})
    glass = Material(
        material_id=UUID(int=900), slug="glass", base_color_rgba=(0, 0, 1, 0), transmission=1.0
    )
    slot = MaterialSlot(name="pane", material_id=glass.material_id)
    part = assembly.parts[0].model_copy(update={"material_slots": [slot]})
    assembly = assembly.model_copy(
        update={"materials": [glass], "parts": [part, assembly.parts[1]]}
    )
    render_views(assembly, shapes, tmp_path / "out", views=["top"])
    assert measure(tmp_path / "out", "top") == [-50, 0, 0, 50]
    shaded = read_png(tmp_path / "out" / "top.shaded.png")
    red, _, blue = shaded[shaded.shape[0] // 2, shaded.shape[1] // 2]
    assert blue > 100 and red < 20
    assert (shaded[0, 0] == 255).all()


def test_unusable_requests_are_refused_before_blender_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "run_worker", lambda *a, **k: pytest.fail("Blender was started"))
    assembly, shapes = scene(block(*PLATE))
    for values, message in (
        ({"mm_per_pixel": 0}, "mm_per_pixel"),
        ({"mm_per_pixel": float("nan")}, "mm_per_pixel"),
        ({"mm_per_pixel": 0.01}, "Use more mm_per_pixel"),
        ({"crease_deg": 0}, "crease_deg"),
        ({"step_mm": -1}, "step_mm"),
        ({"light": (0, 0, 0)}, "light"),
        ({"light": (0, float("nan"), 1)}, "light"),
        ({"light": (0, 1)}, "light"),
        ({"views": []}, "views"),
        ({"views": ["left", "left"]}, "views"),
        ({"views": ["../left"]}, "views"),
    ):
        with pytest.raises(ValueError, match=message):
            render_views(assembly, shapes, tmp_path / "out", **values)
    hidden, shapes = scene(block(*PLATE), visible=set())
    with pytest.raises(ValueError, match="no visible"):
        render_views(hidden, shapes, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cancelled_render_says_so(blender, tmp_path):
    assembly, shapes = scene(block(*PLATE))
    with pytest.raises(BridgeError) as stopped:
        render_views(assembly, shapes, tmp_path / "out", cancelled=lambda: True)
    assert stopped.value.code == "cancelled"
    report = json.loads((tmp_path / "out" / "report.json").read_text("utf-8"))
    assert report["status"] == "fail" and report["code"] == "cancelled"
    assert not list((tmp_path / "out").glob("left*"))


def test_relative_blender_path_works(blender, tmp_path, monkeypatch):
    real = Path(os.environ["VES_BLENDER_PATH"]).absolute()
    monkeypatch.chdir(real.parent)
    monkeypatch.setenv("VES_BLENDER_PATH", real.name)
    assert toolchain.find_blender() == real
    assembly, shapes = synthetic_assembly(), synthetic_shapes()
    assert export_assembly(assembly, shapes, tmp_path / "out")["status"] == "pass"
