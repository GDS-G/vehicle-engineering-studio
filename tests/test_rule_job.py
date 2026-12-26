"""The check of a finished build against the build rules, on three invented boxes.

The build itself is entered by hand, so these tests need no vehicle generator.
"""

import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_adapters import called
from test_rule_store import TOKEN, folder, propose, seen, store, vehicle  # noqa: F401

from ves import rule_job
from ves.api import create_app
from ves.contracts import AcceptDeviation, Command, JobRequest
from ves.jobs import JobContext, JobRunner, JobService
from ves.mcp import create_server
from ves.service import DomainError

SHARED = "S5"  # Parts share no volume.


@pytest.fixture(scope="module")
def boxes(tmp_path_factory):
    """Two boxes that overlap by 2 mm and one that stands apart."""
    from build123d import Box, Pos, export_step

    made = {}
    for name, x in (("left", 0), ("right", 98), ("apart", 500)):
        path = tmp_path_factory.mktemp("boxes") / f"{name}.step"
        export_step(Pos(x, 0, 0) * Box(100, 100, 100), path)
        made[f"{name}.step"] = path.read_bytes()
    return made


class Built:
    """A project with one vehicle build that is finished."""

    def __init__(self, store, boxes, leave_out=(), name="car", **subject):  # noqa: F811
        self.rules, self.service = store, store.projects
        self.jobs = JobService(self.service)
        self.pid = vehicle(store, name)
        parts = [
            {
                "name": file.removesuffix(".step"),
                "role": "panel",
                "file": file,
                "sha256": "sha256:" + hashlib.sha256(data).hexdigest(),
            }
            for file, data in boxes.items()
        ]
        described = {"vehicle": store._vehicle(self.pid), "parts": parts, **subject}
        files = boxes | {"subject.json": json.dumps(described).encode()}
        self.files = {n: d for n, d in files.items() if n not in leave_out}
        self.build = self.enter()

    def enter(self, job_type="vehicle-build", status="succeeded"):
        job_id, artifacts = str(uuid4()), []
        for name, data in self.files.items():
            kept = self.service.artifacts.put(data)
            entry = {"name": name, "artifact_id": kept.artifact_id, "size_bytes": kept.size_bytes}
            artifacts.append(entry)
        with self.service._connect() as db:
            db.execute(
                "INSERT INTO jobs (id,project_id,key,request,job_type,params,inputs,base_revision,"
                "status,max_attempts,timeout_s,next_run,created_at,artifacts) "
                "VALUES (?,?,?,'{}',?,'{}','{}',1,?,1,60,0,'2026-01-01T00:00:00Z',?)",
                (job_id, str(self.pid), job_id, job_type, status, json.dumps(artifacts)),
            )
        return job_id

    def submit(self, build=None, pid=None):
        request = {
            "project_id": pid or self.pid,
            "base_revision": 1,
            "idempotency_key": str(uuid4()),
            "job_type": rule_job.JOB_TYPE,
            "params": {"build_job_id": build or self.build},
        }
        return self.jobs.submit(JobRequest(**request))

    def run(self, job=None):
        job = job or self.submit()
        JobRunner(self.service, poll_s=0.02).run_until_idle()
        return self.jobs.get(job.job_id)

    def rule(self, job, rule_id=SHARED):
        return rule_job.findings(self.jobs, job.job_id, rule_id, 100)


def refused(code, call, *args, **kwargs):
    with pytest.raises(DomainError) as error:
        call(*args, **kwargs)
    assert error.value.code == code, error.value.message


def test_a_check_reports_and_never_fails_the_build(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    job = built.run()
    assert (job.status, job.error, job.checks) == ("succeeded", None, None)
    assert [a.name for a in job.artifacts] == ["rule-report.json"]
    found = rule_job.overview(built.jobs, job.job_id)
    assert (str(found.build_job_id), found.build_revision) == (built.build, 1)
    assert found.counts == job.report["counts"] and found.counts["not_met"] >= 1
    assert sum(found.counts[s] for s in ("met", "not_met", "not_checked", "proposed")) == len(
        found.rules
    )
    listed = {r.rule_id: r for r in found.rules}
    assert (listed[SHARED].status, listed[SHARED].not_met) == ("not_met", 1)
    assert listed["S6"].status == "met"
    first = built.rule(job).findings[0].finding
    assert (first.status, sorted(first.parts)) == ("not_met", ["left", "right"])
    assert first.value == pytest.approx(2 * 100 * 100, rel=0.01)


def test_a_check_says_what_it_does(store, boxes, folder):  # noqa: F811
    built, steps = Built(store, boxes), []

    class Context(JobContext):
        def progress(self, *step):
            steps.append(step)

    params = rule_job.BuildRulesParams(build_job_id=built.build)
    with built.service._connect() as db:
        given = rule_job.freeze(params, db, str(built.pid))
    rule_job.check(
        Context(
            params=params,
            output=folder / "output",
            attempt=1,
            artifact_root=built.service.artifacts.root,
            timeout_s=60,
            frozen=given,
        )
    )
    assert steps == [("Reading the parts", 0, 2), ("Measuring the parts", 1, 2), ("Done", 2, 2)]


def test_only_a_finished_build_with_its_parts_is_checked(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    refused("not_found", built.submit, str(uuid4()))
    refused("not_found", built.submit, pid=vehicle(store, "other"))
    refused("no_finished_build", built.submit, built.enter(status="failed"))
    refused("no_finished_build", built.submit, built.enter(job_type="mock"))
    refused("no_part_list", Built(store, boxes, ["subject.json"], "old").submit)


def test_a_graph_node_cannot_check_a_build(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    node = {"node_id": "all", "kind": "cad", "generator": rule_job.JOB_TYPE}
    node |= {"generator_version": "1", "parameters": {"build_job_id": built.build}}
    command = {
        "schema_version": "1.2",
        "project_id": built.pid,
        "base_revision": 1,
        "idempotency_key": "node",
        "operation": "define_node",
        "args": node,
    }
    built.service.submit(Command.model_validate(command))
    request = {"project_id": built.pid, "base_revision": 2, "idempotency_key": "n"}
    refused("unsupported_job", built.jobs.submit, JobRequest(**request, node_id="all"))


def test_a_part_that_is_missing_or_changed_is_named(store, boxes):  # noqa: F811
    built = Built(store, boxes, ["left.step"], "lost")
    job = built.run()
    assert job.status == "succeeded"
    reasons = {
        n.finding.reason for n in built.rule(job, "S6").findings if n.finding.parts == ["left"]
    }
    assert reasons == {"Its file cannot be read"}
    for change in ("damaged", "gone"):
        built = Built(store, boxes, name=change)
        path = built.service.artifacts.root / hashlib.sha256(boxes["left.step"]).hexdigest()
        path.chmod(0o600)
        path.write_bytes(b"x") if change == "damaged" else path.unlink()
        job = built.run()
        assert job.status == "succeeded", job.error
        sixth = {tuple(n.finding.parts): n.finding for n in built.rule(job, "S6").findings}
        assert sixth["left",].reason == "Its file cannot be read"
        assert sixth["right",].status == sixth["apart",].status == "met"
        path.unlink(missing_ok=True)
    broken = Built(store, boxes, name="broken", parts=[]).run()
    assert (broken.status, broken.error.code) == ("failed", "invalid_input")


def test_the_rules_are_those_of_the_submission(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    first = propose(store)
    waiting = built.submit()
    store.withdraw(first.rule_id, seen(1, "withdraw"))
    listed = {r.rule_id: r for r in rule_job.overview(built.jobs, built.run(waiting).job_id).rules}
    assert listed[first.rule_id].proposed
    later = rule_job.overview(built.jobs, built.run().job_id)
    assert first.rule_id not in {r.rule_id for r in later.rules}


def test_an_accepted_finding_stays_accepted_in_the_next_check(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    job = built.run()
    result = built.rule(job)
    fields = {
        "job_id": job.job_id,
        "deviation_id": uuid4(),
        "rule_id": SHARED,
        "rule_version": result.rule.version,
        "finding": result.findings[0].number,
        "reason": "Fine on this one",
        "decided_by": "owner",
        "idempotency_key": "accept",
    }
    other = vehicle(store, "other")
    request = AcceptDeviation(**fields)
    refused("not_found", rule_job.accept, built.jobs, store, other, request)
    with TestClient(create_app(built.service.root, TOKEN)) as web:
        web.headers["Authorization"] = f"Bearer {TOKEN}"
        url = f"/v1/projects/{built.pid}/deviations"
        reply = web.post(url, json=request.model_dump(mode="json"))
        assert reply.status_code == 200, reply.text
        assert len(web.get(url).json()["deviations"]) == 1
    again = built.run()
    result = built.rule(again)
    assert (result.rule.status, result.rule.accepted) == ("not_met", 1)
    assert result.findings[-1].finding.accepted.reason == "Fine on this one"
    # The report of before does not change.
    assert built.rule(job).rule.accepted == 0


def test_open_findings_come_first_with_their_own_number(store, boxes, monkeypatch):  # noqa: F811
    built = Built(store, boxes)
    job = built.run()
    _, report = rule_job.load(built.jobs, job.job_id)
    result = next(r for r in report.results if r.rule_id == SHARED)
    worst = next(f for f in result.findings if f.status == "not_met")
    accepted = {"deviation_id": uuid4(), "version": 1, "reason": "Fine"}
    settled = worst.model_validate(worst.model_dump() | {"accepted": accepted})
    fine = worst.model_validate({"status": "met"})
    unseen = worst.model_validate({"status": "not_checked", "reason": "No place"})
    data = result.model_dump() | {"findings": [fine, settled, unseen, worst]}
    changed = report.model_copy(update={"results": [type(result).model_validate(data)]})
    monkeypatch.setattr(rule_job, "load", lambda *_: (job, changed))
    found = rule_job.findings(built.jobs, job.job_id, SHARED, 3)
    assert [n.number for n in found.findings] == [3, 2, 0] and found.not_listed == 1
    assert (found.rule.met, found.rule.not_met, found.rule.accepted) == (1, 2, 1)
    many = [unseen.model_copy(update={"reason": f"Reason {n}"}) for n in range(9)]
    several = result.model_copy(update={"findings": [fine, *many, unseen, unseen]})
    said = rule_job.summary(several).reasons
    assert said == ["No place", "Reason 0", "Reason 1", "Reason 2", "Reason 3"]


def test_the_report_over_every_route(store, boxes, folder):  # noqa: F811
    built = Built(store, boxes)
    waiting = built.submit()
    refused("no_report", rule_job.overview, built.jobs, waiting.job_id)
    refused("not_a_rule_check", rule_job.overview, built.jobs, built.build)
    # A client that gives the ID of the build learns which one to give.
    with pytest.raises(DomainError, match="ID of a vehicle build. Give the ID of its build-rules-"):
        rule_job.overview(built.jobs, built.build)
    job = built.run(waiting)
    refused("not_found", rule_job.findings, built.jobs, job.job_id, "S99", 10)
    whole = rule_job.overview(built.jobs, job.job_id).model_dump(mode="json")
    single = built.rule(job).model_dump(mode="json")
    with TestClient(create_app(built.service.root, TOKEN)) as web:
        url = f"/v1/jobs/{job.job_id}/build-rules"
        assert web.get(url).status_code == 403
        web.headers["Authorization"] = f"Bearer {TOKEN}"
        assert web.get(url).json() == whole
        assert web.get(f"{url}/{SHARED}").json() == single
        assert web.get(f"{url}/{SHARED}?limit=0").status_code == 422
    line = [sys.executable, "-m", "ves.cli", "--data-dir", str(folder), "rule-report"]
    for more, expected in (([], whole), (["--rule", SHARED], single)):
        done = subprocess.run([*line, str(job.job_id), *more], capture_output=True, text=True)
        assert json.loads(done.stdout) == expected, done.stderr

    async def client():
        arguments = ["-m", "ves.cli", "--data-dir", str(folder), "mcp"]
        server = StdioServerParameters(command=sys.executable, args=arguments)
        async with stdio_client(server) as streams, ClientSession(*streams) as session:
            await session.initialize()
            asked = {"job_id": str(job.job_id)}
            report = await session.call_tool("get_rule_report", asked | {"whole": True})
            found = await session.call_tool("get_rule_findings", asked | {"rule_id": SHARED})
            return report.structuredContent, found.structuredContent

    told = rule_job.overview(built.jobs, job.job_id, measured=True).model_dump(mode="json")
    # Only an AI client reads which program checked, because the contract has no place for it yet.
    assert asyncio.run(client()) == (told | {"checked_by": job.report["checked_by"]}, single)


def test_a_damaged_report_is_refused(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    job = built.run()
    other = built.service.artifacts.put(b"{}")
    entry = [{"name": "rule-report.json", "artifact_id": other.artifact_id, "size_bytes": 2}]
    with built.service._connect() as db:
        db.execute("UPDATE jobs SET artifacts=? WHERE id=?", (json.dumps(entry), str(job.job_id)))
    refused("report_unreadable", rule_job.overview, built.jobs, job.job_id)


def test_a_report_names_what_nobody_measured_and_what_is_missing(store, boxes):  # noqa: F811
    lost = {"name": "lid", "role": "trunk-lid", "reason": "Its solid was invalid"}
    seam = {"kind": "seam", "name": "lid-seam", "parts": ["left"], "reason": "It is not closed"}
    built = Built(store, boxes, missing=[lost], left_out=[seam])
    job = built.run()
    found = rule_job.overview(built.jobs, job.job_id)
    assert [p.model_dump() for p in found.missing] == [lost]
    assert {p.name for p in found.parts} >= {"left"} and all(p.role for p in found.parts)
    assert found.places.not_measured == ["lid-seam"] and not found.places.measured
    assert [(p.name, p.reason) for p in found.open_places] == [("lid-seam", "It is not closed")]
    rules = {r.rule_id: r for r in found.rules}
    assert rules["S1"].places.not_measured == ["lid-seam"] and rules["S1"].status == "not_checked"
    assert rules["S6"].places is None

    short = called(create_server(built.service.root), "get_rule_report", job_id=str(job.job_id))
    assert short["places"] == {"measured": 0, "partly": 0, "not_measured": 1}
    assert short["open_places"][0]["reason"] == "It is not closed" and short["missing"] == [lost]
    assert [r["places"] for r in short["rules"] if r["rule_id"] == "S6"] == [None]


def test_the_reasons_name_the_worst_places_with_their_values(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    _, report = rule_job.load(built.jobs, built.run().job_id)
    result = next(r for r in report.results if r.rule_id == SHARED)
    bad = next(f for f in result.findings if f.status == "not_met")

    def finding(value, **more):
        fields = {"value": value, "unit": "mm", "limit": 1.1, "worse": "higher", "reason": None}
        status = "not_met" if value > 1.1 else "met"
        fields |= {"status": status, "place": None, "parts": ["hood"]} | more
        return bad.model_validate(bad.model_dump() | fields)

    def said(*findings):
        return rule_job.summary(result.model_copy(update={"findings": findings}), True).reasons

    seam = {"place": "seam-hood", "parts": ["hood", "body"]}
    accepted = {"deviation_id": uuid4(), "version": 1, "reason": "Fine"}
    assert said(finding(2), finding(5, **seam), finding(3, **seam, accepted=accepted)) == [
        "seam-hood, hood and body: worst 5 mm, limit 1.1 mm, places: 2, accepted: 1",
        "hood: worst 2 mm, limit 1.1 mm",
    ]
    # What a reason says already is not said twice. A limit in it is no measured value.
    assert said(finding(3.14159, reason="hood is 3.14 mm thick")) == [
        "limit 1.1 mm. hood is 3.14 mm thick"
    ]
    assert said(finding(1.105, reason="More than 1.1 mm")) == [
        "hood: worst 1.105 mm, limit 1.1 mm. More than 1.1 mm"
    ]
    # A bare number in the reason is no value: it can be a number of places.
    assert said(finding(3, reason="3 of 90 places are too thick")) == [
        "hood: worst 3 mm, limit 1.1 mm. 3 of 90 places are too thick"
    ]
    assert said(finding(3, reason="hood is 3 mm thick")) == ["limit 1.1 mm. hood is 3 mm thick"]
    # What is open comes before what a person accepted, however large that is.
    fine = [finding(9 + n, parts=[f"part-{n}"], accepted=accepted) for n in range(6)]
    assert said(*fine, finding(1.2))[0] == "hood: worst 1.2 mm, limit 1.1 mm"
    assert said(finding(9, accepted=accepted), finding(1.2)) == [
        "hood: worst 1.2 mm, limit 1.1 mm, places: 2, accepted: 1"
    ]
    # Many broken places never hide that others were not checked.
    unseen = bad.model_validate({"status": "not_checked", "reason": "No seam"})
    many = [finding(n + 2, parts=[f"part-{n}"]) for n in range(8)]
    found = said(*many, unseen, unseen)
    assert len(found) == 5 and found[0].startswith("part-7: worst 9 mm") and found[-1] == "No seam"
    assert said(finding(1)) == []
    # The window and REST keep the plain texts, because the window writes names and values itself.
    plain = result.model_copy(
        update={"findings": [finding(5, reason="Uneven"), finding(2), unseen]}
    )
    assert rule_job.summary(plain).reasons == ["Uneven", "No seam"]


def test_proposed_rules_are_counted_on_their_own(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    before = rule_job.overview(built.jobs, built.run().job_id).counts
    assert before["proposed"] == 0
    limits = {"check": {"kind": "seam_width", "gap_mm": 40, "tolerance_mm": 1}}
    propose(store, "wide", unchecked=None, limits_basis="decided", **limits)
    job = built.run()
    found = rule_job.overview(built.jobs, job.job_id)
    assert found.counts == before | {"proposed": 1} == job.report["counts"]


def test_a_report_says_which_program_made_it(store, boxes):  # noqa: F811
    built = Built(store, boxes)
    job = built.run()
    by = job.report["checked_by"]
    assert by == rule_job.checker() and by["code"].startswith("sha256:")
    assert set(by) == {"ves", "code", *rule_job.PACKAGES} and None not in by.values()
    server = create_server(built.service.root)

    def read():
        _, found = asyncio.run(server.call_tool("get_rule_report", {"job_id": str(job.job_id)}))
        return found.get("result", found)

    assert read()["checked_by"] == by
    with built.service._connect() as db:  # A check from before this was recorded.
        db.execute(
            "UPDATE jobs SET report=json_remove(report,'$.checked_by','$.counts.proposed') "
            "WHERE id=?",
            (str(job.job_id),),
        )
    assert read()["checked_by"] is None and read()["counts"]["proposed"] == 0


@pytest.mark.parametrize("changed", ["cad/fit_kernel.py", "generators/measure.py", "outline.py"])
def test_a_change_of_what_measures_is_another_checker(tmp_path, monkeypatch, changed):
    copy = tmp_path / "ves"
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(Path(rule_job.__file__).parent, copy, ignore=skip)
    monkeypatch.setattr(rule_job, "__file__", str(copy / "rule_job.py"))
    fresh = rule_job.checker.__wrapped__
    before = fresh()
    assert before == rule_job.checker()  # The place of the installation says nothing.
    (copy / "api.py").write_text("# Not a part of any check")
    assert fresh() == before
    with (copy / changed).open("a") as file:
        file.write("# Changed")
    assert fresh()["code"] != before["code"]
