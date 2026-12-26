"""The vehicle-build job and the check before it. See ADR 009.

Everything about vehicles comes from the generator: the conversion of a project, the quick check,
the build, the report and its summary. This module only connects them to the project store.
"""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import re
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from uuid import UUID

from pydantic import ValidationError

from ves.buildrules.book import Book, present
from ves.buildrules.rules import Contradiction, Rule, public_rules
from ves.contracts import (
    Job,
    Snapshot,
    VehicleCheck,
    VehicleConcern,
    VehicleConcerns,
    VehicleItem,
)
from ves.rule_store import DEVIATION, RULE, RuleStore
from ves.service import DomainError, ProjectService, validation_reasons

GENERATOR = "ves.generators.vehicle"
JOB_TYPE = "vehicle-build"
RESULTS = ("pass", "incomplete", "fail")
MOST_RULES = 100  # In the summary of a build, which has a limited size.
NO_RULES = "This version of the vehicle generator takes no rules. It built with its fixed sizes"
NO_SPECIFICATION = VehicleItem(
    code="no_specification", sentence="The project has no vehicle specification yet"
)


def check_ready() -> str | None:
    if importlib.util.find_spec(GENERATOR) is None:
        return "The vehicle generator is not part of this build of VES"
    return None


def generator() -> ModuleType:
    if missing := check_ready():
        raise DomainError("adapter_unavailable", missing, 503)
    return importlib.import_module(GENERATOR)


@contextmanager
def refusals():
    """The generator refuses with a GeneratorError. Here that is an error with the same code."""
    from ves.generators.build import GeneratorError

    try:
        yield
    except GeneratorError as error:
        raise DomainError(error.code, error.message) from error
    except Contradiction as error:
        raise DomainError("rules_contradict", str(error), 409) from error


def slug(name: str) -> str:
    found = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:80].strip("-")
    return found or "vehicle"


def blueprint(project: Snapshot):
    spec = project.vehicle_spec
    return generator().project_blueprint(spec, project.outlines or [], slug(spec.name))


def freeze(params, db, project_id: str) -> dict:
    """The rules as they are at submission. A later change does not reach a queued build."""
    kept, _, unreadable = RuleStore._read(db)
    rules = present(Book(rules=kept[RULE]))
    return {
        "rules": [rule.model_dump(mode="json") for rule in rules],
        "unreadable": [name for name in unreadable if not name.startswith(f"{DEVIATION} ")],
    }


def with_rules(function, rules: list[Rule]) -> dict:
    """The argument for the rules, if this generator can take them."""
    return {"rules": rules} if "rules" in inspect.signature(function).parameters else {}


def check(
    project: Snapshot, folder: Path, plan: bool = False, rules: list[Rule] | None = None
) -> VehicleCheck:
    """What a build of this revision would lack or assume. Without plan, the answer is quick."""
    if project.vehicle_spec is None:
        return VehicleCheck(
            revision=project.revision, buildable=False, complete=False, missing=[NO_SPECIFICATION]
        )
    with refusals():
        source = blueprint(project)
        quick = generator().quick_check
        found = quick(source, plan=plan, **with_rules(quick, rules or public_rules()))
        unsuitable = generator().unsuitable_folder(source.purpose, folder)
    lists = ("missing", "assumptions", "conflicts", "left_out")
    return VehicleCheck(
        revision=project.revision,
        buildable=found.buildable,
        complete=found.buildable and found.assumptions_complete,
        unsuitable_folder=unsuitable,
        **{name: [item.model_dump() for item in getattr(found, name)] for name in lists},
    )


def check_project(project: Snapshot, folder: Path):
    """Refuse a job that can only fail, while the person is still there."""
    found = check(project, folder, rules=present(RuleStore(ProjectService(folder)).book()))
    if found.unsuitable_folder:
        raise DomainError("unsuitable_folder", found.unsuitable_folder)
    if not found.buildable:
        reasons = "; ".join(item.sentence for item in found.missing)
        raise DomainError("nothing_to_build", reasons or "No part has the inputs it needs")


def vehicle_check(
    projects: ProjectService, project_id: UUID, revision: int | None = None, plan: bool = False
) -> VehicleCheck:
    rules = present(RuleStore(projects).book())
    return check(projects.get_project(project_id, revision), projects.root, plan, rules)


def concerns(job: Job) -> VehicleConcerns:
    """The list "concerns" of the report. One unreadable entry must not hide the others."""
    if job.job_type != JOB_TYPE:
        raise DomainError("not_a_vehicle_build", f"A job of type {job.job_type} has no concerns")
    report = job.report or {}
    entries, shortened = report.get("concerns"), report.get("shortened")
    left_out = shortened.get("concerns") if isinstance(shortened, dict) else None
    left_out = left_out if type(left_out) is int and left_out > 0 else 0
    found = []
    for entry in entries if isinstance(entries, list) else []:
        try:
            found.append(VehicleConcern.model_validate(entry))
        except ValidationError:
            left_out += 1
    # Within one severity the order of the generator stays.
    found.sort(key=lambda c: ("high", None, "low").index(c.severity))
    return VehicleConcerns(
        job_id=job.job_id,
        revision=job.base_revision,
        status=job.status,
        concerns=found,
        not_listed=left_out,
    )


def build(context) -> dict:
    """Worker. A build whose checks fail still returns, with everything that was built."""
    from ves.jobs import JobFailure

    made, given = generator(), context.frozen
    try:
        rules = [Rule.model_validate(rule) for rule in given.get("rules", [])]
    except ValidationError as error:
        raise JobFailure("invalid_input", validation_reasons(error)) from error
    taken = with_rules(made.build_vehicle, rules)
    try:
        with refusals():
            report = made.build_vehicle(
                blueprint(context.project),
                context.output,
                timeout_s=context.timeout_s,
                progress=context.progress,
                **taken,
            )
    except DomainError as error:
        raise JobFailure(error.code, error.message) from error
    summary = made.summary(report)
    if (result := summary.get("result")) not in RESULTS:
        raise JobFailure("invalid_report", f"The generator gave the result {result}")
    parts = summary.get("parts", [])
    named = [name for item in (summary, *parts) for name in item.get("files", {}).values() if name]
    if lost := [name for name in named if not (context.output / name).is_file()]:
        raise JobFailure("invalid_output", f"The report names files that are not there: {lost}")
    return (
        summary
        | told(rules, bool(taken), str(context.project.vehicle_spec.vehicle_id))
        | {"rules_unreadable": given.get("unreadable", [])[:MOST_RULES]}
    )


def told(rules: list[Rule], taken: bool, vehicle: str) -> dict:
    """What a build says about the confirmed rules. It never stays silent when it ignored them."""
    counted = [r for r in rules if r.state == "active" and r.vehicle in (None, vehicle)]
    if taken:
        listed = [{"rule_id": r.rule_id, "version": r.version} for r in counted]
        left_out = {"rules_not_listed": max(0, len(listed) - MOST_RULES)}
        return {"rules_given": listed[:MOST_RULES]} | left_out
    # The public rules are what the fixed sizes are made for. Those of the data folder are not.
    ignored = [{"rule_id": r.rule_id, "version": r.version, "reason": NO_RULES} for r in counted]
    ignored = [entry for entry, r in zip(ignored, counted, strict=True) if r.local]
    return {
        "rules_given": [],
        "rules_used": [],
        "rules_not_followed": ignored[:MOST_RULES],
        "rules_not_listed": max(0, len(ignored) - MOST_RULES),
    }
