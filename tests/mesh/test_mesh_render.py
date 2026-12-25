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
    assert bits == 8
    channels = {0: 1, 2: 3}[colour]
    rows = np.frombuffer(zlib.decompress(packed), np.uint8).reshape(height, 1 + width * channels)
    assert not rows[:, 0].any()  # Unfiltered rows.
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
