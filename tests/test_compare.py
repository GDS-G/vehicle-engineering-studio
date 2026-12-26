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
    status = next(
        s for s in ("not_met", "not_checked", "met") if s in {f["status"] for f in findings}
    )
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


def as_json(report):
    return json.dumps(report).encode()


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

    def build(self, result, checks, parts=("body", "door"), full=None, **how):
        listed = [{"name": n, "built": True} for n in parts] + [{"name": "lost", "built": False}]
        report = {"result": result, "checks": checks, "parts": listed}
        if full is not None:
            report["files"] = {"report": "report.json"}
            how["files"] = {"report.json": full if isinstance(full, bytes) else as_json(full)}
        return self.enter("vehicle-build", report, **how)

    def rules(self, build, *results, second=0, by=(("ves", "1"),)):
        report = RuleReport(
            vehicle="car", parts=[], rules_sha256="sha256:" + "0" * 64, results=list(results)
        )
        files = {rule_job.REPORT: report.model_dump_json().encode()}
        params = {"build_job_id": str(build)}
        return self.enter(
            rule_job.JOB_TYPE, {"checked_by": by and dict(by)}, params, files, second=second
        )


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
    assert seams.after == "not met, version 1, places: 2, worst 1.5 mm (limit 2.5)"
    (still,) = found.rules_still_not_met
    assert (still.what, still.trend, still.before) == ("S2: Rule S2", "same", still.after)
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


def test_a_good_check_or_rule_that_is_gone_is_said(car):
    length, rim = check("pass", "length is 4780 mm", "body"), check("pass", "rim is 1 mm")
    first, second = car.build("pass", [length, rim]), car.build("pass", [rim])
    met = {"status": "met"}
    car.rules(first, rule("S1", met), rule("S2", met))
    car.rules(second, rule("S2", met), second=1)
    lost = compare.builds(car.jobs, first, second)
    assert [(c.what, c.before, c.after) for c in lost.checks] == [
        ("body: length", "Good: length is 4780 mm", None)
    ]
    assert [(c.what, c.after) for c in lost.rules] == [("S1: Rule S1", None)]
    gained = compare.builds(car.jobs, second, first)
    assert not gained.checks and not gained.rules
    assert "Good checks that only the build after has: 1." in gained.note
    assert "only the check of the build after has: 1." in gained.note


# The sentences of ves.generators.vehicle._describe, also those without a number.
GOOD = "Good: skin faces that lean is 0, limit 0"
UNSEEN = "Not measured: skin faces that lean. {} faces of the skin lean too far to be measured"
FAILED = "Failed: skin faces that lean, at x 1, y 2, z {}"


@pytest.mark.parametrize("named", [True, False])
def test_a_check_keeps_its_name_whatever_its_sentence_says(car, named):
    def build(result, sentence):
        listed = [{"code": "x", "part": "door", "result": result, "sentence": sentence}]
        raw = {"checks": [{"check": "door: skin faces that lean", "result": result}]}
        full = {"checks": listed} | ({"details": raw} if named else {})
        return car.build("incomplete", listed, full=full)

    def seen(before, after):
        found = compare.builds(car.jobs, before, after)
        return [(c.before, c.after) for c in found.checks], len(found.checks_still_open)

    good, three = build("pass", GOOD), build("not_measured", UNSEEN.format(3))
    four, failed = build("not_measured", UNSEEN.format(4)), build("fail", FAILED.format(3))
    assert seen(good, three) == ([(GOOD, UNSEEN.format(3))], 0)
    assert seen(failed, three) == ([(FAILED.format(3), UNSEEN.format(3))], 0)
    assert seen(three, four) == ([], 1)
    assert seen(failed, build("fail", FAILED.format(9))) == (
        [(FAILED.format(3), FAILED.format(9))],
        0,
    )


def test_the_whole_report_counts_and_not_the_shortened_one(car):
    low, fine = check("fail", "flange is 1 mm"), check("pass", "length is 1 mm")
    whole = {"checks": [low, fine]}
    first = car.build("fail", [low, fine], full=whole)
    assert not compare.builds(car.jobs, first, car.build("fail", [low], full=whole)).checks
    damaged = car.build("fail", [low], full=b"no report")
    with car.service._connect() as db:
        db.execute(
            "UPDATE jobs SET report=json_set(report,'$.shortened.checks',1) WHERE id=?",
            (str(damaged),),
        )
    found = compare.builds(car.jobs, first, damaged)
    assert "The build after has more checks than its report shows: 1." in found.note


def test_a_moved_worst_place_and_a_lost_part_are_no_noise(car):
    def pillar(z, result="pass"):
        return check(result, f"pillar beside the glass, least at z = {z} is 210 mm", "body")

    apart = check("pass", "no overlap: body/hood", None)
    wide = check("fail", "gap to its neighbours is 9 mm", "hood")
    first = car.build("fail", [pillar(1368), apart, wide], ("body", "hood"))
    second = car.build("pass", [pillar(1371.5)], ("body",))
    found = compare.builds(car.jobs, first, second)
    assert found.parts_lost == ["hood"]
    assert [(c.what, c.after) for c in found.checks] == [("hood: gap to its neighbours", None)]
    assert "Good checks that went with the lost parts: 1." in found.note
    thin = car.build("fail", [pillar(1290, "fail")], ("body",))
    (one,) = compare.builds(car.jobs, second, thin).checks
    assert one.what == "body: pillar beside the glass, least" and one.after.startswith("Failed")


def test_one_readable_report_is_compared_by_the_words_of_both(car):
    # The generator's name goes on where the cut sentence ends.
    names = "depth of the flange, worst place", "opening-hood is open"
    listed = [check("pass", f"{name} is 20 mm") for name in names]
    raw = {"checks": [{"check": f"door: {name}", "result": "pass"} for name in names]}
    whole = car.build("pass", listed, full={"checks": listed, "details": raw})
    lost = car.build("pass", listed, full=b"no report")
    for pair in ((whole, lost), (lost, whole), (whole, whole)):
        found = compare.builds(car.jobs, *pair)
        assert not found.checks and "only the build after" not in found.note


def bad(value, unit="mm", limit=1.1):
    return {"status": "not_met", "value": value, "unit": unit, "limit": limit, "worse": "higher"}


@pytest.mark.parametrize(
    "before, after, trend",
    [
        ([bad(2.0)], [bad(2.0)], "same"),
        ([bad(2.0)], [bad(2.00001)], "same"),  # As exact as what is shown.
        ([bad(2.0)], [bad(2.5)], "worse"),
        ([bad(2.0)], [bad(1.5)], "better"),
        ([bad(2.0), bad(2.0)], [bad(2.0)], "better"),
        ([bad(2.0)], [bad(1.5), bad(1.2)], "mixed"),  # One more place.
        ([bad(0.5, limit=0.4)] * 20, [bad(0.5001, limit=0.4)], "mixed"),
        ([bad(2.0), bad(9.0, "degrees")], [bad(3.0), bad(5.0, "degrees")], "mixed"),
        ([{"status": "not_met", "reason": "a"}], [{"status": "not_met", "reason": "b"}], "same"),
    ],
)
def test_a_rule_that_neither_build_meets_always_appears(car, before, after, trend):
    first, second = car.build("fail", []), car.build("fail", [])
    car.rules(first, rule("S4", *before))
    car.rules(second, rule("S4", *after), second=1)
    found = compare.builds(car.jobs, first, second)
    (open_rule,) = found.rules_still_not_met
    assert (open_rule.what, open_rule.trend) == ("S4: Rule S4", trend) and not found.rules
    assert (
        f"places: {len(before)}" in open_rule.before and f"places: {len(after)}" in open_rule.after
    )


def test_two_versions_of_a_rule_are_not_compared_by_their_numbers(car):
    first, second = car.build("fail", []), car.build("fail", [])
    new = {"version": 2, "text": "Another text"}
    car.rules(first, rule("S4", bad(2.0)), rule("S5", {"status": "met"}))
    changed = rule("S5", {"status": "not_checked", "reason": "Unseen"}) | new
    car.rules(second, rule("S4", bad(1.5)) | new, changed, second=1)
    found = compare.builds(car.jobs, first, second)
    (open_rule,) = found.rules_still_not_met
    assert (open_rule.what, open_rule.trend) == ("S4: Another text", "not_comparable")
    (one,) = found.rules  # One rule, although its text is another one.
    assert one.before == "met, version 1" and one.after.startswith("not checked, version 2")


def test_a_check_that_fails_in_another_way_is_counted_in_the_note(car):
    first = car.build("fail", [check("fail", "rim is 1 mm")])
    second = car.build("fail", [check("fail", "rim is 3 mm")])
    found = compare.builds(car.jobs, first, second)
    assert found.checks_still_open == [] and len(found.checks) == 1
    assert "failed both times, but not alike, are under checks: 1." in found.note


def unseen(reason="It was planned but is not in the build", **where):
    return {"status": "not_checked", "reason": reason} | where


DRAWING = unseen("Only a drawing can tell", parts=["body"])
LOWER = bad(0.86, limit=0.9) | {"worse": "lower", "parts": ["door"]}


@pytest.mark.parametrize(
    "before, after, trend, why",
    [
        # The part with the worst place is lost: no progress.
        (
            [bad(3.0) | {"parts": ["body"]}, bad(2.0)],
            [unseen(parts=["body"]), bad(2.0)],
            "not_comparable",
            "body",
        ),
        ([bad(2.0)] * 2, [bad(2.0), unseen("Unread", place="seam")], "not_comparable", "seam"),
        ([bad(2.0)], [bad(2.0), unseen("7 more like this")], "not_comparable", "7 more like this"),
        ([bad(2.0)], [bad(3.0), unseen(parts=["body"])], "worse", "body"),
        # Another thing on the same part that nobody could see before does not hide the loss.
        (
            [bad(0.5, limit=0.9) | {"worse": "lower", "parts": ["body"]}, LOWER, DRAWING],
            [unseen(parts=["body"]), LOWER],
            "not_comparable",
            "body",
        ),
        ([bad(3.0) | {"parts": ["body"]}, DRAWING], [DRAWING, bad(2.0)], "not_comparable", "body"),
        ([LOWER, DRAWING], [LOWER, DRAWING], "same", None),
        # What nobody could see before either stands against nothing.
        ([bad(2.0), unseen(parts=["a"])], [bad(1.5), unseen(parts=["a"])], "better", None),
        (
            [bad(2.0), unseen("9 more like this")],
            [bad(1.5), unseen("7 more like this")],
            "better",
            None,
        ),
        # A larger share than before stands against it.
        (
            [bad(2.0), unseen("At 7 of 90 places", parts=["body"])],
            [bad(1.5), unseen("At 80 of 90 places", parts=["body"])],
            "not_comparable",
            "body",
        ),
    ],
)
def test_a_place_that_was_not_looked_at_again_is_no_progress(car, before, after, trend, why):
    first, second = car.build("fail", []), car.build("fail", [])
    car.rules(first, rule("S4", *before))
    car.rules(second, rule("S4", *after), second=1)
    (found,) = compare.builds(car.jobs, first, second).rules_still_not_met
    assert (found.trend, found.why) == (trend, why and f"Not looked at this time: {why}")


def edge(*reasons):
    return [unseen(reason, parts=["body"]) for reason in reasons]


@pytest.mark.parametrize(
    "before, after, more",
    [
        # What a reason says was read is the opposite of what was not.
        (
            edge("Only 3900 of 4000 mm were measured"),
            edge("Only 300 of 4000 mm were measured"),
            True,
        ),
        (
            edge("Only 300 of 4000 mm were measured"),
            edge("Only 3900 of 4000 mm were measured"),
            False,
        ),
        (edge("An unknown fault"), edge(*["An unknown fault"] * 40), True),
        (edge(*["An unknown fault"] * 40), edge("An unknown fault"), False),
        (edge("line-2: 7 of 90 places"), edge("line-2: 80 of 90 places"), True),
        (edge("At 7 of 90 places"), edge("At 7 of 8 places"), True),
        (edge("At 7 of 90 places"), edge("At 14 of 180 places"), False),
        (edge("Not known along 20 mm of it"), edge("Not known along 900 mm of it"), True),
        (edge("3 of its 90 faces are wrong"), edge("60 of its 90 faces are wrong"), True),
        (edge("A bend of radius 30"), edge("A bend of radius 31"), True),  # In doubt.
    ],
)
def test_more_unread_places_than_before_are_no_progress(car, before, after, more):
    first, second = car.build("fail", []), car.build("fail", [])
    car.rules(first, rule("S4", bad(2.0), *before))
    car.rules(second, rule("S4", bad(1.5), *after), second=1)
    (found,) = compare.builds(car.jobs, first, second).rules_still_not_met
    assert found.trend == ("not_comparable" if more else "better")


KNOWN, UNKNOWN = ({"ves": "1", "code": code} for code in ("sha256:1", None))


@pytest.mark.parametrize(
    "by", [(KNOWN, KNOWN | {"code": "sha256:2"}), (None, None), (KNOWN, None), (UNKNOWN, UNKNOWN)]
)
def test_a_check_by_another_version_is_no_change_of_the_car(car, by):
    first, second = car.build("fail", []), car.build("fail", [])
    car.rules(first, rule("S4", bad(2.0)), by=by[0])
    car.rules(second, rule("S4", bad(1.5)), rule("S9", bad(2.0)), second=1, by=by[1])
    found = compare.builds(car.jobs, first, second)
    assert found.checked_alike is False and "Check both again" in found.note
    assert [r.trend for r in found.rules_still_not_met] == ["not_comparable"]
    assert compare.builds(car.jobs, first, first).checked_alike is (by[0] is KNOWN)
