"""JSON CLI for local operators. Generated outputs belong below ignored Build/."""

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError

from ves import rule_job
from ves.backup import create_backup, restore_backup, verify_backup
from ves.capabilities import capabilities, installed_version
from ves.concern_store import ConcernStore
from ves.contracts import (
    MAX_REQUEST_BYTES,
    Command,
    CreateProject,
    JobRequest,
    ProposeRule,
    SetSettings,
    contract_schema,
)
from ves.drawings import DrawingService
from ves.jobs import JobRunner, JobService
from ves.rule_store import RuleStore
from ves.service import DomainError, ProjectService, default_folder, folder_note, user_folder
from ves.vehicle_job import vehicle_check

# Verbs that open no store, or name their own files.
WITHOUT_STORE = ("doctor", "capabilities", "schema", "cad-smoke", "verify-backup", "restore")


def choose_folder(args):
    """Fill in the project folder. Standard output carries only results, so notes go to stderr."""
    if args.verb in WITHOUT_STORE:
        return
    if args.data_dir is None:
        args.data_dir = default_folder()
        if note := folder_note(args.data_dir):
            print(f"VES note: {note}", file=sys.stderr, flush=True)
    if args.verb == "serve":
        print(f"VES projects: {args.data_dir.resolve()}", file=sys.stderr, flush=True)


def delete_all_kept_files(jobs: JobService, confirmed: bool) -> dict:
    kept = jobs.all_kept_files()
    if kept and not confirmed:
        found = f"{len(kept)} jobs keep {sum(job.size_bytes for job in kept)} bytes"
        raise DomainError("not_confirmed", f"{found}. Repeat with --yes to delete all of them")
    result = {"deleted_jobs": 0, "delete_pending": [], "failed": []}
    for job in kept:
        try:
            if jobs.delete_kept_files(job.job_id, "command_line").delete_pending:
                result["delete_pending"].append(str(job.job_id))
            else:
                result["deleted_jobs"] += 1
        except DomainError as error:  # The other jobs must still get their turn.
            result["failed"].append({"job_id": str(job.job_id), **error.as_dict()})
    return result


def main() -> int:
    parser = argparse.ArgumentParser(prog="ves")
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="project folder; otherwise VES_DATA_DIR, or the folder of the desktop window",
    )
    sub = parser.add_subparsers(dest="verb", required=True)
    sub.add_parser("doctor")
    sub.add_parser("capabilities")
    sub.add_parser("schema")
    create = sub.add_parser("create-project")
    create.add_argument("--name", required=True)
    create.add_argument("--key", required=True)
    projects = sub.add_parser("list-projects", help="ordered by ID")
    projects.add_argument("--limit", type=int, default=100)
    projects.add_argument("--after", type=UUID, help="last project ID of the previous page")
    revisions = sub.add_parser("list-revisions", help="newest first")
    revisions.add_argument("project_id", type=UUID)
    revisions.add_argument("--limit", type=int, default=100)
    revisions.add_argument("--before", type=int, help="last revision of the previous page")
    show = sub.add_parser("get-project")
    show.add_argument("project_id", type=UUID)
    show.add_argument("--revision", type=int)
    inspect = sub.add_parser("inspect")
    inspect.add_argument("project_id", type=UUID)
    inspect.add_argument("--revision", type=int)
    command = sub.add_parser("command")
    command.add_argument("file", type=Path)
    graph = sub.add_parser("graph-status")
    graph.add_argument("project_id", type=UUID)
    graph.add_argument("--revision", type=int)
    vehicle = sub.add_parser("vehicle-check", help="what a vehicle build would lack or assume")
    vehicle.add_argument("project_id", type=UUID)
    vehicle.add_argument("--revision", type=int)
    vehicle.add_argument("--plan", action="store_true", help="find more; takes seconds")
    submit = sub.add_parser("submit-job", help="queue a job from a JSON file")
    submit.add_argument("file", type=Path)
    for verb in ("get-job", "cancel-job", "concerns"):
        sub.add_parser(verb).add_argument("job_id", type=UUID)
    listing = sub.add_parser("list-jobs")
    listing.add_argument("project_id", type=UUID)
    listing.add_argument("--limit", type=int, default=100)
    sub.add_parser("kept-files", help="files that failed attempts of ended jobs left")
    unkeep = sub.add_parser("delete-kept-files", help="delete them; the jobs stay in the history")
    which = unkeep.add_mutually_exclusive_group(required=True)
    which.add_argument("--job-id", type=UUID)
    which.add_argument("--all", action="store_true", help="of all jobs; needs --yes")
    unkeep.add_argument("--yes", action="store_true", help="confirm --all")
    sub.add_parser("build-rules", help="how vehicles are built: public and own rules")
    propose = sub.add_parser("propose-build-rule", help="from a JSON file; a person confirms it")
    propose.add_argument("file", type=Path)
    found = sub.add_parser("rule-report", help="what a build-rules-check job found")
    found.add_argument("job_id", type=UUID)
    found.add_argument("--rule", help="list the findings of this rule")
    listing = sub.add_parser("deviations", help="what was accepted although it breaks a rule")
    listing.add_argument("project_id", type=UUID)
    done = sub.add_parser("activity", help="pictures that an AI client read, and deletions")
    done.add_argument("--project-id", type=UUID)
    done.add_argument("--limit", type=int, default=100)
    done.add_argument("--deletions", action="store_true", help="leave out what was only read")
    sub.add_parser("storage", help="disk space by use, for all projects")
    settings = sub.add_parser("settings", help="show the settings, or change one")
    settings.add_argument(
        "--keep-drawings",
        choices=("on_load", "on_request"),
        help="keep a drawing as soon as it is loaded, or only when asked to",
    )
    sub.add_parser("drawings", help="kept drawings").add_argument("project_id", type=UUID)
    drop = sub.add_parser("delete-drawing", help="delete one kept drawing for good")
    drop.add_argument("project_id", type=UUID)
    drop.add_argument("sha256", help="with its prefix sha256:")
    drop.add_argument("--in-use", action="store_true", help="even if a view or outline names it")
    unused = sub.add_parser("delete-unused-drawings", help="of all projects, or of one")
    unused.add_argument("--project-id", type=UUID)
    sub.add_parser("run-jobs", help="run queued jobs in this process until none are left")
    backup = sub.add_parser("backup", help="save the whole store to one new file while VES runs")
    backup.add_argument("backup", type=Path)
    backup.add_argument(
        "--without-drawings", action="store_true", help="leave the kept drawings out"
    )
    verify = sub.add_parser("verify-backup", help="read a whole backup and check it")
    verify.add_argument("backup", type=Path)
    restore = sub.add_parser("restore", help="check a backup, then restore it to a new folder")
    restore.add_argument("backup", type=Path)
    restore.add_argument("new_data_dir", type=Path)
    for damaged in (backup, restore):
        damaged.add_argument(
            "--allow-damaged", action="store_true", help="continue without the items that are lost"
        )
    sub.add_parser("mcp")
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    cad = sub.add_parser("cad-smoke")
    cad.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        choose_folder(args)
        if args.verb == "doctor":
            result = {
                "python": platform.python_version(),
                "os": platform.platform(),
                "packages": {
                    p: installed_version(p)
                    for p in (
                        "fastapi",
                        "pydantic",
                        "mcp",
                        "build123d",
                        "cadquery-ocp-novtk",
                        "cadquery-ocp",
                    )
                },
                "capabilities": capabilities(),
                "cad_smoke_executed": False,
            }
        elif args.verb == "capabilities":
            result = capabilities()
        elif args.verb == "schema":
            result = contract_schema()
        elif args.verb == "cad-smoke":
            output = args.output.resolve()
            build = (Path.cwd() / "Build").resolve()
            if build not in output.parents:
                raise DomainError(
                    "output_path", "CAD smoke output must be a new directory below Build/"
                )
            if not installed_version("build123d"):
                raise DomainError("adapter_unavailable", "Install with uv sync --extra cad", 503)
            completed = subprocess.run(
                [sys.executable, "-m", "ves.cad_worker", "--output", str(output)],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if completed.returncode:
                raise DomainError("cad_smoke_failed", completed.stderr[-4000:], 503)
            result = json.loads(completed.stdout.strip().splitlines()[-1])
        elif args.verb == "backup":
            result = create_backup(
                args.data_dir, args.backup, args.allow_damaged, args.without_drawings
            )
        elif args.verb == "verify-backup":
            result = verify_backup(args.backup)
        elif args.verb == "restore":
            if args.new_data_dir.resolve() == user_folder().resolve():
                args.new_data_dir.parent.mkdir(parents=True, exist_ok=True)
            result = restore_backup(args.backup, args.new_data_dir, args.allow_damaged)
        elif args.verb == "mcp":
            from ves.mcp import create_server

            create_server(args.data_dir).run(transport="stdio")
            return 0
        elif args.verb == "serve":
            import uvicorn

            from ves.api import create_app

            uvicorn.run(create_app(args.data_dir), host="127.0.0.1", port=args.port)
            return 0
        else:
            service = ProjectService(args.data_dir)
            jobs, drawings = JobService(service), DrawingService(service)
            rules = RuleStore(service, "cli")
            if args.verb == "create-project":
                model = service.create_project(CreateProject(name=args.name, creation_key=args.key))
            elif args.verb == "list-projects":
                model = None
                found = service.list_projects(args.limit, args.after)
                result = {"projects": [p.model_dump(mode="json") for p in found]}
            elif args.verb == "list-revisions":
                model = None
                found = service.list_revisions(args.project_id, args.limit, args.before)
                result = {"revisions": [r.model_dump(mode="json") for r in found]}
            elif args.verb == "get-project":
                model = service.get_project(args.project_id, args.revision)
            elif args.verb == "inspect":
                model = None
                findings = service.inspect(args.project_id, args.revision)
                result = {"findings": [f.model_dump(mode="json") for f in findings]}
            elif args.verb == "graph-status":
                model = service.graph_status(args.project_id, args.revision)
            elif args.verb == "vehicle-check":
                model = vehicle_check(service, args.project_id, args.revision, args.plan)
            elif args.verb == "get-job":
                model = jobs.get(args.job_id)
            elif args.verb == "concerns":
                model = ConcernStore(jobs).all(args.job_id)
            elif args.verb == "cancel-job":
                model = jobs.cancel(args.job_id)
            elif args.verb == "list-jobs":
                model = None
                found = jobs.list(args.project_id, args.limit)
                result = {"jobs": [j.model_dump(mode="json") for j in found]}
            elif args.verb == "kept-files":
                model = jobs.kept_files()
            elif args.verb == "delete-kept-files" and args.job_id:
                model = jobs.delete_kept_files(args.job_id, "command_line")
            elif args.verb == "delete-kept-files":
                model, result = None, delete_all_kept_files(jobs, args.yes)
            elif args.verb == "build-rules":
                model = rules.rules()
            elif args.verb == "rule-report" and args.rule:
                model = rule_job.findings(jobs, args.job_id, args.rule, 1000)
            elif args.verb == "rule-report":
                model = rule_job.overview(jobs, args.job_id)
            elif args.verb == "deviations":
                model = rules.deviations(args.project_id)
            elif args.verb == "activity":
                model = service.activity(args.project_id, args.limit, args.deletions)
            elif args.verb == "storage":
                model = drawings.storage(jobs)
            elif args.verb == "settings":
                model = drawings.settings()
                if args.keep_drawings:
                    change = {"keep_drawings": args.keep_drawings}
                    change = SetSettings(**change, expected_version=model.version)
                    model = drawings.change_settings(change)
            elif args.verb == "drawings":
                model = drawings.shared(args.project_id)
            elif args.verb == "delete-drawing":
                model = drawings.delete(args.project_id, args.sha256, args.in_use, "command_line")
            elif args.verb == "delete-unused-drawings":
                model = drawings.delete_unused(args.project_id, "command_line")
            elif args.verb == "run-jobs":
                JobRunner(service).run_until_idle()
                model, result = None, {"status": "idle"}
            else:
                if args.file.stat().st_size > MAX_REQUEST_BYTES:
                    raise DomainError("command_limit", "Command file exceeds 4 MiB")
                text = args.file.read_text("utf-8")
                if args.verb == "submit-job":
                    model = jobs.submit(JobRequest.model_validate_json(text))
                elif args.verb == "propose-build-rule":
                    model = rules.propose("ai", ProposeRule.model_validate_json(text))
                else:
                    model = service.submit(Command.model_validate_json(text))
            if model is not None:
                result = model.model_dump(mode="json")
        print(json.dumps(result, indent=2, allow_nan=False))
        # A script must not mistake a backup with lost items for a complete one.
        lost = args.verb == "verify-backup" and result["status"] == "damaged"
        return int(lost or args.verb == "delete-kept-files" and bool(result.get("failed")))
    except (DomainError, ValidationError, ValueError, OSError, subprocess.TimeoutExpired) as error:
        detail = (
            error.as_dict()
            if isinstance(error, DomainError)
            else {"code": type(error).__name__, "message": str(error)}
        )
        print(json.dumps({"error": detail}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
