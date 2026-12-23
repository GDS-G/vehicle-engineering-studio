"""The GLB check must accept a correct file and find each kind of damage. Needs no Blender."""

import hashlib
import io

import pytest
from mesh_support import DAMAGE, UNREADABLE, damaged, simple_job, write_reference
from pydantic import ValidationError

from ves.assembly import Bounds
from ves.mesh import toolchain
from ves.mesh.check import GlbError, check_glb
from ves.mesh.fixture import synthetic_assembly
from ves.mesh.job import MeshJob, write_job

DIGEST = "a" * 64


@pytest.fixture(scope="module")
def reference():
    assembly = synthetic_assembly()
    job = simple_job(assembly)
    return assembly, job, write_reference(job, DIGEST)


def test_reference_file_passes(reference):
    assembly, job, data = reference
    report = check_glb(data, assembly, job, DIGEST)
    assert report["findings"] == []
    assert report["status"] == "pass" and report["instances"] == 4 and report["meshes"] == 3


@pytest.mark.parametrize("change,rule", DAMAGE, ids=[d[0].__name__ for d in DAMAGE])
def test_damage_is_found(reference, change, rule):
    assembly, job, data = reference
    report = check_glb(damaged(data, change), assembly, job, DIGEST)
    assert report["status"] == "fail"
    assert rule in {f["rule"] for f in report["findings"]}


@pytest.mark.parametrize("change", UNREADABLE.values(), ids=UNREADABLE.keys())
def test_values_that_are_not_finite_are_refused(reference, change):
    assembly, job, data = reference
    with pytest.raises(GlbError, match="finite"):
        check_glb(damaged(data, change), assembly, job, DIGEST)


def test_number_too_large_for_json_is_refused(reference):
    assembly, job, data = reference
    data = data.replace(b'"roughnessFactor": 0.05', b'"roughnessFactor":1e999')
    with pytest.raises(GlbError, match="finite"):
        check_glb(data, assembly, job, DIGEST)


@pytest.mark.parametrize("declared", [False, True], ids=["cad-bounds", "declared-bounds"])
def test_mesh_outside_the_cad_bounds_is_found(reference, declared):
    """Allowed: chordal tolerance 0.5 mm plus 0.01 mm. One face is moved by 0.4 and by 0.6 mm."""
    assembly, job, data = reference
    for shift, expected in ((0.4, set()), (0.6, {"cad-bounds"})):
        exact = job.parts[1].bounds
        x, y, z = exact.maximum_mm
        moved = Bounds(minimum_mm=exact.minimum_mm, maximum_mm=(x, y + shift, z))
        if declared:
            part = assembly.parts[1].model_copy(update={"bounds": moved})
            parts = [assembly.parts[0], part, assembly.parts[2]]
            source, mesh_job = assembly.model_copy(update={"parts": parts}), job
        else:
            part = job.parts[1].model_copy(update={"bounds": moved})
            parts = [job.parts[0], part, job.parts[2]]
            source, mesh_job = assembly, job.model_copy(update={"parts": parts})
        report = check_glb(data, source, mesh_job, DIGEST)
        assert {f["rule"] for f in report["findings"]} == expected


def test_unreadable_files_are_rejected(reference):
    assembly, job, data = reference
    for bad in (b"", b"nope" + data[4:], data[:-4], damaged(data, lambda d, b: b.clear())):
        with pytest.raises(GlbError):
            check_glb(bad, assembly, job, DIGEST)


def test_job_rejects_broken_references_and_is_written_once(reference, tmp_path):
    _, job, _ = reference
    content = job.model_dump(mode="json")
    content["parts"][0]["triangles"][0] = 99
    with pytest.raises(ValidationError, match="out of range"):
        MeshJob.model_validate(content)
    content = job.model_dump(mode="json")
    content["parts"].pop()
    with pytest.raises(ValidationError, match="has no mesh"):
        MeshJob.model_validate(content)
    content = job.model_dump(mode="json")
    content["parts"][0]["normals"][2] = 0.0
    with pytest.raises(ValidationError, match="unit"):
        MeshJob.model_validate(content)
    path = tmp_path / "job.json"
    assert write_job(job, path) == hashlib.sha256(path.read_bytes()).hexdigest()
    assert MeshJob.model_validate_json(path.read_bytes()) == job
    with pytest.raises(FileExistsError):
        write_job(job, path)


def test_download_with_wrong_checksum_is_not_unpacked(monkeypatch, tmp_path):
    pin = toolchain.Pin("https://example.invalid/tool.zip", "0" * 64, "tool")
    monkeypatch.setitem(toolchain.PINS, ("blender", toolchain.host_platform()), pin)
    monkeypatch.setattr(toolchain.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"other"))
    with pytest.raises(toolchain.ToolchainError, match="Checksum mismatch"):
        toolchain.install("blender", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_blender_path_unset_is_absent_but_wrong_is_an_error(monkeypatch, tmp_path):
    monkeypatch.delenv("VES_BLENDER_PATH", raising=False)
    assert toolchain.find_blender() is None
    monkeypatch.setenv("VES_BLENDER_PATH", str(tmp_path / "missing"))
    with pytest.raises(toolchain.ToolchainError, match="does not point to a file"):
        toolchain.find_blender()
