import copy
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("coordination", ROOT / "tools/coordination.py")
coord = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(coord)


@pytest.fixture
def register():
    value = json.loads((ROOT / "docs/development/register.json").read_text("utf-8"))
    # Isolate synthetic writers from any live claims in this checkout.
    for existing in value["tasks"]:
        existing["active_claim"] = False
    task = next(t for t in value["tasks"] if t["id"] == "VES-0002")
    task.update(status="in_progress", active_claim=True)
    return value


def event(register):
    task = next(t for t in register["tasks"] if t["id"] == "VES-0002")
    return {
        "schema_version": "ves.checkpoint.v1",
        "checkpoint_id": "synthetic-test-event",
        "task_id": task["id"],
        "contributor": task["contributor"],
        "branch": task["branch"],
        "source_sha": task["source_sha"],
        "timestamp_utc": "2026-12-12T01:00:00+00:00",
        "local_date": "2026-12-11",
        "week_of_monday": "2026-12-07",
        "working_tree_clean": False,
        "changed_paths": ["docs/example.md"],
        "status": "in_progress",
        "stage": "implemented",
        "summary": ["Synthetic fixture only"],
        "design_refs": ["P17.1"],
        "tests": [],
        "risks": [],
        "next_action": "Review fixture",
        "drive_sync": "pending",
    }


def test_all_milestones_and_immediate_cadence(register):
    assert coord.validate(register, [event(register)]) == []
    assert len(register["milestones"]) == 13
    register["cadence"] = "monthly"
    assert any("during work" in e for e in coord.validate(register, []))


def test_missing_milestone_and_dependency_cycle(register):
    missing = copy.deepcopy(register)
    missing["milestones"].pop()
    assert any("M00-M12" in e for e in coord.validate(missing, []))
    register["milestones"][0]["dependencies"] = ["M01"]
    assert any("cycle" in e for e in coord.validate(register, []))


def test_declared_acceptance_requires_approval_and_evidence(register):
    register["milestones"][0]["accepted"] = True
    register["milestones"][0]["evidence"] = []
    assert any("Acceptance needs" in e for e in coord.validate(register, []))


def test_parallel_claim_overlap_is_rejected(register):
    other = copy.deepcopy(register["tasks"][0])
    other.update(
        id="fixture-parallel-claim",
        contributor="claude",
        branch="claude/tooling/review-fixture",
        status="in_progress",
        active_claim=True,
        permitted_paths=["docs/runbooks/"],
    )
    register["tasks"].append(other)
    assert any("Overlapping active claims" in e for e in coord.validate(register, []))
    other["permitted_paths"] = ["src/independent-fixture/"]
    assert coord.validate(register, []) == []


@pytest.mark.parametrize(
    "branch,valid",
    [
        ("codex/tooling/logging", True),
        ("claude/cad/wheel-proof", True),
        ("main", True),
        ("codex/tooling", False),
        ("codex/unknown/foo", False),
        ("codex/tooling/BadName", False),
    ],
)
def test_branch_vocabulary(register, branch, valid):
    assert coord.branch_valid(branch, register) is valid


def test_unknown_actor_wrong_branch_and_false_pass(register):
    record = event(register)
    record.update(contributor="claude", branch="claude/tooling/other")
    record["tests"] = [{"command": "synthetic", "result": "pass", "exit_code": 1}]
    errors = coord.validate(register, [record])
    assert any("actual task branch" in e for e in errors)
    assert any("contributor must own" in e for e in errors)
    assert any("exit code zero" in e for e in errors)


def test_sync_and_timestamp_evidence_are_explicit(register):
    record = event(register)
    record.update(drive_sync="verified", week_of_monday="2026-12-06", stage="verified")
    errors = coord.validate(register, [record])
    assert any("readback revision" in e for e in errors)
    assert any("Monday context" in e for e in errors)
    assert any("executed evidence" in e for e in errors)


def make_repo(tmp_path, register):
    branch = next(t["branch"] for t in register["tasks"] if t["id"] == "VES-0002")
    subprocess.run(["git", "init", "-b", branch, str(tmp_path)], check=True, capture_output=True)
    for key, value in [("user.name", "Synthetic test"), ("user.email", "fixture@example.invalid")]:
        subprocess.run(["git", "-C", str(tmp_path), "config", key, value], check=True)
    (tmp_path / "seed.txt").write_text("synthetic fixture\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "seed.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-m", "Synthetic baseline"],
        check=True,
        capture_output=True,
    )


def test_checkpoint_captures_actual_source_and_preserves_prior_receipt(tmp_path, register):
    make_repo(tmp_path, register)
    request = event(register)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/change.md").write_text("changed\n", encoding="utf-8")
    first = coord.capture(tmp_path, request, register)
    original = first.read_bytes()
    record = json.loads(original)
    assert record["source_sha"] == coord.git(tmp_path, "rev-parse", "HEAD")
    assert not record["working_tree_clean"] and "docs/change.md" in record["changed_paths"]
    assert record["drive_sync"] == "pending"
    second = coord.capture(tmp_path, request, register)
    assert first != second and first.read_bytes() == original
    assert coord.validate(register, [record, json.loads(second.read_text("utf-8"))]) == []


def test_wrong_branch_and_protected_edits_rejected(tmp_path, register):
    make_repo(tmp_path, register)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/changed.py").write_text("# synthetic\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Protected"):
        coord.capture(tmp_path, event(register), register)
    subprocess.run(
        ["git", "-C", str(tmp_path), "switch", "-c", "claude/tooling/fixture"],
        check=True,
        capture_output=True,
    )
    with pytest.raises(ValueError, match="claimed task branch"):
        coord.capture(tmp_path, event(register), register)


def test_checkpoint_required_and_history_cannot_be_rewritten(tmp_path, register):
    make_repo(tmp_path, register)
    base = coord.git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/change.md").write_text("changed\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "docs"], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-m", "Synthetic change"],
        check=True,
        capture_output=True,
    )
    branch = coord.git(tmp_path, "branch", "--show-current")
    assert any("needs a new" in e for e in coord.check_diff(tmp_path, base, register, [], branch))
    path = coord.capture(tmp_path, event(register), register)
    subprocess.run(["git", "-C", str(tmp_path), "add", str(coord.EVENTS)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-m", "Synthetic checkpoint"],
        check=True,
        capture_output=True,
    )
    checkpoint_base = coord.git(tmp_path, "rev-parse", "HEAD")
    record = json.loads(path.read_text("utf-8"))
    assert coord.check_diff(tmp_path, base, register, [record], branch) == []
    path.write_text("{}\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", str(coord.EVENTS)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-m", "Synthetic invalid rewrite"],
        check=True,
        capture_output=True,
    )
    assert any(
        "append-only" in e
        for e in coord.check_diff(tmp_path, checkpoint_base, register, [record], branch)
    )


def test_handoff_preserves_previous_contributor_history(register):
    # Synthetic task transfer; no actual Claude session or acceptance is asserted.
    earlier = event(register)
    task = next(t for t in register["tasks"] if t["id"] == "VES-0002")
    prior = {
        "branch": task["branch"],
        "contributor": task["contributor"],
        "source_sha": task["source_sha"],
        "handoff": "synthetic/outgoing-fixture.json",
    }
    task.update(contributor="claude", branch="claude/tooling/ves-0002-handoff-fixture")
    assert any("actual task branch" in e for e in coord.validate(register, [earlier]))
    task["branch_history"] = [prior]
    incoming = event(register)
    incoming["checkpoint_id"] = "synthetic-incoming-checkpoint"
    assert coord.validate(register, [earlier, incoming]) == []
