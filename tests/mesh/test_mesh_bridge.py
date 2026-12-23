"""CAD tessellation, and the real Blender bridge when VES_BLENDER_PATH is set."""

import hashlib
import importlib.util
import json
import math
import os
import sys
import time
from pathlib import Path
from uuid import UUID

import pytest
from mesh_support import DAMAGE, UNREADABLE, damaged

from ves.assembly import (
    Assembly,
    PartInstance,
    SourceArtifact,
    Transform,
    inspect_assembly,
    world_transforms,
)
from ves.cad.worker import run_recipe
from ves.mesh import bridge
from ves.mesh.bridge import BridgeError, export_assembly, run_blender, run_validator
from ves.mesh.check import GlbError, check_glb
from ves.mesh.fixture import synthetic_assembly, synthetic_shapes
from ves.mesh.job import Tolerance
from ves.mesh.tessellate import PartShape, build_job, load_brep, tessellate
from ves.process import MEMORY_LIMITED

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]

CAD_FIXTURES = Path(__file__).parents[2] / "fixtures" / "cad"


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


def scooped_ball():
    """The kernel's own box is 48 mm too tall here."""
    from build123d import Pos, Rot, Sphere

    # Two balls of radius 50 whose centres are 70 apart meet at half that height.
    return (Sphere(50) - Pos(0, 0, 70) * Rot(30, 0, 0) * Sphere(50)).solid()


def test_bounds_follow_the_trimmed_surface():
    part = tessellate(synthetic_assembly().parts[1], PartShape(scooped_ball()), Tolerance())
    assert part.bounds.minimum_mm == pytest.approx((-50, -50, -50), abs=1e-6)
    assert part.bounds.maximum_mm == pytest.approx((50, 50, 35), abs=1e-6)


def test_unmeasurable_part_is_named(monkeypatch):
    from ves.cad import CadError, kernel

    def refuse(shape):
        raise CadError("kernel_error", "No point was found")

    monkeypatch.setattr(kernel, "exact_bounds", refuse)
    shape = synthetic_shapes()[synthetic_assembly().parts[1].part_id, 1]
    with pytest.raises(ValueError, match="arm: kernel_error"):
        tessellate(synthetic_assembly().parts[1], shape, Tolerance())


def test_pointed_and_round_shapes_have_usable_normals():
    from build123d import Cone, Sphere, Torus

    part = synthetic_assembly().parts[1]
    for shape in (Cone(20, 0, 40), Sphere(25), Torus(40, 9)):
        assert tessellate(part, PartShape(shape), Tolerance()).triangles  # JobPart checks them.


def with_brep(part, path):
    digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    artifact = SourceArtifact(role="brep", artifact_id=digest)
    return part.model_copy(update={"artifacts": [artifact]}), digest


def test_brep_is_loaded_only_when_its_digest_matches(tmp_path):
    from build123d import Box, Cylinder, export_brep

    part = synthetic_assembly().parts[1]
    right, wrong = tmp_path / "right.brep", tmp_path / "wrong.brep"
    export_brep(Box(40, 30, 20), right)
    export_brep(Box(40, 30, 20) - Cylinder(5, 20), wrong)  # Same bounds, different part.
    declared, digest = with_brep(part, right)
    source = load_brep(declared, right)
    assert source.brep_sha256 == digest
    assert tessellate(declared, source, Tolerance()).source_brep == digest
    assert tessellate(declared, PartShape(source.shape), Tolerance()).source_brep is None
    with pytest.raises(ValueError, match="does not match"):
        load_brep(declared, wrong)
    with pytest.raises(ValueError, match="no BREP artifact"):
        load_brep(part, right)
    # A digest set by hand must still be the one the part declares.
    with pytest.raises(ValueError, match="does not match"):
        tessellate(declared, PartShape(source.shape, None, "sha256:" + "0" * 64), Tolerance())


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
    files = {p.name for p in (tmp_path / "out").iterdir()}
    assert files == {"job.json", "assembly.glb", "report.json", "blender.log"}
    assert json.loads((tmp_path / "out" / "report.json").read_text("utf-8")) == report
    assert {s["verified"] for s in report["cad_sources"]} == {False}


def test_trimmed_curved_part_is_not_refused(blender, tmp_path):
    assembly, shapes = synthetic_assembly(), synthetic_shapes()
    shapes[assembly.parts[1].part_id, 1] = PartShape(scooped_ball())
    report = export_assembly(assembly, shapes, tmp_path / "out")
    assert report["findings"] == [] and report["status"] == "pass"


def test_report_names_the_verified_brep(blender, tmp_path):
    from build123d import export_brep

    assembly, shapes = synthetic_assembly(), synthetic_shapes()
    arm = assembly.parts[1]
    path = tmp_path / "arm.brep"
    export_brep(shapes[arm.part_id, 1].shape, path)
    declared, digest = with_brep(arm, path)
    parts = [assembly.parts[0], declared, assembly.parts[2]]
    shapes[arm.part_id, 1] = load_brep(declared, path)
    report = export_assembly(assembly.model_copy(update={"parts": parts}), shapes, tmp_path / "out")
    assert report["status"] == "pass"
    sources = {s["slug"]: (s["brep"], s["verified"]) for s in report["cad_sources"]}
    assert sources["arm"] == (digest, True) and sources["hub"] == (None, False)
    assert digest in (tmp_path / "out" / "job.json").read_text("utf-8")


@pytest.fixture(scope="module")
def cad_parts(tmp_path_factory):
    """The committed CAD fixtures, built by the CAD worker and read back from their BREP files."""
    folder = tmp_path_factory.mktemp("cad")
    results, shapes = {}, {}
    for name in ("rim", "loft"):
        result = run_recipe(CAD_FIXTURES / f"{name}.json", folder / name)
        brep = next(a for a in result.report.artifacts if a.role == "brep")
        shape = load_brep(result.part, result.output / brep.file)
        assert shape.brep_sha256 == brep.sha256
        results[name] = result
        shapes[result.part.part_id, result.part.revision] = shape

    def place(number, name, parent, translation, rotation):
        part = results[name].part
        return PartInstance(
            instance_id=UUID(int=number),
            slug=f"{name}-{number}",
            part_id=part.part_id,
            part_revision=part.revision,
            parent_id=UUID(int=parent) if parent else None,
            transform=Transform(translation_mm=translation, rotation_xyzw=rotation),
        )

    half = math.sqrt(0.5)
    assembly = Assembly(
        parts=[r.part for r in results.values()],
        instances=[
            place(1, "loft", None, (900, 0, 350), (0, 0, 0, 1)),
            place(2, "rim", 1, (400, 700, -30), (0, 0, 0, 1)),
            place(3, "rim", 1, (400, -700, -30), (0, 0, 1, 0)),  # Outboard faces -Y.
            place(4, "loft", 2, (0, 150, 260), (half, 0, 0, half)),
        ],
    )
    return assembly, shapes, results


def test_cad_worker_parts_tessellate_to_their_reported_volume(cad_parts):
    assembly, shapes, results = cad_parts
    # Nothing is mated here, so open sockets are the only expected remark.
    assert {f.rule for f in inspect_assembly(assembly)} == {"socket-open"}
    parts = {p.slug: p for p in build_job(assembly, shapes).parts}
    for result in results.values():
        part = parts[result.part.slug]
        assert volume(part) == pytest.approx(result.report.measured.volume_mm3, rel=0.01)


def test_cad_worker_parts_export_as_verified_sources(blender, cad_parts, tmp_path):
    assembly, shapes, results = cad_parts
    report = export_assembly(assembly, shapes, tmp_path / "out")
    assert report["findings"] == [] and report["status"] == "pass"
    assert report["instances"] == 4 and report["meshes"] == 2
    expected = {
        r.part.slug: next(a.sha256 for a in r.report.artifacts if a.role == "brep")
        for r in results.values()
    }
    assert {s["slug"]: s["brep"] for s in report["cad_sources"]} == expected
    assert all(s["verified"] is True for s in report["cad_sources"])


def failure(folder) -> dict:
    """A failed run must say so, and must not leave a file that looks finished."""
    assert not (folder / "assembly.glb").exists()
    report = json.loads((folder / "report.json").read_text("utf-8"))
    assert report["status"] == "fail" and report["job_sha256"]
    return report


def rewrite_output(monkeypatch, change):
    real = bridge.run_blender

    def run(*args, **kwargs):
        export = real(*args, **kwargs)
        export.glb.write_bytes(damaged(export.glb.read_bytes(), change))
        return export

    monkeypatch.setattr(bridge, "run_blender", run)


def test_rejected_files_keep_a_report_but_not_the_final_name(
    blender, source, tmp_path, monkeypatch
):
    assembly, _ = source
    changes = dict((c.__name__, c) for c, _ in DAMAGE)
    with monkeypatch.context() as patch:
        rewrite_output(patch, changes["_zero_normals"])
        patch.delenv("VES_GLTF_VALIDATOR_PATH", raising=False)
        report = export_assembly(assembly, synthetic_shapes(), tmp_path / "found")
    assert report == failure(tmp_path / "found")
    assert "normal-length" in {f["rule"] for f in report["findings"]}
    assert (tmp_path / "found" / "assembly.unverified.glb").is_file()
    with monkeypatch.context() as patch:
        rewrite_output(patch, UNREADABLE["all-normals-nan"])
        with pytest.raises(GlbError, match="finite"):
            export_assembly(assembly, synthetic_shapes(), tmp_path / "refused")
    assert "finite" in failure(tmp_path / "refused")["error"]


@pytest.mark.parametrize("change,rule", DAMAGE, ids=[d[0].__name__ for d in DAMAGE])
def test_damage_to_blender_output_is_found(export, source, change, rule):
    assembly, job = source
    data = damaged(export.glb.read_bytes(), change)
    report = check_glb(data, assembly, job, export.job_sha256)
    assert rule in {f["rule"] for f in report["findings"]}


@pytest.mark.parametrize("change", UNREADABLE.values(), ids=UNREADABLE.keys())
def test_blender_output_with_values_that_are_not_finite_is_refused(export, source, change):
    assembly, job = source
    with pytest.raises(GlbError, match="finite"):
        check_glb(damaged(export.glb.read_bytes(), change), assembly, job, export.job_sha256)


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
    _, job = source
    slow = tmp_path / "slow.py"
    slow.write_text("import time\nprint('STARTED', flush=True)\ntime.sleep(60)\n")
    with pytest.raises(BridgeError, match="exceeded"):
        run_blender(job, tmp_path / "slow", timeout=5, worker=slow)
    assert failure(tmp_path / "slow")["code"] == "timeout"
    assert "STARTED" in (tmp_path / "slow" / "blender.log").read_text("utf-8")

    log = tmp_path / "stopped" / "blender.log"
    with pytest.raises(BridgeError, match="cancelled"):
        run_blender(
            job,
            tmp_path / "stopped",
            worker=slow,
            cancelled=lambda: "STARTED" in log.read_text("utf-8"),
        )
    assert failure(tmp_path / "stopped")["code"] == "cancelled"

    monkeypatch.setenv("VES_API_TOKEN", "secret-for-test")
    broken = tmp_path / "broken.py"
    broken.write_text(
        "import os\nprint('TOKEN', os.environ.get('VES_API_TOKEN'))\nraise ValueError('stop')\n"
    )
    with pytest.raises(BridgeError, match="exit code 3"):
        run_blender(job, tmp_path / "broken", worker=broken)
    assert failure(tmp_path / "broken")["code"] == "blender_failed"
    assert "TOKEN None" in (tmp_path / "broken" / "blender.log").read_text("utf-8")


@pytest.mark.skipif(not MEMORY_LIMITED, reason="No memory limit on this system")
def test_blender_memory_is_limited(blender, source, tmp_path):
    greedy = tmp_path / "greedy.py"
    greedy.write_text("block = bytearray(5 * 1024**3)\nprint('ALLOCATED', flush=True)\n")
    with pytest.raises(BridgeError, match="exit code"):
        run_blender(source[1], tmp_path / "greedy", worker=greedy, memory_mb=4096)
    failure(tmp_path / "greedy")
    log = (tmp_path / "greedy" / "blender.log").read_text("utf-8")
    assert "MemoryError" in log and "ALLOCATED" not in log


@pytest.mark.parametrize("ending", ["import time; time.sleep(60)", "raise ValueError('stop')"])
def test_programs_started_by_blender_are_stopped(blender, source, tmp_path, ending):
    beat = tmp_path / "beat.txt"
    child = (
        "import time\nfor _ in range(600):\n"
        f"    open({str(beat)!r}, 'a').write('x')\n    time.sleep(0.05)"
    )
    script = tmp_path / "parent.py"
    script.write_text(
        "import os, subprocess, time\n"
        f"subprocess.Popen([{sys.executable!r}, '-c', {child!r}])\n"
        f"while not os.path.exists({str(beat)!r}):\n    time.sleep(0.05)\n"
        f"{ending}\n"
    )
    with pytest.raises(BridgeError):
        run_blender(source[1], tmp_path / "out", worker=script, timeout=60, cancelled=beat.is_file)
    size = beat.stat().st_size
    time.sleep(0.5)
    assert beat.stat().st_size == size


def test_native_crash_report_is_kept(blender, source, tmp_path):
    crash = tmp_path / "crash.py"
    crash.write_text("import ctypes\nctypes.string_at(0)\n")
    with pytest.raises(BridgeError, match="exit code"):
        run_blender(source[1], tmp_path / "crash", worker=crash)
    assert failure(tmp_path / "crash")["code"] == "blender_failed"
    if sys.platform == "linux":
        assert (tmp_path / "crash" / "blender.crash.txt").is_file()


def test_other_bridge_errors_have_codes(blender, source, tmp_path, monkeypatch):
    with pytest.raises(BridgeError) as missing:
        run_blender(source[1], tmp_path / "missing", worker=tmp_path / "absent.py")
    assert missing.value.code == "worker_missing" and not (tmp_path / "missing").exists()
    silent = tmp_path / "silent.py"
    silent.write_text("import sys\nopen(sys.argv[sys.argv.index('--output') + 1], 'w').close()\n")
    with pytest.raises(BridgeError):
        run_blender(source[1], tmp_path / "silent", worker=silent)
    assert failure(tmp_path / "silent")["code"] == "version_unconfirmed"
    # Python is a program that prints no validator report.
    monkeypatch.setattr(bridge, "find_validator", lambda: sys.executable)
    with pytest.raises(BridgeError) as validator:
        run_validator(tmp_path / "absent.glb")
    assert validator.value.code == "validator_failed"
