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
    task = next(t for t in register["tasks"] if t["id"] == "VES-0002")
    branch = task["branch"]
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
    task["base_sha"] = coord.git(tmp_path, "rev-parse", "HEAD")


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


# Regression tests for the VES-0005 review of the path and history guards.


def run(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def commit(root, message="Synthetic commit"):
    run(root, "add", "-A")
    run(root, "commit", "-m", message)


def write(root, path, text="synthetic\n"):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path, register):
    """A task branch with a protected file already present at its base."""
    make_repo(tmp_path, register)
    write(tmp_path, "uv.lock")
    commit(tmp_path)
    branch = coord.git(tmp_path, "branch", "--show-current")
    base = coord.git(tmp_path, "rev-parse", "HEAD")

    def check(against=base, name=branch):
        events = [json.loads(p.read_text("utf-8")) for p in tmp_path.glob(f"{coord.EVENTS}/*/*")]
        return coord.check_diff(tmp_path, against, register, events, name)

    def capture():
        return coord.capture(tmp_path, event(register), register, base)

    return tmp_path, base, check, capture


@pytest.mark.parametrize(
    ("path", "reason"), [("uv.lock", "Protected"), ("apps/unowned.txt", "outside")]
)
def test_committed_scope_violation_is_caught(repo, path, reason):
    root, _, check, capture = repo
    write(root, path, "changed\n")
    commit(root)
    with pytest.raises(ValueError, match=reason):
        capture()
    assert any(reason in e for e in check())


@pytest.mark.parametrize("committed", [False, True])
def test_rename_cannot_hide_protected_deletion(repo, committed):
    root, _, check, capture = repo
    (root / "docs").mkdir()
    run(root, "mv", "uv.lock", "docs/uv.lock")
    if committed:
        commit(root)
        assert any("Protected" in e for e in check())
    with pytest.raises(ValueError, match="Protected"):
        capture()


def test_uncommitted_receipt_does_not_block_narrow_task(repo, register):
    task = next(t for t in register["tasks"] if t["id"] == "VES-0002")
    task["permitted_paths"] = ["docs/reviews/"]
    _, _, _, capture = repo
    assert capture() != capture()


def test_changed_receipt_blocks_next_checkpoint(repo):
    root, _, _, capture = repo
    receipt = capture()
    commit(root)
    receipt.write_text(receipt.read_text("utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="append-only"):
        capture()


@pytest.mark.parametrize("restore", [False, True])
def test_receipt_rewritten_inside_its_own_pr(repo, restore):
    root, _, check, capture = repo
    receipt = capture()
    commit(root)
    assert check() == []
    original = receipt.read_text("utf-8")
    receipt.write_text(original + "\n", encoding="utf-8")
    commit(root)
    if restore:
        receipt.write_text(original, encoding="utf-8")
        commit(root)
    assert any("append-only" in e for e in check())


def test_receipt_rewritten_by_a_merge_commit(repo):
    root, base, check, capture = repo
    receipt = capture()
    commit(root)
    branch = coord.git(root, "branch", "--show-current")
    run(root, "switch", "-c", "claude/tooling/side", base)
    write(root, "docs/side.md")
    commit(root)
    run(root, "switch", branch)
    run(root, "merge", "--no-ff", "--no-commit", "claude/tooling/side")
    receipt.write_text(receipt.read_text("utf-8") + "\n", encoding="utf-8")
    commit(root)
    assert any("append-only" in e for e in check())


def test_base_that_moved_on_is_not_a_rewrite(repo):
    root, base, check, capture = repo
    capture()
    commit(root)
    branch = coord.git(root, "branch", "--show-current")
    run(root, "switch", "-c", "claude/tooling/base", base)
    write(root, f"{coord.EVENTS}/2026-12/VES-0001-other.json", "{}\n")
    write(root, "uv.lock", "updated by the base\n")
    commit(root)
    moved = coord.git(root, "rev-parse", "HEAD")
    run(root, "switch", branch)
    assert check(moved) == []


def test_pull_request_named_main_is_still_checked(repo):
    root, _, check, _ = repo
    write(root, "docs/change.md")
    commit(root)
    assert any("not registered" in e for e in check(name="main"))


@pytest.mark.parametrize("name", ["[id].md", "caf\u00e9.md", "two words.md"])
def test_unusual_filenames_are_compared_literally(repo, name):
    root, _, check, capture = repo
    write(root, f"docs/{name}")
    assert f"docs/{name}" in json.loads(capture().read_text("utf-8"))["changed_paths"]
    commit(root)
    assert check() == []


def test_integration_task_covers_the_tasks_it_integrates(repo, register):
    root, _, check, capture = repo
    write(root, "apps/desktop/index.html")
    with pytest.raises(ValueError, match="outside"):
        capture()
    task = next(t for t in register["tasks"] if t["id"] == "VES-0002")
    task.update(integrates=["VES-0009"], permitted_paths=["docs/reviews/"])
    merged = json.loads(capture().read_text("utf-8"))
    merged.update(task_id="VES-0009", checkpoint_id="merged-receipt")
    write(root, f"{coord.EVENTS}/2026-12/VES-0009-merged-receipt.json", json.dumps(merged))
    capture()
    commit(root)
    assert check() == []
    write(root, f"{coord.EVENTS}/2026-12/VES-0008-other.json", json.dumps(merged))
    with pytest.raises(ValueError, match="outside"):
        capture()
    task["integrates"] = ["VES-9999"]
    assert any("Unknown integrated task" in e for e in coord.validate(register, []))


def test_base_branch_survives_merging_a_newer_base(repo, register):
    root, base, _, _ = repo
    task = next(t for t in register["tasks"] if t["id"] == "VES-0002")
    task["base_branch"] = "claude/tooling/base"
    branch = coord.git(root, "branch", "--show-current")
    run(root, "switch", "-c", "claude/tooling/base", base)
    write(root, "uv.lock", "updated by the base\n")
    commit(root)
    run(root, "update-ref", "refs/remotes/origin/claude/tooling/base", "HEAD")
    run(root, "switch", branch)
    write(root, "docs/change.md")
    commit(root)
    run(root, "merge", "--no-edit", "claude/tooling/base")
    assert coord.capture(root, event(register), register).exists()
    with pytest.raises(ValueError, match="Protected"):
        coord.capture(root, event(register), register, base)


def test_missing_base_fails_closed(repo, register):
    root, _, _, _ = repo
    with pytest.raises(ValueError, match="fetch it first"):
        coord.capture(root, event(register), register, "f" * 40)


def test_receipt_filename_must_match_its_record(repo, register):
    root, _, _, capture = repo
    write(root, coord.REGISTER, json.dumps(register))
    receipt = capture()
    assert len(coord.load_records(root)[1]) == 1
    receipt.rename(receipt.with_name("VES-0005-forged.json"))
    with pytest.raises(ValueError, match="filename"):
        coord.load_records(root)


def test_leading_space_does_not_borrow_a_permitted_path(repo):
    root, _, check, capture = repo
    write(root, " docs/change.md")
    with pytest.raises(ValueError, match="outside"):
        capture()
    commit(root)
    assert any("outside" in e for e in check())


def test_null_base_branch_falls_back_to_base_sha(repo, register):
    root, base, _, _ = repo
    task = next(t for t in register["tasks"] if t["id"] == "VES-0002")
    task.update(base_branch=None, base_sha=base)
    assert coord.validate(register, []) == []
    assert coord.capture(root, event(register), register).exists()


def test_scope_changes_from_the_base_register_are_reported(repo, register):
    root, _, _, _ = repo
    write(root, coord.REGISTER, json.dumps(register))
    commit(root)
    base = coord.git(root, "rev-parse", "HEAD")
    assert coord.scope_notes(root, base, register) == []
    task = next(t for t in register["tasks"] if t["id"] == "VES-0002")
    task["permitted_paths"].append("apps/")
    task["protected_paths"].remove("uv.lock")
    notes = coord.scope_notes(root, base, register)
    assert len(notes) == 2 and "apps/" in notes[0] and "uv.lock" in notes[1]
