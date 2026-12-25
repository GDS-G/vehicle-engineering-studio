"""Two builds of one invented project, entered by hand, so no generator is needed."""

import json
from uuid import UUID, uuid4

import pytest
from test_adapters import called
from test_outlines import command, outline
from test_rule_store import folder, store, vehicle  # noqa: F401

from ves import compare, rule_job
from ves.buildrules.report import RuleReport
from ves.contracts import Command
from ves.jobs import JobService
from ves.mcp import create_server
from ves.service import DomainError

PLAN = [[900.0, 0.0], [900.0, 600.0], [100.0, 0.0]]
GAP = "gap to its neighbours, largest is {} mm, expected 3 mm, limit 0.5 mm (9 of 9 places)"


def check(result, sentence, part="door"):
    word = {"pass": "Good", "fail": "Failed", "not_measured": "Not measured"}[result]
    return {"code": "x", "part": part, "result": result, "sentence": f"{word}: {sentence}"}


def rule(rule_id, *findings):
    status = next(s for s in ("not_met", "not_checked") if s in {f["status"] for f in findings})
    return {
        "rule_id": rule_id,
        "version": 1,
        "text": f"Rule {rule_id}",
        "proposed": False,
        "limits_basis": "decided",
        "status": status,
        "findings": list(findings),
    }


def seam(value):
    return {"status": "not_met", "value": value, "unit": "mm", "limit": 2.5, "worse": "lower"}


class Car:
    def __init__(self, store):  # noqa: F811
        self.service, self.jobs = store.projects, JobService(store.projects)
        self.store, self.pid, self.revision = store, vehicle(store), 1

    def edit(self, operation, args):
        edit = Command.model_validate(command(self.pid, self.revision, operation, args, "1.6"))
        self.revision = self.service.submit(edit).new_revision

    def enter(self, job_type, report, params=(), files=(), status="succeeded", second=0):
        job_id, artifacts = uuid4(), []
        for name, data in dict(files).items():
            kept = self.service.artifacts.put(data)
            entry = {"name": name, "artifact_id": kept.artifact_id, "size_bytes": kept.size_bytes}
            artifacts.append(entry)
        values = (str(job_id), str(self.pid), str(job_id), job_type, json.dumps(dict(params)))
        values += (self.revision, status, f"2026-01-01T00:00:{second:02}Z")
        with self.service._connect() as db:
            db.execute(
                "INSERT INTO jobs (id,project_id,key,request,job_type,params,inputs,base_revision,"
                "status,max_attempts,timeout_s,next_run,created_at,artifacts,report) "
                "VALUES (?,?,?,'{}',?,?,'{}',?,?,1,60,0,?,?,?)",
                (*values, json.dumps(artifacts), json.dumps(report)),
            )
        return job_id

    def build(self, result, checks, parts=("body", "door"), **how):
        listed = [{"name": n, "built": True} for n in parts] + [{"name": "lost", "built": False}]
        report = {"result": result, "checks": checks, "parts": listed}
        return self.enter("vehicle-build", report, **how)

    def rules(self, build, *results, second=0):
        report = RuleReport(
            vehicle="car", parts=[], rules_sha256="sha256:" + "0" * 64, results=list(results)
        )
        files = {rule_job.REPORT: report.model_dump_json().encode()}
        params = {"build_job_id": str(build)}
        return self.enter(rule_job.JOB_TYPE, {}, params, files, second=second)


@pytest.fixture
def car(store):  # noqa: F811
    return Car(store)


def test_two_builds_differ_in_design_parts_checks_and_rules(car):
    line = outline()
    car.edit("define_outline", line)
    failed = check("fail", GAP.format(5.2))
    low, fine = check("fail", "flange is 1 mm", "body"), check("pass", "length is 1 mm", "body")
    first = car.build("fail", [failed, low, fine], ("body", "door", "hood"))
    unseen = {"status": "not_checked", "reason": "No check is written yet"}
    car.rules(first, rule("S1", unseen), rule("S2", seam(1.0)), rule("B1", unseen))
    car.edit("define_outline", line | {"points": [[2000, 300], [900, 1210], [-1900, 350]]})
    second = car.build("fail", [check("pass", GAP.format(3.1)), low, fine], ("body", "door", "lid"))
    results = rule("S2", seam(1.0)), rule("B1", unseen)
    car.rules(second, rule("S1", seam(2.4)), *results, second=1)
    # The newest check of a build counts.
    car.rules(second, rule("S1", seam(2.0), seam(1.5), unseen), *results, second=2)

    found = compare.builds(car.jobs, first, second)
    assert (found.before_revision, found.after_revision) == (2, 3)
    assert (found.parts_lost, found.parts_gained) == (["hood"], ["lid"])
    (moved,) = found.design
    assert moved.what == "outline side: points" and "up to" in moved.after
    assert 5 < float(moved.after.split("up to ")[1].split()[0]) <= 10
    (gap,) = found.checks
    assert gap.what == "door: gap to its neighbours, largest"
    assert "5.2 mm" in gap.before and gap.after.startswith("Good") and "3.1 mm" in gap.after
    assert found.checks_still_open == ["body: flange. Failed: flange is 1 mm"]
    (seams,) = found.rules
    assert seams.before == "not checked, version 1, No check is written yet"
    assert seams.after == "not met, version 1, worst 1.5 mm (limit 2.5)"
    assert len(found.rules_still_not_met) == 1 and "Rule S2" in found.rules_still_not_met[0]
    assert "checked in neither build: 1." in found.note
    same = compare.builds(car.jobs, second, second)
    assert not (same.design or same.checks or same.rules or same.parts_lost)


def test_a_build_without_a_rule_check_is_named(car):
    first, second = car.build("pass", []), car.build("pass", [])
    car.rules(first, rule("S2", seam(1.0)))
    found = compare.builds(car.jobs, first, second)
    assert found.rules is None and found.rules_still_not_met is None
    assert "No finished build-rules-check of the build after" in found.note


def test_checks_with_the_same_words_stay_apart(car):
    twice = [check("fail", "rim is 1 mm"), check("fail", "rim is 2 mm")]
    first = car.build("fail", twice)
    second = car.build("fail", [twice[0], check("pass", "rim is 9 mm")])
    found = compare.builds(car.jobs, first, second)
    assert [(c.before, c.after) for c in found.checks] == [
        ("Failed: rim is 2 mm", "Good: rim is 9 mm")
    ]
    assert len(found.checks_still_open) == 1


def test_revisions_show_added_and_removed_outlines_and_sizes(car):
    line = outline()
    car.edit("define_outline", line)
    car.edit(
        "define_outline",
        outline("hood", view="plan", use="panel", points=PLAN, corners=[0, 1, 2], drawing=None),
    )
    car.edit("remove_outline", {"outline_id": line["outline_id"]})
    spec = car.service.get_project(car.pid).vehicle_spec.model_dump(mode="json")
    car.edit("set_vehicle_spec", spec | {"length_mm": 4000, "provenance": "x" * 900})
    server = create_server(car.service.root)
    ids = {"project_id": str(car.pid)}
    found = called(server, "compare_revisions", **ids, before=2, after=5)
    listed = {c["what"]: (c["before"], c["after"]) for c in found["design"]}
    assert listed["length_mm"] == (None, 4000)
    assert listed["provenance"] == ("invented", "changed, too long to show")
    assert listed["outline side"] == ("3 points", None)
    assert listed["outline hood"] == (None, "3 points")
    assert "does not exist" in called(server, "compare_revisions", **ids, before=2, after=99)


def test_only_finished_builds_of_one_project_are_compared(car, store):  # noqa: F811
    good = car.build("pass", [])
    failed = car.build("fail", [], status="failed")
    smoke = car.enter("cad-smoke", {})
    other = Car.__new__(Car)
    other.service, other.jobs, other.revision = car.service, car.jobs, 1
    other.pid = vehicle(store, "other")
    foreign = other.build("pass", [])
    for wrong, code in (
        (failed, "no_report"),
        (smoke, "not_a_vehicle_build"),
        (foreign, "other_project"),
        (UUID(int=1), "not_found"),
    ):
        with pytest.raises(DomainError) as error:
            compare.builds(car.jobs, good, wrong)
        assert error.value.code == code
