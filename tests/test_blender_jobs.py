"""The Blender export job, first its rules and then real exports through the job runner."""

import ast
import json
import os
import threading
import time
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ves.assembly import Assembly, Bounds, Finding, MaterialSlot
from ves.cad.fixtures import fixture_text
from ves.contracts import Command, CreateProject, JobRequest
from ves.jobs import JobFailure, JobRunner, JobService
from ves.mesh import job_type
from ves.mesh.check import GlbError
from ves.mesh.toolchain import ToolchainError
from ves.service import DomainError, ProjectService

REPO = Path(__file__).resolve().parents[1]
needs_cad = pytest.mark.skipif(find_spec("build123d") is None, reason="Optional CAD extra absent")


def part(digests=("a",), **changes) -> dict:
    return {
        "part_id": str(uuid4()),
        "revision": 1,
        "slug": "block",
        "family": "test-block",
        "generator": "test",
        "generator_version": "1",
        "geometry_kind": "cad",
        "artifacts": [{"role": "brep", "artifact_id": "sha256:" + d * 64} for d in digests],
        "unknown_reasons": {"bounds": "Not needed", "mass_kg": "Not needed"},
        "provenance": "Synthetic test part",
        **changes,
    }


def placed(source: dict, slug="placed", **changes) -> dict:
    return {
        "instance_id": str(uuid4()),
        "slug": slug,
        "part_id": source["part_id"],
        "part_revision": source["revision"],
        "transform": {"translation_mm": [100, 20, 3], "rotation_xyzw": [0, 0, 0, 1]},
        **changes,
    }


def assembly(*parts) -> Assembly:
    instances = [placed(p, f"placed-{n}") for n, p in enumerate(parts)]
    return Assembly.model_validate({"parts": parts, "instances": instances})


def refusal(value) -> str:
    with pytest.raises(DomainError) as caught:
        job_type.check_assembly(value)
    assert caught.value.code == "not_exportable"
    return caught.value.message


def test_only_an_unambiguous_assembly_is_exportable():
    good = part()
    job_type.check_assembly(assembly(good))
    slots = [MaterialSlot(name=name).model_dump(mode="json") for name in ("one", "two")]
    job_type.check_assembly(assembly(part(material_slots=slots[:1])))
    assert "no placed parts" in refusal(None)
    assert "no placed parts" in refusal(Assembly.model_validate({"parts": [good]}))
    assert "block revision 1 needs exactly one BREP" in refusal(assembly(part(())))
    assert "exactly one BREP" in refusal(assembly(part("ab")))
    message = refusal(assembly(part(material_slots=slots)))
    assert "block revision 1 has 2 material slots" in message
    assert "Split it into one part per material" in message
    # A part that is defined but not placed is not exported, so it cannot stand in the way.
    value = assembly(good).model_dump(mode="json")
    job_type.check_assembly(Assembly.model_validate({**value, "parts": [good, part(())]}))


def test_missing_tools_are_named(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # The relative path exists here, but not where workers start.
    tool = tmp_path / "tool"
    tool.touch()
    for name in job_type.TOOLS:
        monkeypatch.setenv(name, str(tool))
    assert job_type.check_ready() is None
    for name in job_type.TOOLS:
        for value in ("", " ", str(tmp_path / "absent"), str(tmp_path), "tool"):
            monkeypatch.setenv(name, value)
            assert job_type.check_ready().startswith(name)
        monkeypatch.setenv(name, str(tool))


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", None)  # Restored after the test. build sets it.
    return SimpleNamespace(
        params=job_type.BlenderExportParams(),
        output=tmp_path / "output",
        assembly=assembly(part()),
        artifact_root=tmp_path,
    )


def failure(context) -> JobFailure:
    with pytest.raises(JobFailure) as caught:
        job_type.build(context)
    return caught.value


def bridge_codes() -> set[str]:
    source = ast.parse((REPO / "src" / "ves" / "mesh" / "bridge.py").read_text("utf-8"))
    calls = [n for n in ast.walk(source) if isinstance(n, ast.Call)]
    return {c.args[0].value for c in calls if getattr(c.func, "id", "") == "BridgeError"}


def test_every_bridge_code_has_a_retry_rule():
    assert set(job_type.RETRYABLE) == bridge_codes()


def bridge_error(code):
    from ves.mesh.bridge import BridgeError

    return BridgeError(code, "What happened")


@pytest.mark.parametrize(
    "error, code, retryable",
    [
        *((bridge_error(code), code, again) for code, again in job_type.RETRYABLE.items()),
        (ToolchainError("What happened"), "toolchain_error", False),
        (GlbError("What happened"), "export_check_failed", False),
        (ValueError("What happened"), "invalid_geometry", False),
        (OSError("What happened"), "file_error", True),
    ],
)
def test_each_export_error_becomes_a_job_error(context, monkeypatch, error, code, retryable):
    def fail(*_args, **_options):
        raise error

    monkeypatch.setattr(job_type, "load_shapes", lambda *_args: {})
    monkeypatch.setattr("ves.mesh.bridge.export_assembly", fail)
    found = failure(context)
    assert (found.code, found.message, found.retryable) == (code, "What happened", retryable)


def finding(number) -> dict:
    found = Finding(
        rule="position", severity="error", subject_ids=[], message=f"Part {number} moved"
    )
    return found.model_dump(mode="json")


@pytest.mark.parametrize(
    "report, code, message",
    [
        ({"status": "fail", "findings": [finding(1)]}, None, "position: Part 1 moved"),
        ({"status": "fail", "findings": [finding(n) for n in range(9)]}, None, "and 4 more"),
        ({"status": "fail", "findings": []}, None, "glTF Validator reported errors"),
        ({"status": "pass", "gltf_validator": "not_run"}, "toolchain_error", "did not run"),
    ],
)
def test_an_unproven_export_is_a_failed_job(context, monkeypatch, report, code, message):
    monkeypatch.setattr(job_type, "load_shapes", lambda *_args: {})
    monkeypatch.setattr("ves.mesh.bridge.export_assembly", lambda *_args, **_options: report)
    found = failure(context)
    assert found.code == (code or "export_check_failed")
    assert message in found.message and not found.retryable


def test_the_report_names_the_revision_and_every_provenance():
    notes = ("PRELIMINARY TEST. From a drawing", "Synthetic. Not a PRELIMINARY TEST. part")
    value = assembly(*(part(slug=f"p{n}", provenance=note) for n, note in enumerate(notes)))
    sources = [{"part_id": str(p.part_id), "revision": 1} for p in value.parts]
    report = job_type.add_origin({"status": "pass", "cad_sources": sources}, value, 7)
    assert (report["base_revision"], report["preliminary_parts"]) == (7, 1)
    assert [source["provenance"] for source in report["cad_sources"]] == list(notes)


@needs_cad
def test_a_missing_or_damaged_brep_file_is_named(context):
    found = failure(context)
    assert found.code == "artifact_missing" and "block revision 1" in found.message
    (context.artifact_root / ("a" * 64)).write_bytes(b"damaged")
    found = failure(context)
    assert found.code == "artifact_corrupt" and "block revision 1" in found.message
    assert not context.output.exists()


@needs_cad
def test_a_kernel_error_is_final(context, monkeypatch):
    from OCP.Standard import Standard_NumericError

    def fail(*_args, **_options):
        raise error

    monkeypatch.setattr(job_type, "load_shapes", fail)
    error = Standard_NumericError("What happened")
    found = failure(context)
    assert (found.code, found.retryable) == ("invalid_geometry", False)
    assert "Standard_NumericError" in found.message and "What happened" in found.message
    error = KeyError("a mistake in VES")  # Never blamed on the geometry.
    with pytest.raises(KeyError):
        job_type.build(context)


# --- Real exports --------------------------------------------------------------------------------


class Bench:
    def __init__(self, root):
        self.service = ProjectService(root)
        self.jobs = JobService(self.service)
        self.runner = JobRunner(self.service, poll_s=0.02, backoff_s=0.01)
        request = CreateProject(name="Blender jobs", creation_key="c")
        self.id = self.service.create_project(request).project_id

    @property
    def head(self):
        return self.service.get_project(self.id)

    def edit(self, operation, args):
        command = {
            "schema_version": "1.2",
            "project_id": self.id,
            "base_revision": self.head.revision,
            "idempotency_key": str(uuid4()),
            "operation": operation,
            "args": args,
        }
        return self.service.submit(Command.model_validate(command))

    def submit(self, job="blender-export", params=None, **options):
        request = {
            "project_id": self.id,
            "base_revision": self.head.revision,
            "idempotency_key": str(uuid4()),
            "job_type": job,
            "params": params or {},
            "timeout_s": 600,
            **options,
        }
        return self.jobs.submit(JobRequest(**request))

    def run(self, *args, **options):
        job = self.submit(*args, **options)
        self.runner.run_until_idle()
        return self.jobs.get(job.job_id)

    def refused(self, **options) -> DomainError:
        with pytest.raises(DomainError) as caught:
            self.submit(**options)
        return caught.value


@pytest.fixture
def empty(tmp_path, monkeypatch):
    for name in job_type.TOOLS:
        monkeypatch.setenv(name, __file__)
    return Bench(tmp_path / "projects")


def test_what_cannot_be_exported_is_refused_at_submission(empty, monkeypatch):
    assert empty.refused().code == "not_exportable"
    stored = empty.service.artifacts.put(b"not read before the job runs").artifact_id
    source = part(artifacts=[{"role": "brep", "artifact_id": stored}])
    empty.edit("define_part", source)
    assert empty.refused().code == "not_exportable"
    empty.edit("attach_component", placed(source))
    for bad in ({"chordal_mm": 0}, {"chordal_mm": 1e-9}, {"angular_rad": 1e-9}):
        assert empty.refused(params={"tolerance": bad}).code == "invalid_params"
    monkeypatch.delenv("VES_BLENDER_PATH")
    error = empty.refused()
    assert (error.code, error.status) == ("adapter_unavailable", 503)
    if find_spec("build123d"):
        assert error.message.startswith("VES_BLENDER_PATH")


@pytest.fixture
def bench(tmp_path):
    if find_spec("build123d") is None:
        pytest.skip("Optional CAD extra absent")
    if not os.environ.get("VES_BLENDER_PATH"):
        if os.environ.get("VES_REQUIRE_BLENDER"):
            pytest.fail("VES_REQUIRE_BLENDER is set but VES_BLENDER_PATH is not")
        pytest.skip("VES_BLENDER_PATH is not set; see docs/runbooks/blender.md")
    bench = Bench(tmp_path / "projects")
    recipe = json.loads(fixture_text("rim"))
    done = bench.run("cad-recipe", {"recipe": recipe})
    assert done.status == "succeeded", done.error
    bench.edit("attach_component", placed(recipe, "first"))
    return bench


def test_a_placed_cad_part_becomes_a_checked_glb(bench):
    revision = bench.head.revision
    queued = bench.submit()
    # A later edit does not change what was queued.
    bench.edit("attach_component", placed(bench.head.assembly.parts[0].model_dump(), "second"))
    bench.runner.run_until_idle()
    done = bench.jobs.get(queued.job_id)
    assert (done.status, done.attempts, done.new_revision) == ("succeeded", 1, None), done.error
    assert done.base_revision == revision and done.report["instances"] == 1
    assert done.report["status"] == "pass" and done.report["gltf_validator"]["errors"] == 0
    files = {a.name: a.artifact_id for a in done.artifacts}
    assert set(files) == {"assembly.glb", "report.json"}
    assert bench.service.artifacts.get(files["assembly.glb"])[:4] == b"glTF"
    assert files["assembly.glb"] == "sha256:" + done.report["glb_sha256"]
    full = json.loads(bench.service.artifacts.get(files["report.json"]))
    (source,) = full["cad_sources"]
    assert source["verified"] and source["provenance"] == bench.head.assembly.parts[0].provenance
    assert full["base_revision"] == done.report["base_revision"] == revision
    assert done.report["preliminary_parts"] == 0
    assert not any(path.is_file() for path in bench.runner.work.rglob("*"))
    assert bench.run().report["instances"] == 2

    fine = bench.run(params={"tolerance": {"chordal_mm": 0.05, "angular_rad": 0.05}})
    assert fine.report["triangles"] > done.report["triangles"]


def test_a_real_export_that_fails_its_check(bench, context, monkeypatch):
    def wrong(_shape):
        return Bounds(minimum_mm=(0, 0, 0), maximum_mm=(1, 1, 1))

    monkeypatch.setattr("ves.mesh.tessellate.exact_bounds", wrong)
    context.assembly = bench.head.assembly
    context.artifact_root = bench.service.artifacts.root
    found = failure(context)
    assert (found.code, found.retryable) == ("export_check_failed", False)
    assert found.message.startswith("cad-bounds: ")
    assert not (context.output / "assembly.glb").exists()
    assert json.loads((context.output / "report.json").read_text("utf-8"))["status"] == "fail"


def test_a_preliminary_part_is_named_in_the_report(bench):
    recipe = json.loads(fixture_text("box"))
    bench.run("cad-recipe", {"recipe": {**recipe, "purpose": "preliminary_test"}})
    bench.edit("attach_component", placed(recipe, "second"))
    done = bench.run()
    assert (done.status, done.report["preliminary_parts"]) == ("succeeded", 1), done.error
    files = {a.name: a.artifact_id for a in done.artifacts}
    sources = json.loads(bench.service.artifacts.get(files["report.json"]))["cad_sources"]
    (marked,) = [s for s in sources if s["provenance"].startswith("PRELIMINARY TEST. ")]
    assert marked["part_id"] == recipe["part_id"]


def test_an_export_cancelled_inside_blender_leaves_nothing(bench, tmp_path, monkeypatch):
    temporary = tmp_path / "temp"
    temporary.mkdir()
    for name in ("TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(name, str(temporary))
    job_id = bench.submit().job_id
    thread = threading.Thread(target=bench.runner.run_until_idle)
    thread.start()
    try:
        deadline = time.monotonic() + 60
        # The log appears just before Blender starts, and its profile folder before that.
        while not list(bench.runner.work.rglob("blender.log")):
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.01)
    finally:
        bench.jobs.cancel(job_id)
        thread.join(60)
    assert bench.jobs.get(job_id).status == "cancelled"
    assert list(temporary.iterdir()) == []
    assert not any(path.is_file() for path in bench.runner.work.rglob("*"))
