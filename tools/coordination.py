"""Shared development records, never a runtime agent, source lock or Drive-sync daemon."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePosixPath
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
REGISTER = Path("docs/development/register.json")
EVENTS = Path("docs/development/checkpoints")
SHA = re.compile(r"[0-9a-f]{40}")
TASK_STATUSES = {
    "backlog",
    "ready",
    "claimed",
    "in_progress",
    "review_pending",
    "accepted",
    "merged",
    "blocked",
    "paused",
    "superseded",
}


def read_json(path: Path) -> dict:
    if path.stat().st_size > 256 * 1024:
        raise ValueError(f"Record too large: {path.name}")
    return json.loads(path.read_text("utf-8"))


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, encoding="utf-8"
    ).strip()


def git_paths(root: Path, *args: str) -> set[str]:
    """Read NUL-separated names, so unusual filenames arrive unquoted."""
    output = subprocess.check_output(["git", "-C", str(root), *args], text=True, encoding="utf-8")
    # git log separates commits with newlines; leading spaces belong to the filename.
    return {name.strip("\n") for name in output.split("\0")} - {""}


def safe_scope(value: str) -> str:
    if not value or any(character in value for character in "\\:*?[]"):
        raise ValueError(f"Invalid relative scope: {value}")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or str(path) == ".":
        raise ValueError(f"Invalid relative scope: {value}")
    return str(path).rstrip("/").casefold()


def overlap(left: str, right: str) -> bool:
    a, b = safe_scope(left), safe_scope(right)
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def covers(scope: str, path: str) -> bool:
    """Compare a declared scope with a literal repository filename."""
    declared, actual = safe_scope(scope), path.casefold()
    return actual == declared or actual.startswith(declared + "/")


def merge_base(root: Path, base: str) -> str:
    try:
        return git(root, "merge-base", base, "HEAD")
    except subprocess.CalledProcessError as error:
        raise ValueError(f"No common history with base {base}; fetch it first") from error


def task_base(root: Path, task: dict) -> str:
    """Prefer the fetched base branch: it stays right after the base is merged in."""
    if task.get("base_branch"):
        remote = f"refs/remotes/origin/{task['base_branch']}"
        if git(root, "for-each-ref", "--format=%(refname)", remote) == remote:
            return remote
    return task["base_sha"]


def scope_errors(changed: set[str], task: dict, register: dict) -> list[str]:
    tasks = {t["id"]: t for t in register["tasks"]}
    permitted = list(task["permitted_paths"])
    for identifier in task.get("integrates", []):
        permitted += tasks[identifier]["permitted_paths"]
    owners = "|".join(re.escape(i) for i in [task["id"], *task.get("integrates", [])])
    receipt = re.compile(
        re.escape(EVENTS.as_posix()) + rf"/[0-9]{{4}}-[0-9]{{2}}/(?:{owners})-[^/]+\.json"
    )
    # Receipts of the task and those it integrates are in scope; receipt_errors guards content.
    paths = sorted(p for p in changed if not receipt.fullmatch(p))
    errors = []
    protected = [p for p in paths if any(covers(q, p) for q in task.get("protected_paths", []))]
    if protected:
        errors.append(f"Protected paths changed: {protected}")
    unowned = [p for p in paths if not any(covers(q, p) for q in permitted)]
    if unowned:
        errors.append(f"Changes outside the declared task scope: {unowned}")
    return errors


def scope_notes(root: Path, base: str, register: dict) -> list[str]:
    """Report scope edits to tasks the base already registered; reviewers decide on them."""
    source = f"{merge_base(root, base)}:{REGISTER.as_posix()}"
    try:
        earlier = {t["id"]: t for t in json.loads(git(root, "show", source))["tasks"]}
    except subprocess.CalledProcessError:
        return []
    notes = []
    for task in register["tasks"]:
        for field in ("branch", "permitted_paths", "protected_paths", "integrates"):
            before = earlier.get(task["id"], task).get(field)
            if before != task.get(field):
                notes.append(f"{task['id']} {field}: {before} -> {task.get(field)}")
    return notes


def receipt_errors(root: Path, start: str) -> list[str]:
    """Inspect every commit, including merges: a rewrite later undone is still a rewrite."""
    scope = ("--", EVENTS.as_posix())
    options = ("--no-renames", "--diff-filter=DMT", "--name-only", "-z")
    rewritten = git_paths(root, "log", "-m", "--format=", *options, f"{start}..HEAD", *scope)
    rewritten |= git_paths(root, "diff", *options, "HEAD", *scope)
    if rewritten:
        return [
            "Published checkpoint history is append-only; add a correction record: "
            f"{sorted(rewritten)}"
        ]
    return []


def branch_valid(branch: str, register: dict) -> bool:
    pieces = branch.split("/")
    return branch == "main" or (
        len(branch) <= 120
        and len(pieces) == 3
        and pieces[0] in register["contributors"]
        and pieces[1] in register["systems"]
        and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", pieces[2]) is not None
    )


def validate(register: dict, events: list[dict]) -> list[str]:
    errors = []
    if register.get("schema_version") != "ves.development.v1":
        errors.append("Unsupported register version")
    if register.get("cadence") != "after_every_meaningful_action_or_halt_before_next_action":
        errors.append("Logging must happen during work, before the next action")
    milestones = {m["id"]: m for m in register["milestones"]}
    if len(register["milestones"]) != 13 or set(milestones) != {f"M{i:02}" for i in range(13)}:
        errors.append("Register must contain each M00-M12 exactly once")
    for milestone in register["milestones"]:
        if milestone["status"] not in {"not_started", "partial", "ready_for_review", "accepted"}:
            errors.append(f"Unknown milestone status: {milestone['id']}")
        if not milestone.get("remaining") or not milestone.get("next_owner"):
            errors.append(f"Missing gate/next owner: {milestone['id']}")
        if milestone.get("accepted") and not (milestone.get("approval") and milestone["evidence"]):
            errors.append(f"Acceptance needs declared approval and evidence: {milestone['id']}")
        if (milestone.get("integrated") or milestone.get("deployed")) and not milestone.get(
            "accepted"
        ):
            errors.append(f"Integration/deployment cannot precede acceptance: {milestone['id']}")
        for dependency in milestone["dependencies"]:
            if dependency not in milestones:
                errors.append(f"Unknown dependency: {dependency}")
    visited, visiting = set(), set()

    def visit(identifier):
        if identifier in visiting:
            errors.append("Milestone dependency cycle")
            return
        if identifier in visited or identifier not in milestones:
            return
        visiting.add(identifier)
        for dependency in milestones[identifier]["dependencies"]:
            visit(dependency)
        visiting.remove(identifier)
        visited.add(identifier)

    for identifier in milestones:
        visit(identifier)
    tasks = {task["id"]: task for task in register["tasks"]}
    if len(tasks) != len(register["tasks"]):
        errors.append("Duplicate task ID")
    for task in register["tasks"]:
        if task["status"] not in TASK_STATUSES or not branch_valid(task["branch"], register):
            errors.append(f"Invalid task status/branch: {task['id']}")
        if task["branch"].split("/")[0] != task["contributor"]:
            errors.append(f"Branch contributor mismatch: {task['id']}")
        if not all(SHA.fullmatch(task.get(field, "")) for field in ("base_sha", "source_sha")):
            errors.append(f"Full source/base SHA required: {task['id']}")
        if not set(task["milestones"]) <= milestones.keys():
            errors.append(f"Unknown task milestone: {task['id']}")
        if not set(task["dependencies"]) <= tasks.keys():
            errors.append(f"Unknown task dependency: {task['id']}")
        if not set(task.get("integrates", [])) <= tasks.keys():
            errors.append(f"Unknown integrated task: {task['id']}")
        if task.get("base_branch") is not None and not branch_valid(task["base_branch"], register):
            errors.append(f"Invalid base branch: {task['id']}")
        for path in task["permitted_paths"] + task.get("protected_paths", []):
            try:
                safe_scope(path)
            except ValueError as error:
                errors.append(str(error))
        if task["active_claim"] and task["status"] not in {"claimed", "in_progress"}:
            errors.append(f"Inactive task cannot keep an editing claim: {task['id']}")
    for task in tasks.values():
        for binding in task.get("branch_history", []):
            if (
                not branch_valid(binding["branch"], register)
                or binding["branch"].split("/")[0] != binding["contributor"]
                or not SHA.fullmatch(binding.get("source_sha", ""))
                or not binding.get("handoff")
            ):
                errors.append(
                    "Historical branch binding needs contributor, full source and handoff"
                )
    active = [task for task in tasks.values() if task["active_claim"]]
    for index, left in enumerate(active):
        for right in active[index + 1 :]:
            try:
                if any(
                    overlap(a, b) for a in left["permitted_paths"] for b in right["permitted_paths"]
                ):
                    errors.append(f"Overlapping active claims: {left['id']} / {right['id']}")
            except ValueError:
                pass
    identifiers = set()
    for event in events:
        identifier = event.get("checkpoint_id")
        if not identifier or identifier in identifiers:
            errors.append("Missing or duplicate checkpoint ID")
        identifiers.add(identifier)
        task = tasks.get(event.get("task_id"))
        if not task:
            errors.append("Checkpoint refers to unknown task")
            continue
        if event.get("schema_version") != "ves.checkpoint.v1":
            errors.append("Unsupported checkpoint version")
        if event.get("contributor") not in register["contributors"]:
            errors.append("Unknown checkpoint contributor")
        bindings = [
            {"branch": task["branch"], "contributor": task["contributor"]},
            *task.get("branch_history", []),
        ]
        binding = next((b for b in bindings if b["branch"] == event.get("branch")), None)
        if binding is None:
            errors.append("Checkpoint must identify its actual task branch, current or historical")
        if binding is None or event.get("contributor") != binding["contributor"]:
            errors.append("Checkpoint contributor must own its recorded task branch")
        if not SHA.fullmatch(event.get("source_sha", "")):
            errors.append("Checkpoint needs actual full source SHA")
        if not isinstance(event.get("working_tree_clean"), bool):
            errors.append("Checkpoint must disclose dirty state")
        try:
            instant = datetime.fromisoformat(event["timestamp_utc"].replace("Z", "+00:00"))
            if instant.utcoffset() != timedelta(0):
                raise ValueError("Timestamp must be UTC")
            local = date.fromisoformat(event["local_date"])
            if event["week_of_monday"] != (local - timedelta(days=local.weekday())).isoformat():
                raise ValueError("Wrong Monday context")
        except (KeyError, TypeError, ValueError):
            errors.append("Checkpoint needs UTC timestamp, local date and Monday context")
        for field in ("summary", "changed_paths", "tests", "risks", "next_action", "design_refs"):
            if field not in event:
                errors.append(f"Missing checkpoint field: {field}")
        if event.get("status") not in TASK_STATUSES:
            errors.append("Unknown checkpoint task status")
        if event.get("stage") not in {
            "designed",
            "cataloged",
            "implemented",
            "verified",
            "integrated",
            "deployed",
        }:
            errors.append("Unknown evidence stage")
        if event.get("drive_sync") not in {"pending", "verified", "unavailable"}:
            errors.append("Declare live log sync state")
        if event.get("drive_sync") == "verified" and not event.get("readback_revision"):
            errors.append("Verified sync needs a supplied native readback revision")
        for test in event.get("tests", []):
            if test.get("result") not in {"not_run", "pass", "fail", "blocked"}:
                errors.append("Unknown test result")
            if test.get("result") == "pass" and test.get("exit_code") != 0:
                errors.append("Passing test must have exit code zero")
        if event.get("stage") == "verified" and not (
            event.get("evidence") or any(t.get("result") == "pass" for t in event.get("tests", []))
        ):
            errors.append("Verified checkpoint needs declared executed evidence")
    return errors


def load_records(root: Path) -> tuple[dict, list[dict]]:
    register = read_json(root / REGISTER)
    events = []
    for path in sorted((root / EVENTS).glob("*/*.json")):
        record = read_json(path)
        if path.name != f"{record.get('task_id')}-{record.get('checkpoint_id')}.json":
            raise ValueError(f"Checkpoint filename does not match its record: {path.name}")
        events.append(record)
    return register, events


def capture(root: Path, request: dict, register: dict, base: str | None = None) -> Path:
    task = next((t for t in register["tasks"] if t["id"] == request.get("task_id")), None)
    if not task:
        raise ValueError("Unknown task ID")
    branch = git(root, "branch", "--show-current")
    if branch != task["branch"] or not task["active_claim"]:
        raise ValueError("Checkpoint needs the claimed task branch; reconcile live board first")
    start = merge_base(root, base or task_base(root, task))
    names = ("--no-renames", "--name-only", "-z")
    untracked = git_paths(root, "ls-files", "--others", "--exclude-standard", "-z")
    changed = git_paths(root, "diff", *names, "HEAD") | untracked
    since_base = changed | git_paths(root, "diff", *names, start, "HEAD")
    errors = scope_errors(since_base, task, register) + receipt_errors(root, start)
    if errors:
        raise ValueError("; ".join(errors))
    identifier = str(uuid4())
    event = {
        **request,
        "schema_version": "ves.checkpoint.v1",
        "checkpoint_id": identifier,
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "branch": branch,
        "source_sha": git(root, "rev-parse", "HEAD"),
        "base_sha": task["base_sha"],
        "working_tree_clean": not bool(changed),
        "changed_paths": sorted(changed),
        "reporting_timezone": "America/Chicago",
        "drive_sync": "pending",
    }
    local = date.fromisoformat(event["local_date"])
    event["week_of_monday"] = (local - timedelta(days=local.weekday())).isoformat()
    errors = validate(register, [event])
    if errors:
        raise ValueError("; ".join(errors))
    directory = root / EVENTS / local.strftime("%Y-%m")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{task['id']}-{identifier}.json"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(event, indent=2) + "\n")
    return path


def check_diff(root: Path, base: str, register: dict, events: list[dict], branch: str) -> list[str]:
    if not SHA.fullmatch(base):
        raise ValueError("Diff base must be a full Git SHA")
    start = merge_base(root, base)
    names = ("--no-renames", "--name-only", "-z")
    errors = receipt_errors(root, start)
    changed = git_paths(root, "diff", *names, start, "HEAD")
    added = git_paths(
        root, "diff", *names, "--diff-filter=A", start, "HEAD", "--", EVENTS.as_posix()
    )
    owned = next((t for t in register["tasks"] if t["branch"] == branch), None)
    if changed and not owned:
        errors.append("Task branch is not registered")
    elif changed:
        errors += scope_errors(changed, owned, register)
        if not any(
            e["task_id"] == owned["id"] and e["branch"] == branch
            for e in events
            if any(e["checkpoint_id"] in p for p in added)
        ):
            errors.append("Changed task branch needs a new contributor-attributed checkpoint")
    return errors


def report(register: dict) -> str:
    lines = [
        "# Development status snapshot",
        "",
        f"Captured: {register['captured_at_utc']}",
        "Read the live board before claiming work; this snapshot is not a lock.",
        "",
        "Log each meaningful action or halt before continuing. Month names only partition storage.",
        "",
        "| Milestone | Status | Remaining gate |",
        "| --- | --- | --- |",
    ]
    lines.extend(
        f"| {m['id']} {m['title']} | {m['status']} | {m['remaining']} |"
        for m in register["milestones"]
    )
    lines += ["", "## Tasks and branches", ""]
    lines.extend(
        f"- {t['id']}: {t['status']}, `{t['branch']}`, recorded source `{t['source_sha']}`. "
        f"Next: {t['next_action']}"
        for t in register["tasks"]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check")
    check.add_argument("--base", default=os.environ.get("VES_BASE_SHA"))
    checkpoint = sub.add_parser("checkpoint")
    checkpoint.add_argument("--input", type=Path, required=True)
    checkpoint.add_argument("--base", help="branch or commit this task started from")
    status = sub.add_parser("status")
    status.add_argument("--live", action="store_true")
    args = parser.parse_args()
    try:
        register, events = load_records(ROOT)
        if args.command == "checkpoint":
            path = capture(ROOT, read_json(args.input), register, args.base)
            print(
                json.dumps(
                    {
                        "checkpoint": str(path.relative_to(ROOT)),
                        "drive_sync": "pending",
                        "next": "Append live log, guarded-update board, read back, then continue",
                    }
                )
            )
            return 0
        errors = validate(register, events)
        if args.command == "check":
            branch = (
                os.environ.get("GITHUB_HEAD_REF")
                or os.environ.get("GITHUB_REF_NAME")
                or git(ROOT, "branch", "--show-current")
            )
            if not branch_valid(branch, register):
                errors.append("Invalid contributor/system/task branch")
            if args.base:
                errors += check_diff(ROOT, args.base, register, events, branch)
                for note in scope_notes(ROOT, args.base, register):
                    print(f"Review this register scope change: {note}")
        if errors:
            raise ValueError("\n".join(errors))
        print(
            report(register)
            if args.command == "status"
            else f"Coordination records valid: {len(events)} checkpoints"
        )
        if args.command == "status" and args.live:
            if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", register["repository"]):
                raise ValueError("Invalid repository name")
            result = subprocess.check_output(
                [
                    "gh",
                    "api",
                    f"repos/{register['repository']}/branches?per_page=100",
                    "--paginate",
                    "--jq",
                    ".[] | {branch:.name,sha:.commit.sha,protected:.protected}",
                ],
                text=True,
            )
            print("\nLive GitHub branches (observation only; tracker is not mutated):")
            print(result)
        return 0
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
