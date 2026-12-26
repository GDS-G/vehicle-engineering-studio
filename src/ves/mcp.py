"""Trusted local stdio only. The client inherits the current OS user's project access."""

import json
from contextlib import asynccontextmanager, suppress
from io import BytesIO
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from mcp.server.fastmcp import FastMCP, Image
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import TextContent
from pydantic import ValidationError

from ves import compare, rule_job
from ves.assembly import Finding
from ves.buildrules.rules import Rule, takes_place
from ves.capabilities import capabilities
from ves.concern_store import ConcernStore
from ves.contracts import (
    OPERATIONS,
    AddConcern,
    AddedConcern,
    BuildRules,
    Command,
    Contract,
    CreateProject,
    Deviations,
    DrawingsDeleted,
    GraphStatus,
    Job,
    JobRequest,
    KeepDrawings,
    KeptFilesCleared,
    KeptFilesList,
    ProjectSummary,
    ProposeRule,
    RevisionSummary,
    RuleEntry,
    RuleFindings,
    SetSettings,
    Settings,
    SharedDrawings,
    Snapshot,
    Storage,
    VehicleCheck,
    VehicleConcerns,
    VehicleItem,
)
from ves.drawings import DrawingService
from ves.jobs import JobRunner, JobService
from ves.rule_store import RuleStore
from ves.service import DomainError, ProjectService, default_folder, validation_reasons
from ves.vehicle_job import vehicle_check

LONG_PARAMS = 5000  # Characters of a parameter schema that is listed only when asked for.
INSTRUCTIONS = """\
Vehicle Engineering Studio builds a draft car from outlines that are traced on drawings. The way:
1. list_build_rules: how vehicles are built here. Read it first.
2. create_project. Then the person loads the drawings in the studio window and shares them with AI
   clients; you cannot do either. list_drawings and get_drawing show them.
3. submit_command set_vehicle_spec with the dimensions, then define_outline for each line. Ask the
   person what no drawing shows, such as unibody or ladder frame. Leave unknown what is unknown.
4. check_vehicle with plan=true. Tell the person what is missing or assumed.
5. submit_job vehicle-build, which takes minutes. Poll get_job.
6. submit_job build-rules-check with the ID of that build. Read get_rule_report and list_concerns,
   and look at the car with get_build_picture. get_job with whole=true lists what the
   build assumed. Tell the person.
Frame: X forward, Y left, Z up, in mm. The origin is on the ground, on the centre line, midway
between the axles.
A job that succeeded has only run to its end. Whether the car is right stands in report.result, in
report.parts (a part with built=false is missing) and in the rule report. Say what failed, what is
missing and what nobody checked. A person decides; nothing here approves a vehicle."""


def reasons(error: ValidationError, arguments: dict) -> str:
    """Only what is wrong with the chosen operation, not with every other one."""
    command = arguments.get("command")
    if isinstance(command, str):  # FastMCP takes JSON text too.
        with suppress(ValueError):
            command = json.loads(command)
    if not isinstance(command, dict) or not (
        others := [e for e in error.errors() if "args" in e["loc"]]
    ):
        return validation_reasons(error)
    others = [e for e in error.errors() if e not in others]
    said = []
    if others:
        said.append(validation_reasons(ValidationError.from_exception_data(error.title, others)))
    operation = command.get("operation")
    if isinstance(operation, str) and operation in OPERATIONS:
        try:
            OPERATIONS[operation][0].model_validate(command.get("args"))
        except ValidationError as own:
            said.append("args: " + validation_reasons(own))
    return "; ".join(said) or validation_reasons(error)


class Server(FastMCP):
    async def call_tool(self, name: str, arguments: dict[str, Any]):
        try:
            done = await super().call_tool(name, arguments)
        except ToolError as error:
            if not isinstance(error.__cause__, ValidationError):
                raise
            if not error.__cause__.title.endswith("Arguments"):  # Not about this request.
                message = "What is stored cannot be read. It is damaged or from a newer VES"
                raise ToolError(f"{name}: {message}. Tell the person") from error
            raise ToolError(f"{name}: {reasons(error.__cause__, arguments)}"[:4000]) from error
        # An empty list has no text of its own. A client that reads only text would see nothing.
        if isinstance(done, tuple) and not done[0]:
            return [TextContent(type="text", text="[]")], done[1]
        return done


class Saved(Contract):
    """A CommandResult without the design, which grows with every outline."""

    status: Literal["applied", "dry_run"]
    project_id: UUID
    new_revision: int
    replayed: bool
    approval_required: bool


class Lacking(Contract):
    """A VehicleCheck that says each thing once.

    missing has everything that is not there or that the build would leave out. Its sentences say
    what follows. Only buildable says whether a build can start. complete is false for the quick
    answer, and says nothing about the design.
    """

    revision: int
    buildable: bool
    complete: bool
    unsuitable_folder: str | None
    missing: list[VehicleItem]
    assumptions: list[VehicleItem]
    conflicts: list[VehicleItem]


def lacking(check: VehicleCheck) -> Lacking:
    said = {name: getattr(check, name) for name in Lacking.model_fields}
    said["missing"] = [*check.missing, *(i for i in check.left_out if i not in check.missing)]
    return Lacking(**said)


class ListedRule(RuleEntry):
    """A RuleEntry. counts_instead says for which parts other rules count instead of this one."""

    counts_instead: str | None = None


class ListedRules(Contract):
    rules: list[ListedRule]
    unreadable: list[str]


def told(listed: BuildRules) -> ListedRules:
    """A public rule stays active where another one replaces it. Its own entry does not say so."""
    found = []
    for entry in listed.rules:
        words, rest = [], True
        for other in (e.rule for e in listed.rules):
            if takes_place(other, entry.rule):
                parts = f"the parts {', '.join(other.parts)}" if other.parts else "all parts"
                only = f" of the vehicle {other.vehicle} only" if other.vehicle else ""
                words.append(f"{other.rule_id} for {parts}{only}")
                rest = rest and bool(other.parts or other.vehicle)
        text = "; ".join(words) or None
        if text and rest:
            text += ". For everything else this rule counts"
        found.append(ListedRule(**entry.model_dump(), counts_instead=text))
    return ListedRules(rules=found, unreadable=listed.unreadable)


class Proposed(Contract):
    """same_kind names the other rules that check the same thing on the same kinds of part."""

    rule: Rule
    same_kind: list[Rule]


def proposed(rule: Rule, listed: BuildRules) -> Proposed:
    others = [e.rule for e in listed.rules if e.rule.rule_id != rule.rule_id]
    same = [
        r
        for r in others
        if rule.check and r.check and r.check.kind == rule.check.kind
        if not (rule.parts and r.parts) or set(rule.parts) & set(r.parts)
    ]
    return Proposed(rule=rule, same_kind=same)


def asked(model, **fields):
    """A request that a tool puts together. What is wrong with it is not wrong in the store."""
    try:
        return model(**fields)
    except ValidationError as error:
        raise DomainError("invalid_request", validation_reasons(error)) from error


def brief(job: Job) -> Job:
    """Without what a vehicle build found in order or assumed. It says how much that is."""
    if job.job_type != "vehicle-build" or not job.report:
        return job
    report, hidden = dict(job.report), {}
    checks, assumptions = report.get("checks"), report.get("assumptions")
    if isinstance(checks, list):
        report["checks"] = [
            c for c in checks if not isinstance(c, dict) or c.get("result") != "pass"
        ]
        hidden["passed_checks"] = len(checks) - len(report["checks"])
    if isinstance(assumptions, list):
        del report["assumptions"]
        hidden["assumptions"] = len(assumptions)
    return job.model_copy(update={"report": report | {"not_shown": hidden}})


def pixels(data: bytes) -> list[str]:
    """The size as the studio window shows it. Nothing if Pillow is missing or cannot tell."""
    try:
        from PIL import Image as Picture
    except ImportError:
        return []
    try:
        with Picture.open(BytesIO(data)) as picture:
            wide, high = picture.size
            if picture.getexif().get(274, 1) in (5, 6, 7, 8):  # A photo that lies on its side.
                wide, high = high, wide
    except (OSError, ValueError, SyntaxError, Picture.DecompressionBombError):
        return []
    return [f"{wide} pixels wide, {high} high"]


def create_server(root: Path | None = None) -> FastMCP:
    service = ProjectService(root or default_folder())
    jobs, runner, drawings = JobService(service), JobRunner(service), DrawingService(service)
    rules = RuleStore(service, "mcp")
    added = ConcernStore(jobs)

    @asynccontextmanager
    async def lifespan(_server):
        drawings.clear_left()
        runner.start()
        try:
            yield
        finally:
            runner.stop()

    server = Server("Vehicle Engineering Studio", instructions=INSTRUCTIONS, lifespan=lifespan)

    @server.tool()
    def list_capabilities(job_type: str | None = None) -> dict[str, Any]:
        """List available operations, job types, versions, units and what is not there yet.

        Long parameter schemas are left out. Pass the name as job_type to read one.
        """
        found = capabilities()
        if job_type is not None and job_type not in {kind["name"] for kind in found["job_types"]}:
            raise DomainError("unknown_job_type", f"There is no job type {job_type[:64]}")
        for kind in found["job_types"]:
            if kind["name"] != job_type and len(json.dumps(kind["params"])) > LONG_PARAMS:
                kind["params"] = f"Long. Call list_capabilities with job_type={kind['name']}"
        return found

    @server.tool()
    def create_project(name: str, creation_key: str) -> Snapshot:
        """Create draft project; same creation key/input replays revision zero safely."""
        return service.create_project(asked(CreateProject, name=name, creation_key=creation_key))

    @server.tool()
    def list_projects(limit: int = 100, after: str | None = None) -> list[ProjectSummary]:
        """List project IDs, names and current revisions, ordered by ID, at most 500 at a time.

        For the next page, pass the last project ID as after.
        """
        return service.list_projects(limit, UUID(after) if after else None)

    @server.tool()
    def list_revisions(
        project_id: str, limit: int = 100, before: int | None = None
    ) -> list[RevisionSummary]:
        """List revisions, newest first, with their command and UTC time, at most 500 at a time.

        For the next page, pass the last revision as before.
        """
        return service.list_revisions(UUID(project_id), limit, before)

    @server.tool()
    def get_project(project_id: str, revision: int | None = None) -> Snapshot:
        """Read current or historical revision. Does not generate or approve assets."""
        return service.get_project(UUID(project_id), revision)

    @server.tool()
    def submit_command(command: Command) -> Saved:
        """Edit the draft spec, checkpoint, assembly, generation graph or outlines, or roll back.

        Needs the base revision and a unique replay key. Units are mm, kg and rad. Assembly
        operations need schema_version 1.1; graph and rollback need 1.2; outlines need 1.3;
        construction, body type, separate tracks and a rounded length need 1.4; tyre
        sizes, and sizes that do not fit together, need 1.5; a front or rear silhouette, a closed
        or named panel line, and the size or tilt of a drawing need 1.6. Rollback restores an
        earlier design as a new revision and keeps all history.

        For outlines, x = 0 lies midway between the axles, forward is positive, and z = 0 is the
        ground. set_vehicle_spec needs a vehicle_id that you create once, and a reason for each
        value that is unknown. Give an outline the drawing it was traced on, so that the drawing
        is kept with it; its position_mm is the middle of the picture, to the right and up as seen.

        Rejects stale writes. It only edits the design; submit_job builds it. get_project reads
        the whole design.
        """
        done = service.submit(command)
        return Saved(**{name: getattr(done, name) for name in Saved.model_fields})

    @server.tool()
    def inspect_assembly(project_id: str, revision: int | None = None) -> list[Finding]:
        """Report rest-pose socket gaps, misalignment, open sockets and missing artifacts.

        Not a solid fit check.
        """
        return service.inspect(UUID(project_id), revision)

    @server.tool()
    def get_graph_status(project_id: str, revision: int | None = None) -> GraphStatus:
        """List generation graph nodes and which are dirty, both in build order."""
        return service.graph_status(UUID(project_id), revision)

    @server.tool()
    def check_vehicle(project_id: str, revision: int | None = None, plan: bool = False) -> Lacking:
        """What a vehicle build of a saved revision would lack or assume, without building it.

        The quick answer is not complete. plan=true finds more and takes seconds.
        """
        return lacking(vehicle_check(service, UUID(project_id), revision, plan))

    @server.tool()
    def submit_job(request: JobRequest) -> Job:
        """Queue one allowlisted job or build one graph node. Returns at once; poll get_job.

        list_capabilities gives job types and parameters. The same key and input returns the same
        job. A failed or cancelled job never changes the project.
        """
        return jobs.submit(request)

    @server.tool()
    def get_job(job_id: str, whole: bool = False) -> Job:
        """Read job status, attempts, error, report and artifact IDs.

        succeeded means that the job ran to its end. For a vehicle-build, report.result says
        whether its checks passed, and a part with built=false in report.parts is missing.
        The checks that passed and the assumptions of a vehicle-build are only counted, in
        report.not_shown. whole=true gives them all, which is long.
        """
        job = jobs.get(UUID(job_id))
        return job if whole else brief(job)

    @server.tool()
    def list_jobs(project_id: str, limit: int = 100) -> list[Job]:
        """List a project's jobs, newest first, without their reports. get_job has the report."""
        found = jobs.list(UUID(project_id), limit)
        return [job.model_copy(update={"report": None}) for job in found]

    @server.tool()
    def compare_builds(before_job_id: str, after_job_id: str) -> compare.BuildChanges:
        """What differs between two vehicle-build jobs of one project that succeeded.

        Gives the changed sizes and outlines, parts lost or gained, each check and rule that
        differs, and those that are open as before. A null before or after means there was none, so
        a check with a null after was not made again. That is no improvement. rules_still_not_met
        has every rule that neither build meets, with worse, better, mixed or same, or
        not_comparable and why. If checked_alike is false, the two rule checks were made by
        different versions of the program, so what differs in rules can come from that and not from
        the car. Then check both builds again.
        """
        return compare.builds(jobs, UUID(before_job_id), UUID(after_job_id))

    @server.tool()
    def compare_revisions(project_id: str, before: int, after: int) -> compare.RevisionChanges:
        """What differs in the design between two revisions: sizes, outlines and other parts."""
        return compare.revisions(service, UUID(project_id), before, after)

    @server.tool()
    def cancel_job(job_id: str) -> Job:
        """Cancel a queued or running job. A finished job is returned unchanged."""
        return jobs.cancel(UUID(job_id))

    @server.tool()
    def list_concerns(job_id: str) -> VehicleConcerns:
        """List what a person should look at in a finished vehicle build, without the whole report.

        Each entry is a place that was built with an assumption (unclear) or a flaw of the design.
        High ones come first. They never change the result of the checks. While status is queued
        or running the list is empty and means nothing. What AI clients added is in the list added.
        """
        return added.all(UUID(job_id))

    @server.tool()
    def add_concern(job_id: str, concern: AddConcern) -> AddedConcern:
        """Add what looks wrong or unclear to you in a finished vehicle build.

        First read list_concerns, so that nothing is there twice. The person sees it marked as
        coming from an AI client. Say where it is and what could settle it. part is a part of this
        build, such as front-door-left. It changes no check, and only the person can close it.
        """
        return added.add(UUID(job_id), concern)

    @server.tool()
    def list_kept_files(limit: int = 100) -> KeptFilesList:
        """List files that failed attempts of ended jobs left on the disk, for all projects.

        A person can delete each of them, in the studio or on the command line. For the older
        ones there is delete_old_kept_files.
        """
        return jobs.kept_files(limit)

    @server.tool()
    def get_storage() -> Storage:
        """Report disk space by use, for all projects, and the free space.

        If space runs short, drawings often pile up because keep_drawings is on_load. Tell the
        person what you found. Then set_keep_drawings to on_request and call
        delete_unused_drawings and delete_old_kept_files, which take only what is not needed.
        """
        return drawings.storage(jobs)

    @server.tool()
    def get_settings() -> Settings:
        """Read the settings of the studio, such as when it keeps a drawing."""
        return drawings.settings()

    @server.tool()
    def set_keep_drawings(keep_drawings: KeepDrawings, expected_version: int) -> Settings:
        """Choose when the studio keeps a drawing with its project.

        on_load, the default, keeps it as soon as the person loads it. on_request keeps it only
        when they press the button, which saves space. Tell the person if you change this. It
        deletes nothing. Take expected_version from get_settings.
        """
        change = asked(SetSettings, keep_drawings=keep_drawings, expected_version=expected_version)
        return drawings.change_settings(change)

    @server.tool()
    def list_drawings(project_id: str) -> SharedDrawings:
        """List the kept drawings of a project with size, dates and whether they are in use.

        Names, views and outlines are in details, which is null until the person shares the
        drawings of this project in the studio window.
        """
        return drawings.shared(UUID(project_id))

    @server.tool(structured_output=False)
    def get_drawing(project_id: str, sha256: str) -> list[Any]:
        """Show one kept drawing, if the person shares the drawings of this project.

        Its size in pixels stands below it. You may see the picture smaller than that.
        The studio records for the person that you read it.
        """
        data, kind = drawings.show(UUID(project_id), sha256)
        return [Image(data=data, format=kind.removeprefix("image/")), *pixels(data)]

    @server.tool(structured_output=False)
    def get_build_picture(
        job_id: str,
        view: Literal["left", "front", "rear", "top", "three_quarter"],
        about: str | None = None,
    ) -> Image:
        """Show the vehicle that a vehicle-build job made. Look at it before you call it right.

        Each part has its own colour, and a part that could not be built is named as missing. A
        straight view has one scale, so compare it with the drawing. The person must share the
        drawings of the project first, and the studio records for them that you looked. With the
        ID of a rule or of a concern of this build in about, its words are written on the picture,
        and the place of a concern is marked if the build gives one.
        """
        words, concern = "", None
        if about is not None:
            found = added.all(UUID(job_id))
            texts = {e.rule.rule_id: e.rule.text for e in rules.rules().rules}
            listed = {c.id: c for c in [*found.concerns, *(e.concern for e in found.added)]}
            texts |= {name: c.title for name, c in listed.items()}
            if about not in texts:
                raise DomainError("not_found", "There is no such rule or concern of this build")
            words, concern = f"{about}: {texts[about]}", listed.get(about)
        data = drawings.show_build(jobs, UUID(job_id), view, words, concern)
        return Image(data=data, format="png")

    @server.tool()
    def delete_unused_drawings(project_id: str | None = None) -> DrawingsDeleted:
        """Delete unused drawings of one project, or of all without project_id. This is final.

        It takes only drawings that lie in no view, that no outline of any saved revision names
        and that were not used in the last 24 hours. Tell the person what was deleted.
        """
        project = UUID(project_id) if project_id is not None else None
        return drawings.delete_unused(project, "ai")

    @server.tool()
    def delete_old_kept_files() -> KeptFilesCleared:
        """Delete the leftover files of jobs that failed or were cancelled over 24 hours ago.

        This is final. The jobs stay in the history, and results of jobs that succeeded are never
        touched. Tell the person what was deleted.
        """
        return jobs.clear_old_kept_files("ai")

    @server.tool()
    def list_build_rules() -> ListedRules:
        """Read how vehicles are built here. Read this before you build or change a vehicle.

        It has the public rules and those that this data folder added. A proposed rule is not yet
        confirmed by a person. counts_instead names the rules that count instead of a public one,
        and for which parts.
        """
        return told(rules.rules())

    @server.tool()
    def propose_build_rule(request: ProposeRule) -> Proposed:
        """Propose a rule when the person corrects something that could happen again.

        First read list_build_rules, so that no rule is there twice. Say in one or two sentences
        what must be so on every vehicle, without names of people or private designs. Give a check
        with its limits, or say in unchecked why the studio cannot check it. parts are kinds of
        part, such as those of a build: front-door, rear-door, hood, body. If the person wants
        another value than a public rule in same_kind of the answer, name that rule and its
        version in replaces: once confirmed, yours counts instead of it. Without replaces both
        stay, and a car cannot meet both. only_project makes it a rule for the vehicle of one
        project. The rule stays proposed until the person confirms it in the studio window; tell
        them. In the report of a build, rules_used says which rules gave a size, and
        rules_not_followed which could not, with the reason.
        """
        return proposed(rules.propose("ai", request), rules.rules())

    @server.tool()
    def get_rule_report(job_id: str, whole: bool = False) -> dict[str, Any]:
        """Read what a build does about each build rule. job_id is that of the build-rules-check.

        After every vehicle-build job that succeeded, submit a build-rules-check job with
        {"build_job_id": ...} and read this. Tell the person which rules are not met, which could
        not be checked and which are only proposed. Do not call a vehicle right because nothing
        was found: not_checked means that nobody looked, and open_places names the seams and other
        places that could not be measured, with the reason. missing are planned parts that were
        not built. places gives numbers; whole=true gives the names of the places. reasons has the
        worst places of each rule, at most five; get_rule_findings has them all, with where. counts
        has only confirmed rules, and in proposed the number of the others. checked_by is the
        program that checked, or null if that was not recorded. Another one can find something else
        in the same build.
        """
        report = rule_job.overview(jobs, UUID(job_id), measured=True).model_dump(mode="json")
        report["checked_by"] = (jobs.get(UUID(job_id)).report or {}).get("checked_by")
        for entry in [] if whole else (report, *report["rules"]):
            if entry["places"] is not None:
                entry["places"] = {state: len(names) for state, names in entry["places"].items()}
        return report

    @server.tool()
    def get_rule_findings(job_id: str, rule_id: str, limit: int = 50) -> RuleFindings:
        """List the places where a build does or does not meet one rule, open ones first.

        job_id is that of the build-rules-check job.
        """
        return rule_job.findings(jobs, UUID(job_id), rule_id, min(max(limit, 1), 500))

    @server.tool()
    def list_deviations(project_id: str) -> Deviations:
        """List what a person accepted for the vehicle of a project although it breaks a rule.

        Only a person can accept or withdraw one, in the studio window.
        """
        return rules.deviations(UUID(project_id))

    return server


def main():
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
