"""CAD recipes as durable jobs, with the real job runner."""

import ast
import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from ves.cad import CadError
from ves.cad import job as cad_job
from ves.cad.fixtures import fixture_text
from ves.contracts import Command, CreateProject, JobRequest
from ves.jobs import JobFailure, JobRunner, JobService
from ves.service import DomainError, ProjectService

REPO = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


class Bench:
    def __init__(self, root):
        self.service = ProjectService(root)
        self.jobs = JobService(self.service)
        self.runner = JobRunner(self.service, poll_s=0.02, backoff_s=0.01)
        request = CreateProject(name="CAD jobs", creation_key="c")
        self.id = self.service.create_project(request).project_id

    def submit(self, recipe, key, base=None):
        return self.jobs.submit(
            JobRequest(
                project_id=self.id,
                base_revision=self.head.revision if base is None else base,
                idempotency_key=key,
                job_type="cad-recipe",
                params={"recipe": recipe},
            )
        )

    def run(self, recipe, key):
        job = self.submit(recipe, key)
        self.runner.run_until_idle()
        return self.jobs.get(job.job_id)

    def refused(self, recipe) -> str:
        with pytest.raises(DomainError) as caught:
            self.submit(recipe, "refused")
        return caught.value.code

    @property
    def head(self):
        return self.service.get_project(self.id)


@pytest.fixture
def bench(tmp_path):
    return Bench(tmp_path / "projects")


def box(height=30, **changes) -> dict:
    recipe = json.loads(fixture_text("box"))
    recipe["steps"][0]["distance"] = height
    return {**recipe, **changes}


def test_recipe_job_defines_its_part_once(bench):
    done = bench.run(box(), "first")
    assert (done.status, done.attempts, done.new_revision) == ("succeeded", 1, 1), done.error
    stored = {a.name: a.artifact_id for a in done.artifacts}
    assert set(stored) == {"part.brep", "part.step", "part.json", "report.json", "recipe.json"}
    (part,) = bench.head.assembly.parts
    assert str(part.part_id) == box()["part_id"] and part.revision == 1
    assert {a.artifact_id for a in part.artifacts} == {stored["part.brep"], stored["part.step"]}
    assert json.loads(bench.service.artifacts.get(stored["part.json"])) == part.model_dump(
        mode="json"
    )
    assert bench.service.inspect(bench.id) == []
    assert bench.service.list_revisions(bench.id)[0].operation == "define_part"

    # The same recipe has nothing to add. A different one may not take the number.
    again = bench.run(box(), "again")
    assert (again.status, again.new_revision) == ("succeeded", None), again.error
    assert bench.refused(box(31)) == "recipe_conflict"
    assert bench.refused(box(31, revision=3)) == "part_revision"
    assert bench.run(box(31, revision=2), "next").new_revision == 2
    assert len(bench.head.assembly.parts) == 2


def test_two_recipes_queued_for_one_part_revision(bench):
    """Both pass the check at submission, so the check at the commit has to decide."""
    jobs = [bench.submit(box(height), f"h{height}", base=0) for height in (30, 31)]
    bench.runner.run_until_idle()
    first, second = (bench.jobs.get(j.job_id) for j in jobs)
    assert (first.status, first.new_revision) == ("succeeded", 1)
    assert (second.status, second.error.code) == ("failed", "recipe_conflict")
    assert bench.head.revision == 1 and len(bench.head.assembly.parts) == 1


def test_rolled_back_part_number_stays_used(bench):
    bench.run(box(), "first")
    bench.service.submit(
        Command.model_validate(
            {
                "schema_version": "1.2",
                "project_id": bench.id,
                "base_revision": 1,
                "idempotency_key": "back",
                "operation": "rollback",
                "args": {"revision": 0},
            }
        )
    )
    assert bench.refused(box()) == "part_revision"


def test_preliminary_purpose_is_recorded_everywhere(bench):
    recipe = box(purpose="preliminary_test")
    done = bench.run(recipe, "preliminary")
    assert (done.status, done.new_revision) == ("succeeded", 1), done.error
    assert done.report["purpose"] == "preliminary_test"
    stored = {a.name: a.artifact_id for a in done.artifacts}
    for name in ("recipe.json", "report.json"):
        data = json.loads(bench.service.artifacts.get(stored[name]))
        assert data["purpose"] == "preliminary_test", name
    (part,) = bench.head.assembly.parts
    saved = json.loads(bench.service.artifacts.get(stored["part.json"]))
    assert part.provenance == saved["provenance"]
    assert part.provenance.startswith("PRELIMINARY TEST. ")
    # The same shape cannot swap its purpose under one part revision.
    assert bench.refused(box()) == "recipe_conflict"
    assert bench.run(recipe, "again").new_revision is None


def test_only_test_purposes_are_accepted(bench):
    assert bench.refused(box(purpose="vehicle")) == "invalid_params"
    assert bench.refused({"path": "recipe.json"}) == "invalid_params"


def test_failed_recipe_names_its_step_and_is_final(bench):
    recipe = box()
    tool = {**recipe["steps"][0], "id": "far", "placement": {"translation_mm": [900, 0, 0]}}
    cut = {"op": "cut", "id": "cut", "target": recipe["steps"][0]["id"], "tools": ["far"]}
    done = bench.run({**recipe, "steps": [recipe["steps"][0], tool, cut]}, "miss")
    assert (done.status, done.attempts, done.error.code) == ("failed", 1, "no_effect")
    assert done.error.message.startswith("Step cut: ")
    assert bench.head.revision == 0


@pytest.mark.parametrize("code", sorted(cad_job.RETRYABLE))
def test_each_cad_error_becomes_a_job_error(tmp_path, monkeypatch, code):
    def fail(*_args, **_options):
        raise CadError(code, "What happened")

    monkeypatch.setattr(cad_job, "run_recipe", fail)
    context = SimpleNamespace(params=SimpleNamespace(recipe=None), output=tmp_path)
    with pytest.raises(JobFailure) as caught:
        cad_job.build(context)
    failure = caught.value
    assert (failure.code, failure.message) == (code, "What happened")
    assert failure.retryable == (code in ("file_error", "worker_crashed"))


def test_no_cad_error_code_is_forgotten():
    raised = set()
    for path in (REPO / "src" / "ves" / "cad").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "CadError":
                raised |= {c.value for c in ast.walk(node.args[0]) if isinstance(c, ast.Constant)}
    raised.remove("code")  # worker._failure repeats the code its child reported.
    runbook = (REPO / "docs" / "runbooks" / "cad.md").read_text("utf-8")
    table = runbook.split("| Codes | Meaning |")[1].split("\n\n")[0]
    listed = {c for row in table.splitlines()[2:] for c in re.findall("`(.*?)`", row.split("|")[1])}
    assert set(cad_job.RETRYABLE) == listed
    assert raised <= listed, raised - listed
