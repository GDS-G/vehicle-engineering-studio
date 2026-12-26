"""The build rules and accepted deviations of a data folder. See docs/adr/012-build-rules.md.

ves.buildrules decides what is allowed. This keeps its entries: one row for each version, never
changed afterwards. They apply to all projects, so they lie in the store and in its backups.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError

from ves.buildrules import book as books
from ves.buildrules.book import Book, Deviation, RuleError, StaleRule
from ves.buildrules.report import RuleReport, said
from ves.buildrules.rules import Rule, public_rules
from ves.contracts import (
    AcceptDeviation,
    ActivateRule,
    BuildRules,
    ChangeRule,
    ConfirmRule,
    Deviations,
    ProposeRule,
    ReplaceRule,
    RuleEntry,
    RuleFields,
    RuleProject,
    RuleStep,
    SettleDeviation,
)
from ves.service import (
    DomainError,
    ProjectService,
    canonical,
    in_checkout,
    now,
    validation_reasons,
)

RULE, DEVIATION = "rule", "deviation"
# Where a check names kinds of part.
KIND_LISTS = ("closed_by", "covers", "between", "sheets", "thicker", "no_metal", "skin", "inside")
MODELS = {RULE: Rule, DEVIATION: Deviation}
MOST_PROPOSED = 100  # That wait for a person, before an AI client can add another one.
WORD = re.compile(r"[a-z]{1,16}")  # What by and way can be. Anything else is damage.
MOST_STEPS = 20  # Versions of a rule whose origin an answer names.
MOST_BEFORE_NEW = 4000  # Versions. A book holds 5000.


def known_kinds() -> set[str]:
    """Every kind of part that a public rule names. S4 and S10 list all that a build can have."""
    found = set()
    for rule in public_rules():
        found |= kinds_in(rule)
    return found


def kinds_in(rule: Rule) -> set[str]:
    """The kinds of part that a rule names, in parts or in its check."""
    found = set(rule.parts)
    for name in KIND_LISTS:
        listed = getattr(rule.check, name, None) or []
        found |= {
            kind for entry in listed for kind in ([entry] if isinstance(entry, str) else entry)
        }
    return found


def must_be_known(rule: Rule, by: str, before: Rule | None = None) -> None:
    """A rule for a kind of part that no build has would never be checked, unnoticed."""
    new = kinds_in(rule) - (kinds_in(before) if before else set()) - (known := known_kinds())
    if new and by == "person":
        message = f"This version knows no part of the kind {', '.join(sorted(new))}, so it could "
        message += "not check the rule. Write the rule without parts and without a check, and name "
        message += "the part in its text. Or note a quality concern at the build. Known kinds: "
        raise DomainError("unknown_part_kind", message + ", ".join(sorted(known)))
    if new:
        message = f"No part is of the kind {', '.join(sorted(new))}. The kinds are "
        message += f"{', '.join(sorted(known))}. For anything else leave parts empty and name it "
        raise DomainError("unknown_part_kind", message + "in the text")


def entry_of(kind: str, name: str, version: int, data: bytes) -> Rule | Deviation:
    entry = MODELS[kind].model_validate_json(data)
    found = entry.rule_id if kind == RULE else str(entry.deviation_id)
    if (found, entry.version) != (name, version):
        raise ValueError("The entry belongs to another row")
    return entry


def noted(request: str | bytes) -> dict:
    """The stored request of an entry, or nothing if it is damaged in any way."""
    try:
        return dict(json.loads(request))
    except (ValueError, TypeError, RecursionError):
        return {}


def named_in(data: bytes, request: bytes) -> set[tuple[str, str]]:
    """The entries that a damaged row names in what it holds."""
    found = set()
    with suppress(ValueError):
        found.add((RULE, Rule.model_validate_json(data).rule_id))
    with suppress(ValueError):
        found.add((DEVIATION, str(Deviation.model_validate_json(data).deviation_id)))
    with suppress(ValueError, TypeError, AttributeError):
        asked = noted(request)
        found.add((RULE, asked.get("rule_id")))
        found.add((DEVIATION, asked.get("deviation_id")))
        found.add((DEVIATION, asked.get("accept", {}).get("deviation_id")))
    return {(kind, name) for kind, name in found if isinstance(name, str)}


def same_request(stored: str, request: dict) -> bool:
    """The way in does not count. An entry from before `by` was stored for it says nothing of it."""
    old = noted(stored)
    old.pop("way", None)
    return bool(old) and canonical({"by": request["by"]} | old) == canonical(request)


class RuleStore:
    """`by` comes from the way in: the window is a person, MCP and the command line are an AI.

    Each entry is stored with both. `way` is api, mcp or cli, or code for a script that uses this
    class itself and so passes by everything that a person would see first.
    """

    def __init__(self, projects: ProjectService, way: str = "code"):
        self.projects, self.way = projects, way

    @staticmethod
    def _read(db) -> tuple[dict[str, list], dict[str, str], list[str]]:
        """The readable entries by kind, the time of each rule, and what cannot be read.

        If the newest version of an entry may be damaged, the whole entry is left out. An older
        version could be a rule that was replaced or a deviation that was withdrawn. The damage
        can be in the key of a row too, so every entry that such a row names is left out.
        """
        good, times, damaged, lost = defaultdict(dict), {}, [], set()
        for kind, name, version, data, request, time in db.execute(
            """SELECT CAST(kind AS BLOB),CAST(id AS BLOB),version,CAST(data AS BLOB),
               CAST(request AS BLOB),CAST(created_at AS BLOB)
               FROM build_rules ORDER BY kind,id,version"""
        ):
            kind, name, time = (v.decode("utf-8", "replace") for v in (kind, name, time))
            try:
                entry = entry_of(kind, name, version, data)
                if version in good[kind, name]:  # A key stored as bytes reads like its text.
                    raise ValueError("Two rows for one version")
                good[kind, name][version] = entry
                times[name] = time
            except (ValueError, KeyError, TypeError):
                damaged.append(((kind, name), version, named_in(data, request)))
        for key, version, named in damaged:
            # Versions have no gaps, so a free number below a good one is where the row belongs.
            older = isinstance(version, int) and 1 <= version < max(good.get(key, [0]))
            if not older or named - {key}:
                lost |= {key} | named
        kept = {
            wanted: [
                entry
                for key, versions in good.items()
                if key[0] == wanted and key not in lost
                for _, entry in sorted(versions.items())
            ]
            for wanted in MODELS
        }
        return kept, times, sorted(f"{kind} {name}" for kind, name in lost)

    def _book(self, db) -> Book:
        kept, _, _ = self._read(db)
        return Book(rules=kept[RULE], deviations=kept[DEVIATION])

    def book(self) -> Book:
        with self.projects._connect() as db:
            return self._book(db)

    def rules(self) -> BuildRules:
        """Every rule that applies or is proposed, the public ones first."""
        with self.projects._connect() as db:
            kept, times, lost = self._read(db)
            steps = self._steps(db, kept[RULE])
        found = books.present(Book(rules=kept[RULE]))
        projects = self._projects() if any(rule.vehicle for rule in found) else {}
        return BuildRules(
            rules=[
                RuleEntry(
                    rule=rule,
                    local=rule.local,
                    recorded_at=times.get(rule.rule_id),
                    projects=None if rule.vehicle is None else projects.get(rule.vehicle, []),
                    history=steps[rule.rule_id][-MOST_STEPS:],
                )
                for rule in found
            ],
            unreadable=[name for name in lost if not name.startswith(f"{DEVIATION} ")],
        )

    @staticmethod
    def _steps(db, rules: list[Rule]) -> dict[str, list[RuleStep]]:
        """Who made each version. What an entry does not say stays open and is not guessed."""
        rows = {
            (name, version): (request, time)
            for name, version, request, time in db.execute(
                """SELECT CAST(id AS BLOB),version,CAST(request AS BLOB),CAST(created_at AS BLOB)
                   FROM build_rules WHERE CAST(kind AS TEXT)='rule'"""
            )
        }
        found = defaultdict(list)
        for rule in rules:
            request, time = rows[rule.rule_id.encode(), rule.version]
            note = noted(request)
            by, way = (
                word if isinstance(word := note.get(key), str) and WORD.fullmatch(word) else None
                for key in ("by", "way")
            )
            found[rule.rule_id].append(
                RuleStep(
                    version=rule.version,
                    state=rule.state,
                    recorded_at=time.decode("utf-8", "replace"),
                    by=by,
                    way=way,
                )
            )
        return found

    def _projects(self) -> dict[str, list[RuleProject]]:
        """The readable projects by the ID of their present vehicle."""
        with self.projects._connect() as db:
            ids = [UUID(name) for (name,) in db.execute("SELECT id FROM projects ORDER BY id")]
        found = defaultdict(list)
        for project_id in ids:
            with suppress(DomainError, ValidationError):
                project = self.projects.get_project(project_id)
                if spec := project.vehicle_spec:
                    entry = RuleProject(project_id=project_id, name=project.name)
                    found[str(spec.vehicle_id)].append(entry)
        return found

    def _vehicle(self, project_id: UUID) -> str:
        spec = self.projects.get_project(project_id).vehicle_spec
        if spec is None:
            message = "This project has no vehicle yet. Set the vehicle specification first"
            raise DomainError("no_vehicle", message, 409)
        return str(spec.vehicle_id)

    def deviations(self, project_id: UUID) -> Deviations:
        """The last version of each deviation of the vehicle, also of a withdrawn one."""
        vehicle = self._vehicle(project_id)
        with self.projects._connect() as db:
            kept, _, lost = self._read(db)
        last = {d.deviation_id: d for d in kept[DEVIATION] if d.vehicle == vehicle}
        return Deviations(
            deviations=list(last.values()),
            unreadable=[name for name in lost if not name.startswith(f"{RULE} ")],
        )

    # --- Changes ---------------------------------------------------------------------------------

    def _add(self, kind: str, key: str, request: dict, change: Callable):
        """Save the one entry that change(db, book) gives. The same request gives it again."""
        if in_checkout(self.projects.root):
            message = "Build rules are not kept in a project folder inside a Git checkout"
            raise DomainError("unsuitable_folder", message, 409)
        text = canonical(request | {"way": self.way})
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if done := db.execute(
                "SELECT kind,id,version,data,request FROM build_rules WHERE key=?", (key,)
            ).fetchone():
                if not same_request(done[4], request):
                    raise DomainError("idempotency_conflict", "This key has other input", 409)
                try:
                    return entry_of(done[0], done[1], done[2], done[3].encode())
                except (ValueError, KeyError, AttributeError) as error:
                    raise DomainError("rule_unreadable", "This entry is damaged", 409) from error
            try:
                _, entry = change(db, self._book(db))
            except StaleRule as error:
                raise DomainError("stale_version", str(error), 409) from error
            except RuleError as error:
                raise DomainError("rule_refused", str(error), 409) from error
            except ValidationError as error:
                raise DomainError("invalid_rule", validation_reasons(error)) from error
            name = entry.rule_id if kind == RULE else str(entry.deviation_id)
            db.execute(
                "INSERT INTO build_rules VALUES (?,?,?,?,?,?,?)",
                (kind, name, entry.version, entry.model_dump_json(), key, text, now()),
            )
            return entry

    @staticmethod
    def _seen(entries: list, expected: int):
        """The entry must still be as the person saw it."""
        if not entries:
            raise DomainError("not_found", "This data folder has no such entry", 404)
        if entries[-1].version != expected:
            raise DomainError("stale_version", "This entry has changed. Read it again", 409)
        return entries[-1]

    def _first_free(self, db) -> int:
        """Above every number that was ever used, also in an entry that cannot be read."""
        names = [name for (name,) in db.execute("SELECT CAST(id AS BLOB) FROM build_rules")]
        names = [name.decode("utf-8", "replace") for name in names] + self._read(db)[2]
        used = [int(m[1]) for name in names if (m := re.search(r"\bL(\d{1,4})$", name))]
        return max(used, default=0) + 1

    @staticmethod
    def _room(entries: list):
        """New entries stop early, so that a person can always confirm or withdraw one."""
        if len(entries) >= MOST_BEFORE_NEW:
            raise DomainError("rules_full", "This data folder holds too many rules", 409)

    def propose(self, by: str, request: ProposeRule) -> Rule:
        """A new rule. One from an AI stays proposed until a person confirms it."""
        fields = request.model_dump(exclude={"idempotency_key", "only_project"})
        if request.only_project is not None:
            fields["vehicle"] = self._vehicle(request.only_project)

        def change(db, book):
            self._room(book.rules)
            waiting = sum(r.local and r.state == "proposed" for r in books.present(book))
            if by == "ai" and waiting >= MOST_PROPOSED:
                message = f"{waiting} proposed rules wait for the person. They decide first"
                raise DomainError("rules_full", message, 409)
            made = books.add_rule(book, by, first_free=self._first_free(db), **fields)
            must_be_known(made[1], by)
            return made

        content = {"add_rule": request.model_dump(mode="json"), "by": by}
        return self._add(RULE, request.idempotency_key, content, change)

    def _on_rule(
        self, rule_id: str, request, name: str, call: Callable, by: str = "person", **more
    ) -> Rule:
        def change(_db, book):
            self._seen([r for r in book.rules if r.rule_id == rule_id], request.expected_version)
            return call(book)

        content = {name: request.model_dump(mode="json") | more, "rule_id": rule_id}
        content["by"] = by
        return self._add(RULE, request.idempotency_key, content, change)

    def change(self, by: str, rule_id: str, request: ChangeRule) -> Rule:
        """What the request does not name stays, so that no older client ends a field by accident.

        The stored request says what was left out. It would otherwise look like one with nulls.
        """
        named = request.model_fields_set - {"idempotency_key", "expected_version"}
        fields = {name: getattr(request, name) for name in named}
        kept = sorted(set(RuleFields.model_fields) - named - {"replaces"})
        more = {"kept": kept} if kept else {}
        if "replaces" in named:
            more["replaces"] = request.replaces and request.replaces.model_dump(mode="json")

        def change(book):
            before = [r for r in book.rules if r.rule_id == rule_id][-1]  # It is there: _on_rule.
            made = books.change_rule(book, by, rule_id, **fields)
            must_be_known(made[1], by, before)
            return made

        return self._on_rule(rule_id, request, "change", change, by, **more)

    def confirm(self, rule_id: str, request: ActivateRule) -> Rule:
        def confirm(book):
            rule = [r for r in book.rules if r.rule_id == rule_id][-1]  # It is there: see _on_rule.
            if rule.state == "proposed":
                self._told(rule, request)
            return books.confirm_rule(book, "person", rule_id, request.expected_version)

        return self._on_rule(rule_id, request, "confirm", confirm)

    @staticmethod
    def _told(rule: Rule, request: ActivateRule):
        """Refuses a rule if the client did not say what the person must know before confirming."""
        effects = []
        if rule.replaces != request.replaces:
            if rule.replaces:
                name = rule.replaces.rule_id
                text = next((r.text for r in public_rules() if r.rule_id == name), "")
                effects.append(f"would switch off the rule {name} '{text}'")
            else:
                effects.append("switches off no other rule")
        if rule.vehicle != request.vehicle:
            effects.append("is for one vehicle only" if rule.vehicle else "is for every vehicle")
        if effects:
            message = f"This rule {' and '.join(effects)}. This version of the window cannot show "
            raise DomainError("not_shown", message + "that yet, so it was not confirmed", 409)

    def withdraw(self, rule_id: str, request: ConfirmRule) -> Rule:
        return self._on_rule(
            rule_id, request, "withdraw", lambda book: books.withdraw_rule(book, "person", rule_id)
        )

    def replace(self, rule_id: str, request: ReplaceRule) -> Rule:
        return self._on_rule(
            rule_id,
            request,
            "replace",
            lambda book: books.replace_rule(book, "person", rule_id, request.replaced_by),
        )

    def accept(self, project_id: UUID, report: RuleReport, request: AcceptDeviation) -> Deviation:
        """Accept one finding of a report of this vehicle, which the caller took from the store."""
        vehicle = self._vehicle(project_id)
        results = {(r.rule_id, r.version): r.findings for r in report.results}
        findings = results.get((request.rule_id, request.rule_version), [])
        if report.vehicle != vehicle or request.finding >= len(findings):
            raise DomainError("not_found", "The report of this vehicle has no such finding", 404)
        finding = findings[request.finding]
        if finding.status != "not_met":
            message = "Only a finding that does not meet its rule can be accepted"
            raise DomainError("rule_refused", message, 409)
        fields = request.model_dump(exclude={"idempotency_key", "finding", "job_id"})
        fields |= said(finding, report.parts)
        today = datetime.now(UTC).date()

        def change(db, book):
            if db.execute(  # Also one that cannot be read.
                "SELECT 1 FROM build_rules WHERE kind='deviation' AND id=?",
                (str(request.deviation_id),),
            ).fetchone():
                raise RuleError("This deviation is there already")
            if f"{DEVIATION} {request.deviation_id}" in self._read(db)[2]:
                raise RuleError("This deviation is there already, and damaged")
            self._room(book.deviations)
            return books.accept(book, "person", **fields, vehicle=vehicle, on=today)

        content = {"accept": request.model_dump(mode="json"), "vehicle": vehicle, "by": "person"}
        content["finding"] = finding.model_dump(mode="json", exclude={"accepted"})
        return self._add(DEVIATION, request.idempotency_key, content, change)

    def settle(self, project_id: UUID, deviation_id: UUID, request: SettleDeviation) -> Deviation:
        """Withdraw a deviation, or confirm a proposed one."""
        vehicle = self._vehicle(project_id)
        today = datetime.now(UTC).date()

        def change(_db, book):
            found = [
                d for d in book.deviations if (d.deviation_id, d.vehicle) == (deviation_id, vehicle)
            ]
            self._seen(found, request.expected_version)
            return books.settle(
                book,
                "person",
                deviation_id,
                request.expected_version,
                request.state,
                today,
                request.reason,
            )

        content = {"settle": request.model_dump(mode="json"), "deviation_id": str(deviation_id)}
        content["by"] = "person"
        return self._add(DEVIATION, request.idempotency_key, content, change)
