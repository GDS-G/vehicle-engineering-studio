"""The vehicle-build job against a stand-in for the generator of VES-0026.

The stand-in has the agreed functions and writes small text files. It proves how the job, its check
and its files behave, and nothing about real geometry.
"""

import json
import subprocess
import sys
import time
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import ves.generators
from ves import jobs as module
from ves import rule_store
from ves.api import create_app
from ves.backup import create_backup, restore_backup
from ves.buildrules.rules import Rule
from ves.capabilities import capabilities
from ves.contracts import Command, CreateProject, JobRequest, ProposeRule, VehicleConcern
from ves.jobs import JobRunner, JobService
from ves.service import DomainError, ProjectService
from ves.vehicle_job import concerns, slug, told, vehicle_check

# The name of the vehicle chooses how the stand-in behaves.
STAND_IN = """
import json, time
from types import SimpleNamespace as Record
from pydantic import BaseModel
from ves.generators.build import GeneratorError

class Item(BaseModel):
    code: str
    field: str | None = None
    part: str | None = None
    sentence: str

def project_blueprint(spec, outlines, slug):
    return Record(purpose="preliminary_test", spec=spec, outlines=outlines, slug=slug)

def quick_check(blueprint, plan=True):
    if blueprint.slug == "unclear":
        raise GeneratorError("views_disagree", "The views do not fit together")
    missing = []
    if blueprint.spec.wheelbase_mm is None:
        missing = [Item(code="missing", field="wheelbase_mm", sentence="The wheelbase is missing")]
    assumed = [Item(code="assumed", part="body", sentence="The glass angle is assumed")]
    return Record(buildable=not missing, missing=missing, assumptions=assumed if plan else [],
                  assumptions_complete=plan and not missing, conflicts=[], left_out=[])

def unsuitable_folder(purpose, folder):
    if any((f / "git-stand-in").exists() for f in (folder, *folder.parents)):
        return "Keep real vehicles outside any Git checkout"

def build_vehicle(blueprint, output, timeout_s, progress):
    output.mkdir()
    name = blueprint.slug
    progress("Building the frame", 0, 2)
    if name == "refused":
        raise GeneratorError("purpose_refused", "Not this one")
    if name == "slow":
        time.sleep(60)
    parts = ["frame"] if name == "fail" else ["frame", "body"]
    for part in parts:
        (output / f"{part}.step").write_text(part)
    for file in ("assembly.step", "vehicle.glb"):
        (output / file).write_text(" ".join(parts))
    spec = blueprint.spec
    report = {"result": name if name in ("fail", "incomplete", "odd") else "pass", "parts": parts,
              "tracks": [spec.front_track_mm, spec.rear_track_mm], "timeout_s": timeout_s,
              "outlines": len(blueprint.outlines), "lost": name == "lost"}
    if name == "doubtful":
        entry = {"kind": "unclear", "code": "c", "title": "t"}
        high = {"id": "c", "severity": "high", "conflict": "length"}
        report["concerns"] = ["damaged", *(entry | more for more in (
            {"id": "a", "severity": "low"}, {"id": "b"}, high,
            {"id": "d", "severity": "urgent"}, {"id": "e"}))]
        report["shortened"] = {"concerns": 3}
    (output / "report.json").write_text(json.dumps(report))
    return report

def summary(report):
    files = {"assembly": "assembly.step", "glb": "vehicle.glb", "report": "report.json"}
    if report["lost"]:
        files["blueprint"] = "blueprint.json"
    parts = [{"name": p, "files": {"step": f"{p}.step" if p in report["parts"] else None}}
             for p in ("frame", "body")]
    return {**report, "parts": parts, "files": files}
"""
SIZES = (
    "length_mm", "width_mm", "height_mm", "wheelbase_mm", "front_overhang_mm", "rear_overhang_mm",
    "track_mm", "rim_diameter_in",
)  # fmt: skip
TOKEN = "t" * 32


class Vehicle:
    def __init__(self, root):
        self.service = ProjectService(root)
        self.jobs = JobService(self.service)
        self.id = self.service.create_project(CreateProject(name="V", creation_key="v")).project_id
        self.revision, self.vehicle_id = 0, str(uuid4())

    def save(self, name="Invented", **values):
        values = {"wheelbase_mm": 2700, "front_track_mm": 1500, "rear_track_mm": 1520, **values}
        spec = {
            "vehicle_id": self.vehicle_id,
            "name": name,
            "unknown_reasons": dict.fromkeys(SIZES, "Not supplied"),
            "provenance": "Invented for a test",
            **values,
        }
        command = {
            "schema_version": "1.4",
            "project_id": self.id,
            "base_revision": self.revision,
            "idempotency_key": str(uuid4()),
            "operation": "set_vehicle_spec",
            "args": spec,
        }
        self.revision = self.service.submit(Command.model_validate(command)).new_revision

    def submit(self, key="build", **changes):
        request = {
            "project_id": self.id,
            "base_revision": self.revision,
            "idempotency_key": key,
            "job_type": "vehicle-build",
            **changes,
        }
        return self.jobs.submit(JobRequest.model_validate(request))

    def build(self, **changes):
        job = self.submit(**changes)
        JobRunner(self.service, poll_s=0.02).run_until_idle()
        return self.jobs.get(job.job_id)


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    """Puts the stand-in where the generator will be, here and in the worker process."""
    folder = tmp_path / "stand-in"
    folder.mkdir()
    (folder / "vehicle.py").write_text(STAND_IN, encoding="utf-8")
    line = f"import ves.generators\nves.generators.__path__.insert(0, {str(folder)!r})\n"
    (folder / "sitecustomize.py").write_text(line, encoding="utf-8")
    monkeypatch.setattr(ves.generators, "__path__", [str(folder), *ves.generators.__path__])
    monkeypatch.delitem(sys.modules, "ves.generators.vehicle", raising=False)
    environment = module.worker_environment
    monkeypatch.setattr(
        module, "worker_environment", lambda: {**environment(), "PYTHONPATH": str(folder)}
    )
    yield
    sys.modules.pop("ves.generators.vehicle", None)
    if hasattr(ves.generators, "vehicle"):
        del ves.generators.vehicle


@pytest.fixture
def vehicle(tmp_path, stand_in):
    return Vehicle(tmp_path / "projects")


def refused(code, call, *args, **changes):
    with pytest.raises(DomainError) as error:
        call(*args, **changes)
    assert error.value.code == code, error.value.message
    return error.value.message


def listed():
    return next(k for k in capabilities()["job_types"] if k["name"] == "vehicle-build")


def test_the_job_has_its_own_limits(stand_in):
    kind = listed()
    assert (kind["timeout_s"], kind["file_limit_bytes"]) == (3600, 64 * 1024**2)


def test_a_missing_generator_makes_the_job_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr("ves.vehicle_job.GENERATOR", "ves.generators.not_there")
    vehicle = Vehicle(tmp_path / "projects")
    vehicle.save()
    assert listed()["available"] is False and "generator" in listed()["missing"]
    refused("adapter_unavailable", vehicle.submit)
    refused("adapter_unavailable", vehicle_check, vehicle.service, vehicle.id)


@pytest.mark.parametrize("name", ["pass", "incomplete", "fail"])
def test_every_finished_build_delivers_its_files(vehicle, name):
    vehicle.save(name)
    job = vehicle.build()
    assert (job.status, job.checks, job.error) == ("succeeded", name, None)
    files = {"assembly.step", "vehicle.glb", "report.json", "frame.step", "body.step"}
    assert {a.name for a in job.artifacts} == (files - {"body.step"} if name == "fail" else files)
    assert job.new_revision is None
    assert vehicle.service.get_project(vehicle.id).revision == vehicle.revision


def test_the_worker_gets_the_saved_revision_and_not_a_later_one(vehicle):
    vehicle.save()
    job = vehicle.submit()
    vehicle.save(front_track_mm=1600)
    JobRunner(vehicle.service, poll_s=0.02).run_until_idle()
    report = vehicle.jobs.get(job.job_id).report
    assert (report["tracks"], report["timeout_s"]) == ([1500, 1520], 3600)


@pytest.mark.parametrize(
    ("name", "code"),
    [("refused", "purpose_refused"), ("odd", "invalid_report"), ("lost", "invalid_output")],
)
def test_a_broken_build_fails_without_files(vehicle, name, code):
    vehicle.save(name)
    job = vehicle.build()
    assert (job.status, job.error.code, job.artifacts) == ("failed", code, [])
    assert job.checks is None and "checks" not in job.model_dump()


def test_a_slow_build_can_be_stopped(vehicle):
    vehicle.save("slow")
    assert vehicle.build(key="limit", timeout_s=3).error.code == "timeout"
    runner = JobRunner(vehicle.service, poll_s=0.02)
    job = vehicle.submit("cancel")
    runner.start()
    try:
        deadline = time.monotonic() + 20
        while vehicle.jobs.get(job.job_id).status == "queued" and time.monotonic() < deadline:
            time.sleep(0.02)
        while not vehicle.jobs.get(job.job_id).progress and time.monotonic() < deadline:
            time.sleep(0.02)
        shown = vehicle.jobs.get(job.job_id).progress
        assert shown and (shown.step, shown.done, shown.total) == ("Building the frame", 0, 2)
        assert vehicle.jobs.list(vehicle.id)[0].progress == shown
        vehicle.jobs.cancel(job.job_id)
        while vehicle.jobs.get(job.job_id).status == "running" and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        runner.stop()
    ended = vehicle.jobs.get(job.job_id)
    assert ended.status == "cancelled" and "progress" not in ended.model_dump()


def test_a_job_that_can_only_fail_is_refused_at_once(vehicle, tmp_path):
    assert "no vehicle specification" in refused("nothing_to_build", vehicle.submit)
    vehicle.save(wheelbase_mm=None)
    assert "wheelbase" in refused("nothing_to_build", vehicle.submit)
    vehicle.save()
    job = vehicle.submit()
    (tmp_path / "git-stand-in").mkdir()
    assert "Git" in refused("unsuitable_folder", vehicle.submit, "other")
    assert vehicle.submit().job_id == job.job_id  # A retry still finds its job.
    with pytest.raises(ValidationError):
        vehicle.submit("params", params=None)
    (tmp_path / "git-stand-in").rmdir()
    refused("invalid_params", vehicle.submit, "params", params={"colour": "red"})


def test_a_refusal_of_the_generator_reaches_the_person(vehicle, tmp_path):
    vehicle.save("unclear")
    with TestClient(create_app(tmp_path / "projects", TOKEN, run_jobs=False)) as client:
        client.headers["Authorization"] = f"Bearer {TOKEN}"
        answer = client.get(f"/v1/projects/{vehicle.id}/vehicle-check")
        assert (answer.status_code, answer.json()["error"]["code"]) == (422, "views_disagree")
    assert "do not fit" in refused("views_disagree", vehicle.submit)


def test_others_can_save_during_the_check(vehicle, monkeypatch):
    """A save during the check is not blocked, and the job is then refused as stale."""
    vehicle.save()
    checked = []

    def slow(project, _folder):
        checked.append(project.revision)
        vehicle.save(front_track_mm=1600)

    kind = module.JOB_TYPES["vehicle-build"]
    monkeypatch.setitem(module.JOB_TYPES, "vehicle-build", replace(kind, check_project=slow))
    refused("stale_revision", vehicle.submit)
    assert (checked, vehicle.revision, vehicle.jobs.list(vehicle.id)) == ([1], 2, [])


@pytest.mark.parametrize("bad", [("", 0, 1), ("x", 0, 0), ("x", -1, 2), ("x", 0.5, 2), ("x", 3, 2)])
def test_bad_progress_is_ignored(tmp_path, bad):
    context = module.JobContext(params=None, output=tmp_path / "output", attempt=1)
    context.progress("Good", 1, 2)
    context.progress(*bad)
    assert json.loads((tmp_path / module.PROGRESS).read_text())["step"] == "Good"


def test_a_graph_node_cannot_build_a_vehicle(vehicle):
    vehicle.save()
    node = {"node_id": "all", "kind": "cad", "generator": "vehicle-build", "generator_version": "1"}
    command = {
        "schema_version": "1.2",
        "project_id": vehicle.id,
        "base_revision": vehicle.revision,
        "idempotency_key": "node",
        "operation": "define_node",
        "args": node,
    }
    vehicle.service.submit(Command.model_validate(command))
    vehicle.revision += 1
    refused("unsupported_job", vehicle.submit, job_type=None, node_id="all")


def test_the_check_answers_over_every_route(vehicle, tmp_path):
    vehicle.save(wheelbase_mm=None)
    vehicle.save()
    url = f"/v1/projects/{vehicle.id}/vehicle-check"
    with TestClient(create_app(tmp_path / "projects", TOKEN, run_jobs=False)) as client:
        assert client.get(url).status_code == 403
        client.headers["Authorization"] = f"Bearer {TOKEN}"
        quick = client.get(url).json()
        assert (quick["revision"], quick["buildable"], quick["complete"]) == (2, True, False)
        assert quick["assumptions"] == [] and quick["unsuitable_folder"] is None
        planned = client.get(url, params={"plan": True}).json()
        assert planned["complete"] and planned["assumptions"][0]["part"] == "body"
        old = client.get(url, params={"revision": 1}).json()
        assert not old["buildable"] and old["missing"][0]["field"] == "wheelbase_mm"
        old = client.get(url, params={"revision": 1, "plan": True}).json()
        assert not old["buildable"] and not old["complete"]
        assert client.get(url, params={"revision": 9}).status_code == 404
    assert vehicle.jobs.list(vehicle.id) == []


def test_an_unsuitable_folder_is_named_by_the_check(vehicle, tmp_path):
    vehicle.save()
    (tmp_path / "git-stand-in").mkdir()
    found = vehicle_check(vehicle.service, vehicle.id)
    assert found.buildable and "Git" in found.unsuitable_folder


def test_an_empty_project_needs_a_specification(vehicle):
    found = vehicle_check(vehicle.service, vehicle.id)
    assert (found.buildable, found.missing[0].code) == (False, "no_specification")
    assert not found.complete  # Nothing could be planned yet.


def test_the_command_line_check(tmp_path):
    vehicle = Vehicle(tmp_path / "projects")
    command = [sys.executable, "-m", "ves.cli", "--data-dir", str(tmp_path / "projects")]
    done = subprocess.run(
        [*command, "vehicle-check", str(vehicle.id)], capture_output=True, text=True, check=True
    )
    assert json.loads(done.stdout)["missing"][0]["code"] == "no_specification"


def test_a_finished_build_survives_a_backup(vehicle, tmp_path):
    vehicle.save("incomplete")
    job = vehicle.build()
    create_backup(vehicle.service.root, tmp_path / "saved.zip")
    restore_backup(tmp_path / "saved.zip", tmp_path / "restored")
    assert JobService(ProjectService(tmp_path / "restored")).get(job.job_id) == job


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Kombi 200 L", "kombi-200-l"), ("Ärger", "rger"), ("車", "vehicle"), ("a" * 200, "a" * 80)],
)
def test_any_name_gives_a_slug(name, expected):
    assert slug(name) == expected


CONCERN = {
    "id": "body-lower-edge",
    "kind": "unclear",
    "code": "assumed_edge",
    "title": "Lower edge of the body",
    "part": "body",
    "unclear": "The side outline stops above it.",
    "assumed": "A straight edge",
    "settle": "Trace the lower edge.",
    "value": {"amount": 300, "unit": "mm"},
    "field": "outline:side",
    "view": "side",
    "box_mm": [2000, -800, 200, 2400, 800, 400],
    "picture": {"sha256": "sha256:" + "a" * 64, "box_px": [500, 100, 600, 150]},
    "severity": "high",
    "outline": "side-lower",
    "conflict": None,
    "camera": None,
}


def test_a_concern_can_say_everything_or_very_little():
    full = VehicleConcern.model_validate(CONCERN)
    assert json.loads(full.model_dump_json()) == CONCERN
    little = VehicleConcern(id="1", kind="design", code="low", title="The frame is low")
    assert little.severity is None


def test_the_concerns_of_a_build_are_read_over_every_route(vehicle, tmp_path):
    vehicle.save("doubtful")
    job = vehicle.build()
    assert job.checks == "pass"
    vehicle.save()  # A later revision does not matter.
    with TestClient(create_app(tmp_path / "projects", TOKEN, run_jobs=False)) as client:
        url = f"/v1/jobs/{job.job_id}/concerns"
        assert client.get(url).status_code == 403
        client.headers["Authorization"] = f"Bearer {TOKEN}"
        found = client.get(url).json()
        assert client.get(f"/v1/jobs/{uuid4()}/concerns").status_code == 404
    assert [c["id"] for c in found["concerns"]] == ["c", "b", "e", "a"]
    assert (found["revision"], found["status"], found["not_listed"]) == (1, "succeeded", 5)
    assert found["concerns"][0]["conflict"] == "length"
    command = [sys.executable, "-m", "ves.cli", "--data-dir", str(tmp_path / "projects")]
    command += ["concerns", str(job.job_id)]
    done = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(done.stdout) == found


def test_a_build_without_concerns_gives_an_empty_list(vehicle):
    vehicle.save("refused")
    waiting = vehicle.submit()
    for status in ("queued", "failed"):
        found = concerns(vehicle.jobs.get(waiting.job_id))
        assert (found.status, found.concerns, found.not_listed) == (status, [], 0)
        JobRunner(vehicle.service, poll_s=0.02).run_until_idle()
    vehicle.save()
    done = vehicle.build(idempotency_key="other")
    assert concerns(done).concerns == []
    for report in ({"concerns": 5, "shortened": []}, {"shortened": {"concerns": "many"}}):
        found = concerns(done.model_copy(update={"report": report}))
        assert (found.concerns, found.not_listed) == ([], 0)
    refused("not_a_vehicle_build", concerns, done.model_copy(update={"job_type": "mock"}))


@pytest.mark.parametrize(
    "wrong",
    [
        {"kind": "error"},
        {"title": ""},
        {"view": "top"},
        {"box_mm": [2400, -800, 200, 2000, 800, 400]},
        {"box_mm": [0, 0, 0, 1, 1]},
        {"value": {"amount": float("nan"), "unit": "mm"}},
        {"picture": {"sha256": "a" * 64}},
        {"result": "fail"},
        {"severity": "medium"},
    ],
)
def test_a_wrong_concern_is_refused(wrong):
    with pytest.raises(ValidationError):
        VehicleConcern.model_validate(CONCERN | wrong)


@pytest.fixture
def taking_rules(tmp_path, stand_in):
    """The stand-in as a generator that takes the rules."""
    file = tmp_path / "stand-in" / "vehicle.py"
    text = file.read_text(encoding="utf-8")
    text = text.replace("plan=True):", "plan=True, rules=()):\n    asked(rules)")
    text = text.replace(
        "timeout_s, progress):", "timeout_s, progress, rules=()):\n    asked(rules)"
    )
    text += """
def asked(rules):
    from ves.buildrules.rules import counting
    rule = counting(rules, "S1", "front-door", None)
    print(rule.rule_id)
"""
    file.write_text(text, encoding="utf-8")


def rule_for_doors(store, key="r"):
    check = {"kind": "seam_width", "gap_mm": 4, "tolerance_mm": 0.5}
    request = {"text": "4 mm", "check": check, "limits_basis": "decided", "decided_by": "owner"}
    request |= {"parts": ["front-door"]}
    return store.propose("person", ProposeRule(**request, idempotency_key=key))


def test_the_confirmed_rules_of_the_submission_reach_the_build(vehicle, taking_rules, monkeypatch):
    monkeypatch.setattr(rule_store, "in_checkout", lambda _: False)
    rules = rule_store.RuleStore(vehicle.service)
    vehicle.save()
    first = vehicle.build(key="first")
    assert first.status == "succeeded", first.error
    given = {r["rule_id"]: r["version"] for r in first.report["rules_given"]}
    assert given["S1"] == 1 and "L1" not in given
    waiting = vehicle.submit(key="second")
    rule_for_doors(rules)  # Too late for the build that waits.
    JobRunner(vehicle.service, poll_s=0.02).run_until_idle()
    late = vehicle.jobs.get(waiting.job_id).report["rules_given"]
    assert "L1" not in {r["rule_id"] for r in late}
    third = vehicle.build(key="third").report
    assert {"rule_id": "L1", "version": 1} in third["rules_given"]
    assert third["rules_unreadable"] == []


def test_two_rules_that_contradict_stop_the_build_with_a_reason(vehicle, taking_rules):
    vehicle.save()
    job = vehicle.submit()
    with vehicle.service._connect() as db:  # The store refuses this, so it is put in by hand.
        text = db.execute("SELECT inputs FROM jobs").fetchone()[0]
        inputs = json.loads(text)
        own = next(r for r in inputs["frozen"]["rules"] if r["rule_id"] == "S1")
        own = own | {"replaces": {"rule_id": "S1", "version": 1}, "parts": ["front-door"]}
        inputs["frozen"]["rules"] += [own | {"rule_id": name} for name in ("L1", "L2")]
        db.execute("UPDATE jobs SET inputs=?", (json.dumps(inputs),))
    JobRunner(vehicle.service, poll_s=0.02).run_until_idle()
    failed = vehicle.jobs.get(job.job_id)
    assert failed.error.code == "rules_contradict", failed.error.message
    assert "L1 and L2 both replace S1" in failed.error.message


def test_a_generator_without_rules_says_that_it_ignored_them(vehicle, monkeypatch):
    monkeypatch.setattr(rule_store, "in_checkout", lambda _: False)
    vehicle.save()
    report = vehicle.build(key="none").report
    assert (report["rules_given"], report["rules_used"], report["rules_not_followed"]) == (
        [],
        [],
        [],
    )
    store = rule_store.RuleStore(vehicle.service)
    rule_for_doors(store)
    request = {"text": "Later", "unchecked": "A person looks", "decided_by": "team"}
    store.propose("ai", ProposeRule(**request, idempotency_key="only-proposed"))
    report = vehicle.build(key="one").report
    assert report["rules_given"] == report["rules_used"] == []
    (ignored,) = report["rules_not_followed"]
    assert (ignored["rule_id"], ignored["version"]) == ("L1", 1)
    assert "takes no rules" in ignored["reason"]


def test_a_rule_for_another_vehicle_is_not_listed(vehicle):
    fields = {"text": "x", "unchecked": "A person looks", "decided_by": "team"}
    rules = [Rule(**fields, rule_id="L1", vehicle="other"), Rule(**fields, rule_id="L2")]
    for taken, name in ((True, "rules_given"), (False, "rules_not_followed")):
        assert [r["rule_id"] for r in told(rules, taken, "own")[name]] == ["L2"]
    many = [rules[1].model_copy(update={"rule_id": f"L{n}"}) for n in range(1, 104)]
    assert [told(many, taken, "own")["rules_not_listed"] for taken in (True, False)] == [3, 3]
