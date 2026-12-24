"""The build rules and accepted deviations of a data folder. See docs/adr/012-build-rules.md.

ves.buildrules decides what is allowed. This keeps its entries: one row for each version, never
changed afterwards. They apply to all projects, so they lie in the store and in its backups.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError

from ves.buildrules import book as books
from ves.buildrules.book import Book, Deviation, RuleError
from ves.buildrules.report import RuleReport, said
from ves.buildrules.rules import Rule
from ves.contracts import (
    AcceptDeviation,
    BuildRules,
    ChangeRule,
    ConfirmRule,
    Deviations,
    ProposeRule,
    ReplaceRule,
    RuleEntry,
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
MODELS = {RULE: Rule, DEVIATION: Deviation}


def entry_of(kind: str, name: str, version: int, data: bytes) -> Rule | Deviation:
    entry = MODELS[kind].model_validate_json(data)
    found = entry.rule_id if kind == RULE else str(entry.deviation_id)
    if (found, entry.version) != (name, version):
        raise ValueError("The entry belongs to another row")
    return entry


class RuleStore:
    """`by` comes from the way in: the window is a person, MCP and the command line are an AI."""

    def __init__(self, projects: ProjectService):
        self.projects = projects

    @staticmethod
    def _read(db) -> tuple[dict[str, list], dict[str, str], list[str]]:
        """The readable entries by kind, the time of each rule, and what cannot be read.

        If the newest version of an entry cannot be read, the whole entry is left out. An older
        version could be a rule that was replaced or a deviation that was withdrawn.
        """
        entries, times, lost = defaultdict(list), {}, {}
        for kind, name, version, data, time in db.execute(
            """SELECT CAST(kind AS BLOB),CAST(id AS BLOB),version,CAST(data AS BLOB),
               CAST(created_at AS BLOB) FROM build_rules ORDER BY kind,id,version"""
        ):
            kind, name, time = (v.decode("utf-8", "replace") for v in (kind, name, time))
            try:
                entries[kind].append(entry_of(kind, name, version, data))
                lost.pop((kind, name), None)
                times[name] = time
            except (ValueError, KeyError, TypeError):
                lost[kind, name] = f"{kind} {name}"
        kept = {
            RULE: [r for r in entries[RULE] if (RULE, r.rule_id) not in lost],
            DEVIATION: [
                d for d in entries[DEVIATION] if (DEVIATION, str(d.deviation_id)) not in lost
            ],
        }
        return kept, times, sorted(lost.values())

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
        found = books.present(Book(rules=kept[RULE]))
        return BuildRules(
            rules=[
                RuleEntry(rule=rule, local=rule.local, recorded_at=times.get(rule.rule_id))
                for rule in found
            ],
            unreadable=[name for name in lost if name.startswith(RULE)],
        )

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
            unreadable=[name for name in lost if name.startswith(DEVIATION)],
        )

    # --- Changes ---------------------------------------------------------------------------------

    def _add(self, kind: str, key: str, request: dict, change: Callable):
        """Save the one entry that change(db, book) gives. The same request gives it again."""
        if in_checkout(self.projects.root):
            message = "Build rules are not kept in a project folder inside a Git checkout"
            raise DomainError("unsuitable_folder", message, 409)
        text = canonical(request)
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if done := db.execute(
                "SELECT kind,id,version,data,request FROM build_rules WHERE key=?", (key,)
            ).fetchone():
                if done[4] != text:
                    raise DomainError("idempotency_conflict", "This key has other input", 409)
                try:
                    return entry_of(done[0], done[1], done[2], done[3].encode())
                except (ValueError, KeyError, AttributeError) as error:
                    raise DomainError("rule_unreadable", "This entry is damaged", 409) from error
            try:
                _, entry = change(db, self._book(db))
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

    @staticmethod
    def _first_free(db) -> int:
        """Above every number that was ever used, also in an entry that cannot be read."""
        names = db.execute("SELECT DISTINCT CAST(id AS TEXT) FROM build_rules WHERE kind='rule'")
        used = [int(m[1]) for (name,) in names if (m := re.fullmatch(r"L(\d{1,4})", name))]
        return max(used, default=0) + 1

    def propose(self, by: str, request: ProposeRule) -> Rule:
        """A new rule. One from an AI stays proposed until a person confirms it."""
        fields = request.model_dump(exclude={"idempotency_key"})

        def change(db, book):
            return books.add_rule(book, by, first_free=self._first_free(db), **fields)

        content = {"add_rule": request.model_dump(mode="json"), "by": by}
        return self._add(RULE, request.idempotency_key, content, change)

    def _on_rule(self, rule_id: str, request, name: str, call: Callable) -> Rule:
        def change(_db, book):
            self._seen([r for r in book.rules if r.rule_id == rule_id], request.expected_version)
            return call(book)

        content = {name: request.model_dump(mode="json"), "rule_id": rule_id}
        return self._add(RULE, request.idempotency_key, content, change)

    def change(self, by: str, rule_id: str, request: ChangeRule) -> Rule:
        fields = request.model_dump(exclude={"idempotency_key", "expected_version"})
        return self._on_rule(
            rule_id, request, "change", lambda book: books.change_rule(book, by, rule_id, **fields)
        )

    def confirm(self, rule_id: str, request: ConfirmRule) -> Rule:
        return self._on_rule(
            rule_id,
            request,
            "confirm",
            lambda book: books.confirm_rule(book, "person", rule_id, request.expected_version),
        )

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
            return books.accept(book, "person", **fields, vehicle=vehicle, on=today)

        content = {"accept": request.model_dump(mode="json"), "vehicle": vehicle}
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
        return self._add(DEVIATION, request.idempotency_key, content, change)
