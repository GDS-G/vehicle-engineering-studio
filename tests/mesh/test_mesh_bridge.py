"""CAD tessellation, and the real Blender bridge when VES_BLENDER_PATH is set."""

import importlib.util
import math
import os

import pytest
from mesh_support import DAMAGE, damaged

from ves.assembly import inspect_assembly, world_transforms
from ves.mesh.bridge import BridgeError, export_assembly, run_blender, run_validator
from ves.mesh.check import check_glb
from ves.mesh.fixture import synthetic_assembly, synthetic_shapes
from ves.mesh.job import Tolerance
from ves.mesh.tessellate import PartShape, build_job, tessellate

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


@pytest.fixture(scope="module")
def blender():
    if not os.environ.get("VES_BLENDER_PATH"):
        # CI sets VES_REQUIRE_BLENDER, so a broken setup cannot pass as a skip.
        if os.environ.get("VES_REQUIRE_BLENDER"):
            pytest.fail("VES_REQUIRE_BLENDER is set but VES_BLENDER_PATH is not")
        pytest.skip("VES_BLENDER_PATH is not set; see docs/runbooks/blender.md")


@pytest.fixture(scope="module")
def source():
    assembly = synthetic_assembly()
    return assembly, build_job(assembly, synthetic_shapes())


@pytest.fixture(scope="module")
def export(blender, source, tmp_path_factory):
    return run_blender(source[1], tmp_path_factory.mktemp("bridge") / "out")


def volume(part) -> float:
    p, total = part.positions_mm, 0.0
    for i in range(0, len(part.triangles), 3):
        a, b, c = (p[3 * t : 3 * t + 3] for t in part.triangles[i : i + 3])
        total += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
    return total / 6


def test_tessellation_is_closed_outward_and_uses_every_slot(source):
    assembly, job = source
    shapes = synthetic_shapes()
    assert inspect_assembly(assembly) == []
    for part in job.parts:
        cad = shapes[part.part_id, part.revision].shape
        # A hole, missing face or reversed winding would change the signed volume far more.
        assert volume(part) == pytest.approx(cad.volume, rel=0.02)
        assert set(part.triangle_slots) == set(range(len(part.material_slots)))
        assert all(
            math.isclose(math.hypot(*part.normals[i : i + 3]), 1, abs_tol=1e-6)
            for i in range(0, len(part.normals), 3)
        )
    hub = job.parts[2]
    lamp = [i for i, s in enumerate(hub.triangle_slots) if hub.material_slots[s].name == "lamp"]
    heights = [hub.positions_mm[3 * hub.triangles[3 * i + k] + 2] for i in lamp for k in range(3)]
    assert min(heights) == pytest.approx(80)  # Slots follow the caller's face order.


@pytest.mark.parametrize("chordal", [2.0, 0.1])
def test_chordal_tolerance_holds_on_a_cylinder(chordal):
    from build123d import Cylinder

    definition = synthetic_assembly().parts[1]
    shape = Cylinder(90, 40)
    limits = Tolerance(chordal_mm=chordal, angular_rad=1.5)
    part = tessellate(definition, PartShape(shape), limits)
    worst = 0.0
    for i in range(0, len(part.triangles), 3):
        rows = part.triangles[i : i + 3]
        if any(abs(part.normals[3 * t + 2]) > 1e-6 for t in rows):
            continue  # An end cap. Its long edges lie in the flat face.
        corners = [part.positions_mm[3 * t : 3 * t + 3] for t in rows]
        assert all(math.hypot(*p[:2]) == pytest.approx(90, abs=1e-5) for p in corners)
        for a, b in zip(corners, corners[1:] + corners[:1], strict=True):
            worst = max(worst, 90 - math.hypot((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    print(f"largest measured deviation {worst:.4f} mm")
    assert 0 < worst <= chordal


def test_several_slots_need_one_valid_name_per_face():
    bracket = synthetic_assembly().parts[0]
    shape = synthetic_shapes()[bracket.part_id, 1].shape
    for names in (None, ["body"], ["missing"] * len(shape.faces())):
        with pytest.raises(ValueError, match="slot"):
            tessellate(bracket, PartShape(shape, names), Tolerance())


def test_export_matches_the_source_assembly(blender, source, tmp_path):
    assembly, _ = source
    report = export_assembly(assembly, synthetic_shapes(), tmp_path / "out")
    assert report["findings"] == [] and report["status"] == "pass"
    assert report["instances"] == 4 and report["meshes"] == 3
    # The far corner is only right if parent and child transforms combine in the right order.
    hub = next(i for i in assembly.instances if i.slug.startswith("synthetic"))
    assert world_transforms(assembly)[hub.instance_id].translation_mm != pytest.approx(
        hub.transform.translation_mm, abs=100
    )
    assert (tmp_path / "out" / "report.json").is_file()


@pytest.mark.parametrize("change,rule", DAMAGE, ids=[d[0].__name__ for d in DAMAGE])
def test_damage_to_blender_output_is_found(export, source, change, rule):
    assembly, job = source
    data = damaged(export.glb.read_bytes(), change)
    report = check_glb(data, assembly, job, export.job_sha256)
    assert rule in {f["rule"] for f in report["findings"]}


def test_khronos_validator_reports_no_errors(export):
    report = run_validator(export.glb)
    if report is None:
        if os.environ.get("VES_REQUIRE_BLENDER"):
            pytest.fail("VES_GLTF_VALIDATOR_PATH is not set")
        pytest.skip("VES_GLTF_VALIDATOR_PATH is not set")
    assert report["issues"]["numErrors"] == 0, report["issues"]["messages"]


def test_existing_output_is_never_overwritten(export, source):
    before = export.glb.read_bytes()
    with pytest.raises(FileExistsError):
        run_blender(source[1], export.glb.parent)
    assert export.glb.read_bytes() == before


def test_blender_process_is_limited(blender, source, tmp_path, monkeypatch):
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(60)\n")
    with pytest.raises(BridgeError, match="exceeded"):
        run_blender(source[1], tmp_path / "slow", timeout=5, worker=slow)
    monkeypatch.setenv("VES_API_TOKEN", "secret-for-test")
    broken = tmp_path / "broken.py"
    broken.write_text(
        "import os\nprint('TOKEN', os.environ.get('VES_API_TOKEN'))\nraise ValueError('stop')\n"
    )
    with pytest.raises(BridgeError, match="exit code 3"):
        run_blender(source[1], tmp_path / "broken", worker=broken)
    assert "TOKEN None" in (tmp_path / "broken" / "blender.log").read_text("utf-8")
