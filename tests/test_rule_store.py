"""Build rules and accepted deviations in the store. All rules and vehicles here are invented."""

import asyncio
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import ves.rule_store
from ves.api import create_app
from ves.backup import create_backup, restore_backup
from ves.buildrules.book import accepted
from ves.buildrules.report import CheckedPart, Finding, make_report
from ves.buildrules.rules import public_rules
from ves.contracts import (
    AcceptDeviation,
    ActivateRule,
    ChangeRule,
    Command,
    CreateProject,
    ProposeRule,
    ReplaceRule,
    SettleDeviation,
)
from ves.mcp import create_server
from ves.rule_store import RuleStore
from ves.service import DomainError, ProjectService

TOKEN = "local-test-token-0123456789abcdef0123456789"
FIELDS = {"text": "A test bracket has four holes.", "unchecked": "A person looks"}
FIELDS["decided_by"] = "team"


@pytest.fixture
def folder():
    """Outside the checkout, where the store refuses to keep a rule."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as path:
        yield Path(path).resolve() / "projects"


@pytest.fixture
def store(folder):
    return RuleStore(ProjectService(folder))


def propose(store, key="new", by="ai", **changes):
    return store.propose(by, ProposeRule(**FIELDS | changes, idempotency_key=key))


def seen(version, key, model=ActivateRule, **fields):
    return model(expected_version=version, idempotency_key=key, **fields)


def vehicle(store, name="car", vehicle_id=None):
    service = store.projects
    pid = service.create_project(CreateProject(name=name, creation_key=name)).project_id
    sizes = "length_mm width_mm height_mm wheelbase_mm front_overhang_mm rear_overhang_mm track_mm"
    spec = {
        "vehicle_id": vehicle_id or str(uuid4()),
        "name": name,
        "unknown_reasons": dict.fromkeys([*sizes.split(), "rim_diameter_in"], "invented"),
        "provenance": "invented",
    }
    command = {
        "project_id": str(pid),
        "base_revision": 0,
        "idempotency_key": "spec",
        "operation": "set_vehicle_spec",
        "args": spec,
    }
    service.submit(Command.model_validate(command))
    return pid


def report_of(store, pid, vehicle=None, **changes):
    """A report with one finding for the first public rule."""
    finding = {"status": "not_met", "place": "seam", "parts": ["door"], "value": 4.2, "unit": "mm"}
    parts = [CheckedPart(name="door", role="front-door", sha256="sha256:" + "0" * 64)]
    rule = public_rules()[0]
    measured = {rule.rule_id: [Finding(**finding | changes)]}
    return make_report(vehicle or store._vehicle(pid), parts, public_rules(), measured)


def accept(store, pid, key="accept", report=None, **changes):
    rule = public_rules()[0]
    fields = {
        "job_id": UUID(int=1),
        "deviation_id": uuid4(),
        "rule_id": rule.rule_id,
        "rule_version": rule.version,
        "finding": 0,
        "reason": "Fine on this one",
        "decided_by": "owner",
        "idempotency_key": key,
    }
    request = AcceptDeviation(**fields | changes)
    return store.accept(pid, report or report_of(store, pid), request)


def own(store):
    return [(e.rule.rule_id, e.rule.version, e.rule.state) for e in store.rules().rules if e.local]


def refused(call, *args, **kwargs):
    with pytest.raises(DomainError) as error:
        call(*args, **kwargs)
    return error.value.code


def run_sql(store, statement, *values):
    with store.projects._connect() as db:
        assert db.execute(statement, values).rowcount


def test_a_new_folder_has_the_public_rules_only(store):
    found = store.rules()
    assert [e.rule for e in found.rules] == sorted(
        public_rules(), key=lambda r: ("TDBS".index(r.rule_id[0]), int(r.rule_id[1:]))
    )
    assert not any(e.local or e.recorded_at for e in found.rules) and found.unreadable == []


def test_a_rule_of_an_ai_waits_for_a_person(store, folder):
    rule = propose(store)
    assert (rule.rule_id, rule.version, rule.state) == ("L1", 1, "proposed")
    assert propose(store, "second", by="person").state == "active"
    assert store.confirm("L1", seen(1, "yes")).state == "active"
    assert own(store) == [("L1", 2, "active"), ("L2", 1, "active")]
    changed = store.change("person", "L1", seen(2, "more", ChangeRule, **FIELDS | {"text": "Six."}))
    assert (changed.text, changed.version) == ("Six.", 3)
    assert store.replace("L2", seen(1, "same", ReplaceRule, replaced_by="L1")).state == "replaced"
    assert own(RuleStore(ProjectService(folder))) == [("L1", 3, "active")]
    assert store.rules().rules[-1].recorded_at
    with store.projects._connect() as db:
        assert db.execute("SELECT count(*) FROM build_rules").fetchone() == (5,)


def stored_requests(store):
    with store.projects._connect() as db:
        rows = db.execute("SELECT request FROM build_rules ORDER BY rowid").fetchall()
    return [json.loads(text) for (text,) in rows]


def test_each_entry_says_who_made_it_and_by_which_way(store):
    """A client cannot say it itself. A script past the service is not taken for the window."""
    pid = vehicle(store)
    client = TestClient(create_app(store.projects.root, TOKEN))
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    propose(store)
    rule = "/v1/build-rules/L1"
    body = {"expected_version": 1, "idempotency_key": "yes"}
    for word in ("by", "way"):
        assert client.post(f"{rule}/confirm", json=body | {word: "api"}).status_code == 422
    assert client.post(f"{rule}/confirm", json=body).json()["state"] == "active"
    change = FIELDS | {"text": "Six.", "expected_version": 2, "idempotency_key": "more"}
    assert client.put(rule, json=change).json()["version"] == 3
    store.withdraw("L1", seen(3, "no"))
    done = accept(store, pid)
    request = SettleDeviation(
        expected_version=1, idempotency_key="end", state="withdrawn", reason="No longer"
    )
    store.settle(pid, done.deviation_id, request)
    assert [(r["by"], r["way"]) for r in stored_requests(store)] == [
        ("ai", "code"),
        ("person", "api"),
        ("person", "api"),
        ("person", "code"),
        ("person", "code"),
        ("person", "code"),
    ]


def test_a_request_from_before_the_way_was_stored_can_still_be_repeated(store):
    propose(store)
    done = store.confirm("L1", seen(1, "yes"))
    old = "json_remove(request,'$.by','$.way')"
    run_sql(store, f"UPDATE build_rules SET request={old} WHERE version=2")
    assert RuleStore(store.projects, "api").confirm("L1", seen(1, "yes")) == done
    assert not {"by", "way"} & stored_requests(store)[1].keys()  # Nobody fills it in by a guess.
    listed = [e for e in store.rules().rules if e.local][0].history
    assert [(s.version, s.state, s.by, s.way) for s in listed] == [
        (1, "proposed", "ai", "code"),
        (2, "active", None, None),
    ]


def test_the_list_says_who_made_the_last_versions(store):
    """Newest last. The public rules have none, and a damaged note does not hide its rule."""
    propose(store)
    RuleStore(store.projects, "api").confirm("L1", seen(1, "yes"))
    for version in range(2, 25):
        fields = FIELDS | {"text": f"Holes {version}."}
        change = seen(version, f"c{version}", ChangeRule, **fields)
        store.change("person", "L1", change)
    with store.projects._connect() as db:
        db.execute("UPDATE build_rules SET request='{' WHERE version=25")
        db.execute('UPDATE build_rules SET request=\'{"by":7,"way":"next"}\' WHERE version=24')
    entries = store.rules().rules
    assert not any(e.history for e in entries if not e.local)
    history = entries[-1].history
    assert [s.version for s in history] == list(range(6, 26))
    assert entries[-1].recorded_at == history[-1].recorded_at
    assert [(s.by, s.way) for s in history[-3:]] == [
        ("person", "code"),
        (None, "next"),
        (None, None),
    ]
    assert refused(store.withdraw, "L1", seen(1, "yes")) == "idempotency_conflict"
    run_sql(store, "UPDATE build_rules SET request='{' WHERE version=2")
    assert refused(store.confirm, "L1", seen(1, "yes")) == "idempotency_conflict"


@pytest.mark.parametrize(
    "note",
    [
        '{"by":"\\ud800","way":"\\ud800"}',
        "[" * 200_000,
        '{"by":"' + "a" * 100_000 + '","way":"api\\n"}',
        "",
        "[1]",
        '{"by":true,"way":["api"]}',
    ],
    ids=["surrogate", "nested", "long", "empty", "list", "types"],
)
def test_a_damaged_note_hides_no_rule(store, note):
    propose(store)
    with store.projects._connect() as db:
        db.execute("UPDATE build_rules SET request=?", (note,))
    client = TestClient(create_app(store.projects.root, TOKEN))
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    answer = client.get("/v1/build-rules")
    assert answer.status_code == 200
    step = answer.json()["rules"][-1]["history"][0]
    assert (step["version"], step["by"], step["way"]) == (1, None, None)
    with pytest.raises(DomainError, match="other input"):  # Its request cannot be compared.
        propose(store)


def test_an_ai_cannot_change_a_confirmed_rule(store):
    propose(store, by="person")
    change = seen(1, "change", ChangeRule, **FIELDS)
    assert refused(store.change, "ai", "L1", change) == "rule_refused"
    public = seen(1, "public")
    assert refused(store.confirm, "T1", public) == "not_found"
    assert refused(store.replace, "L1", seen(1, "r", ReplaceRule, replaced_by="L9")) == (
        "rule_refused"
    )
    assert own(store) == [("L1", 1, "active")]


def test_a_person_can_withdraw_a_rule_for_good(store):
    propose(store)
    assert store.withdraw("L1", seen(1, "no")).state == "withdrawn" and own(store) == []
    assert refused(store.confirm, "L1", seen(2, "yes")) == "rule_refused"
    assert refused(store.withdraw, "T1", seen(1, "t")) == "not_found"
    assert propose(store, "next").rule_id == "L2"


def test_the_same_request_gives_the_same_answer(store):
    first = propose(store)
    assert propose(store) == first and own(store) == [("L1", 1, "proposed")]
    assert refused(propose, store, text="Other") == "idempotency_conflict"
    assert refused(propose, store, by="person") == "idempotency_conflict"
    done = store.confirm("L1", seen(1, "yes"))
    assert store.confirm("L1", seen(1, "yes")) == done
    assert refused(store.confirm, "L1", seen(1, "other")) == "stale_version"
    assert refused(propose, store, "bad", unchecked=None) == "invalid_rule"


def test_only_a_finding_of_this_vehicle_that_breaks_a_rule_can_be_accepted(store):
    pid = vehicle(store)
    done = accept(store, pid)
    assert (done.place, done.parts, done.value) == ("seam", ["door"], 4.2)
    other = report_of(store, pid, "another-car")
    assert refused(accept, store, pid, "b", other) == "not_found"
    assert refused(accept, store, pid, "c", finding=1) == "not_found"
    met = report_of(store, pid, status="met")
    assert refused(accept, store, pid, "d", met) == "rule_refused"
    worse = report_of(store, pid, value=5)
    again = refused(accept, store, pid, report=worse, deviation_id=done.deviation_id)
    assert again == "idempotency_conflict"


def test_two_writers_get_two_numbers(store, folder):
    stores = [store, RuleStore(ProjectService(folder))]
    threads = [
        threading.Thread(target=propose, args=(stores[i % 2], f"key-{i}")) for i in range(12)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [rule for rule, _, _ in own(store)] == [f"L{i}" for i in range(1, 13)]


def test_a_deviation_belongs_to_one_vehicle(store):
    first, second = vehicle(store), vehicle(store, "other")
    done = accept(store, first)
    assert accept(store, first, deviation_id=done.deviation_id) == done
    assert store.deviations(first).deviations == [done]
    assert store.deviations(second).deviations == []
    assert accepted(store.book(), done.vehicle) == [done]
    again = refused(accept, store, first, "again", deviation_id=done.deviation_id)
    assert again == "rule_refused"
    assert refused(accept, store, first, "old", rule_version=99) == "not_found"
    off = seen(1, "off", SettleDeviation, state="withdrawn")
    assert refused(store.settle, second, done.deviation_id, off) == "not_found"
    gone = store.settle(first, done.deviation_id, off)
    assert (gone.state, gone.reason, gone.version) == ("withdrawn", "Fine on this one", 2)
    assert accepted(store.book(), done.vehicle) == []
    assert store.deviations(first).deviations == [gone]
    empty = store.projects.create_project(CreateProject(name="e", creation_key="e")).project_id
    assert refused(store.deviations, empty) == "no_vehicle"


@pytest.mark.parametrize("damage", ["{", '{"rule_id":"L1","colour":"red"}', b"\xff"])
def test_an_unreadable_newest_version_hides_the_whole_entry(store, damage):
    """An older version could be a rule that was replaced or a deviation that was withdrawn."""
    pid = vehicle(store)
    done = accept(store, pid)
    store.settle(pid, done.deviation_id, seen(1, "off", SettleDeviation, state="withdrawn"))
    propose(store, "a", by="person")
    propose(store, "b", by="person")
    store.replace("L1", seen(1, "r", ReplaceRule, replaced_by="L2"))
    run_sql(store, "UPDATE build_rules SET data=? WHERE version=2", damage)
    assert own(store) == [("L2", 1, "active")] and store.rules().unreadable == ["rule L1"]
    found = store.deviations(pid)
    assert found.deviations == [] and found.unreadable == [f"deviation {done.deviation_id}"]
    assert accepted(store.book(), done.vehicle) == []
    assert refused(store.confirm, "L1", seen(1, "c")) == "not_found"
    again = refused(accept, store, pid, "again", deviation_id=done.deviation_id)
    assert again == "rule_refused"


def test_an_unreadable_older_version_is_only_a_gap(store):
    propose(store)
    store.confirm("L1", seen(1, "yes"))
    run_sql(store, "UPDATE build_rules SET data='{' WHERE version=1")
    assert own(store) == [("L1", 2, "active")] and store.rules().unreadable == []


def test_a_row_with_the_data_of_another_is_unreadable(store):
    propose(store)
    store.withdraw("L1", seen(1, "no"))
    first = "(SELECT data FROM build_rules WHERE version=1)"
    run_sql(store, f"UPDATE build_rules SET data={first} WHERE version=2")
    assert own(store) == [] and store.rules().unreadable == ["rule L1"]


@pytest.mark.parametrize(
    "change",
    [
        "version=0",
        "version=-1",
        "version=7",
        "version='x'",
        "kind='rulf'",
        "kind=CAST(X'ff' AS TEXT)",
        "id='M1'",
        "id='l1'",
        "id='L2'",
        "id='M1',data='{'",
        "kind='deviation',data='{'",
    ],
)
def test_a_damaged_key_never_brings_back_what_was_withdrawn(store, change):
    pid = vehicle(store)
    propose(store, "a", by="person")
    store.withdraw("L1", seen(1, "no"))
    done = accept(store, pid)
    store.settle(pid, done.deviation_id, seen(1, "off", SettleDeviation, state="withdrawn"))
    run_sql(store, f"UPDATE build_rules SET {change} WHERE kind='rule' AND version=2")
    assert own(store) == [] and "rule L1" in store.rules().unreadable
    if "kind" not in change:
        kind = change.replace("'M1'", "'L1'").replace("'l1'", "'L9'")
        run_sql(store, f"UPDATE build_rules SET {kind} WHERE kind='deviation' AND version=2")
        assert accepted(store.book(), done.vehicle) == []
        assert f"deviation {done.deviation_id}" in store.deviations(pid).unreadable


def test_a_row_that_took_the_place_of_another_is_noticed(store):
    for key in "ab":
        rule = propose(store, key, by="person")
        store.withdraw(rule.rule_id, seen(1, f"no {key}"))
    run_sql(store, "UPDATE build_rules SET id='L9' WHERE id='L2' AND version=1")
    run_sql(store, "UPDATE build_rules SET id='L2',version=1 WHERE id='L1' AND version=2")
    assert own(store) == [] and "rule L1" in store.rules().unreadable


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("change", ["id=CAST(id AS BLOB)", "kind=CAST(kind AS BLOB)"])
def test_a_key_stored_as_bytes_keeps_the_order(store, change, version):
    propose(store, "a")
    store.confirm("L1", seen(1, "yes"))
    run_sql(store, f"UPDATE build_rules SET {change} WHERE version={version}")
    assert own(store) == [("L1", 2, "active")] and store.rules().unreadable == []


def test_two_rows_for_one_version_are_damage(store):
    propose(store, "a")
    run_sql(
        store,
        "INSERT INTO build_rules SELECT CAST(kind AS BLOB),id,version,data,'other',request,"
        "created_at FROM build_rules",
    )
    assert own(store) == [] and store.rules().unreadable == ["rule L1"]


def test_damage_of_an_unknown_kind_is_named_in_both_lists(store):
    pid = vehicle(store)
    propose(store)
    run_sql(store, "UPDATE build_rules SET kind='rulf',data='{',request='{'")
    assert store.rules().unreadable == store.deviations(pid).unreadable == ["rulf L1"]


def test_a_number_that_only_the_data_names_is_not_used_again(store):
    propose(store, "a")
    run_sql(store, "UPDATE build_rules SET id='M1'")
    assert propose(store, "b").rule_id == "L2"


def test_a_damaged_deviation_cannot_be_accepted_again(store):
    pid = vehicle(store)
    done = accept(store, pid)
    run_sql(store, "UPDATE build_rules SET id='other'")
    assert refused(accept, store, pid, "again", deviation_id=done.deviation_id) == "rule_refused"


def test_an_ai_client_cannot_fill_the_list(store, monkeypatch):
    monkeypatch.setattr(ves.rule_store, "MOST_PROPOSED", 2)
    for key in "ab":
        propose(store, key)
    assert refused(propose, store, "c") == "rules_full"
    assert propose(store, "a").rule_id == "L1"  # A repeated request still gets its answer.
    assert propose(store, "d", by="person").state == "active"
    store.withdraw("L1", seen(1, "no"))
    assert propose(store, "e").state == "proposed"


def test_a_full_list_can_still_be_confirmed_and_withdrawn(store, monkeypatch):
    pid = vehicle(store)
    propose(store, "a")
    done = accept(store, pid)
    monkeypatch.setattr(ves.rule_store, "MOST_BEFORE_NEW", 1)
    assert refused(propose, store, "b", by="person") == "rules_full"
    assert refused(accept, store, pid, "again") == "rules_full"
    assert store.confirm("L1", seen(1, "yes")).state == "active"
    assert store.withdraw("L1", seen(2, "no")).state == "withdrawn"
    off = seen(1, "off", SettleDeviation, state="withdrawn")
    assert store.settle(pid, done.deviation_id, off).state == "withdrawn"


def test_rules_are_not_restored_into_a_git_checkout(store, folder):
    checkout = folder.parent / "checkout"
    (checkout / ".git").mkdir(parents=True)
    create_backup(folder, folder.parent / "empty.zip")
    restore_backup(folder.parent / "empty.zip", checkout / "empty")
    propose(store)
    create_backup(folder, folder.parent / "a.zip")
    target = checkout / "projects"
    assert refused(restore_backup, folder.parent / "a.zip", target) == "unsuitable_folder"
    assert sorted(p.name for p in checkout.iterdir()) == [".git", "empty"]


def test_a_number_is_never_used_twice(store):
    propose(store, "a")
    propose(store, "b")
    run_sql(store, "UPDATE build_rules SET data='{' WHERE id='L2'")
    assert propose(store, "c").rule_id == "L3"


def test_no_rules_inside_a_git_checkout(folder):
    folder.mkdir()
    (folder / ".git").mkdir()
    store = RuleStore(ProjectService(folder))
    assert refused(propose, store) == "unsuitable_folder"
    assert len(store.rules().rules) == len(public_rules())


def test_a_backup_takes_the_rules_along(store, folder):
    pid = vehicle(store)
    propose(store)
    done = accept(store, pid)
    create_backup(folder, folder.parent / "a.zip")
    restore_backup(folder.parent / "a.zip", folder.parent / "restored")
    restored = RuleStore(ProjectService(folder.parent / "restored"))
    assert restored.rules() == store.rules()
    assert restored.deviations(pid).deviations == [done]
    run_sql(store, "UPDATE build_rules SET data='{' WHERE kind='rule'")
    with pytest.raises(DomainError, match="rule L1 cannot be read"):
        create_backup(folder, folder.parent / "b.zip")


def test_rest(folder):
    with TestClient(create_app(folder, TOKEN)) as client:
        assert client.get("/v1/build-rules").status_code == 403
        client.headers["Authorization"] = f"Bearer {TOKEN}"
        rules = "/v1/build-rules"
        body = {**FIELDS, "idempotency_key": "a"}
        assert client.post(rules, json=body).json()["state"] == "active"
        assert client.post(rules, json={**body, "state": "active"}).status_code == 422
        assert client.post(rules, json={**body, "check": {"kind": "shell"}}).status_code == 422
        change = {**FIELDS, "text": "Six.", "idempotency_key": "b", "expected_version": 1}
        assert client.put(f"{rules}/L1", json=change).json()["version"] == 2
        client.post(rules, json={**body, "idempotency_key": "c"})
        client.post(rules, json={**body, "idempotency_key": "h"})
        off = {"expected_version": 1, "idempotency_key": "i"}
        assert client.post(f"{rules}/L3/withdraw", json=off).json()["state"] == "withdrawn"
        swap = {"expected_version": 1, "idempotency_key": "d", "replaced_by": "L1"}
        assert client.post(f"{rules}/L2/replace", json=swap).json()["replaced_by"] == "L1"
        confirm = {"expected_version": 2, "idempotency_key": "e"}
        refusal = client.post(f"{rules}/L1/confirm", json=confirm)
        assert (refusal.status_code, refusal.json()["error"]["code"]) == (409, "rule_refused")
        assert client.get(rules).json()["rules"][-1]["rule"]["rule_id"] == "L1"

        store = RuleStore(ProjectService(folder))
        pid = vehicle(store)
        done = accept(store, pid)
        place = f"/v1/projects/{pid}/deviations"
        assert client.get(place).json()["deviations"] == [done.model_dump(mode="json")]
        settle = {"expected_version": 1, "idempotency_key": "g", "state": "withdrawn"}
        answer = client.post(f"{place}/{done.deviation_id}/settle", json=settle)
        assert answer.json()["state"] == "withdrawn"
        assert client.get(place).json()["deviations"] == [answer.json()]


def test_an_ai_client_can_only_propose(store, folder):
    pid = vehicle(store)
    accept(store, pid)

    async def run():
        command = ["-m", "ves.cli", "--data-dir", str(folder), "mcp"]
        parameters = StdioServerParameters(command=sys.executable, args=command)
        async with stdio_client(parameters) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert {t for t in tools if "rule" in t or "deviation" in t} == {
                "list_build_rules",
                "propose_build_rule",
                "list_deviations",
                "get_rule_report",
                "get_rule_findings",
            }
            assert "before you build" in tools["list_build_rules"].description
            request = {**FIELDS, "idempotency_key": "ai"}
            done = await session.call_tool("propose_build_rule", {"request": request})
            assert done.structuredContent["rule"]["state"] == "proposed"
            listed = await session.call_tool("list_build_rules", {})
            assert listed.structuredContent["rules"][-1]["rule"]["state"] == "proposed"
            found = await session.call_tool("list_deviations", {"project_id": str(pid)})
            assert len(found.structuredContent["deviations"]) == 1

    asyncio.run(run())
    assert (stored_requests(store)[-1]["by"], stored_requests(store)[-1]["way"]) == ("ai", "mcp")


def test_command_line(store, folder):
    pid = vehicle(store)
    request = folder.parent / "rule.json"
    request.write_text(json.dumps({**FIELDS, "idempotency_key": "cli"}), "utf-8")

    def run(*args):
        command = [sys.executable, "-m", "ves.cli", "--data-dir", str(folder), *args]
        done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True)
        return json.loads(done.stdout)

    assert run("propose-build-rule", str(request))["state"] == "proposed"
    assert run("build-rules")["rules"][-1]["rule"]["rule_id"] == "L1"
    assert (stored_requests(store)[-1]["by"], stored_requests(store)[-1]["way"]) == ("ai", "cli")
    assert run("deviations", str(pid)) == {"deviations": [], "unreadable": []}


def test_a_proposed_rule_comes_with_the_rules_of_its_kind(folder):
    server = create_server(folder)

    def propose(key, check, *parts):
        request = {"text": "Wider", "parts": parts, "check": check, "decided_by": "owner"}
        request |= {"limits_basis": "proposed", "idempotency_key": key}
        _, found = asyncio.run(server.call_tool("propose_build_rule", {"request": request}))
        return found["rule"]["rule_id"], [r["rule_id"] for r in found["same_kind"]]

    seam = {"kind": "seam_width", "gap_mm": 4, "tolerance_mm": 0.5}
    assert propose("a", seam, "front-door") == ("L1", ["S1"])
    assert propose("b", seam, "hood") == ("L2", ["S1"])
    assert propose("c", seam) == ("L3", ["S1", "L1", "L2"])
    assert propose("d", {"kind": "valid_solid"})[1] == ["S6"]


SEAM = {"check": {"kind": "seam_width", "gap_mm": 4, "tolerance_mm": 0.5}, "unchecked": None}
SEAM |= {"limits_basis": "decided", "parts": ["front-door"]}
FOR_S1 = SEAM | {"replaces": {"rule_id": "S1", "version": 1}}


def test_a_rule_replaces_a_public_one_and_says_so(store):
    rule = propose(store, **FOR_S1)
    assert (rule.state, rule.replaces.rule_id, rule.vehicle) == ("proposed", "S1", None)
    assert propose(store, **FOR_S1) == rule  # The same request again.
    assert (
        refused(propose, store, "old", **SEAM, replaces={"rule_id": "S1", "version": 9})
        == "stale_version"
    )
    assert (
        refused(propose, store, "no", **SEAM, replaces={"rule_id": "S99", "version": 1})
        == "rule_refused"
    )
    told = {"replaces": FOR_S1["replaces"]}
    store.confirm("L1", seen(1, "yes", **told))
    second = propose(store, "two", **FOR_S1)
    assert refused(store.confirm, second.rule_id, seen(1, "both", **told)) == "stale_version"
    # The window sends these fields and does not know replaces.
    window = ("text", "check_text", "decided_by", "check", "unchecked", "limits_basis", "parts")
    fields = {"check_text": None} | FIELDS | SEAM | {"text": "Better words"}
    words = seen(2, "words", ChangeRule, **{name: fields[name] for name in window})
    changed = store.change("person", "L1", words)
    assert (changed.text, changed.state) == ("Better words", "active")
    assert changed.replaces.rule_id == "S1"
    assert refused(store.confirm, second.rule_id, seen(1, "still", **told)) == "stale_version"
    # Only an explicit null ends it, and that is another request than the one without it.
    null = fields | {"replaces": None}
    again = words.model_copy(update={"replaces": None})
    assert "replaces" in again.model_fields_set
    assert refused(store.change, "person", "L1", again) == "idempotency_conflict"
    ended = store.change("person", "L1", seen(3, "end", ChangeRule, **null))
    assert ended.replaces is None
    assert store.change("person", "L1", seen(3, "end", ChangeRule, **null)) == ended
    assert refused(store.change, "person", "L1", seen(3, "end", ChangeRule, **fields)) == (
        "idempotency_conflict"
    )
    store.confirm(second.rule_id, seen(1, "now", **told))


def test_a_change_keeps_every_field_that_it_does_not_name(store):
    rule = propose(store, **FOR_S1, check_text="With a gauge")
    few = {"text": "Shorter", "decided_by": "team"}
    changed = store.change("person", "L1", seen(1, "few", ChangeRule, **few))
    same = {"version": 2, "text": "Shorter"}
    assert changed == rule.model_copy(update=same)
    assert store.change("person", "L1", seen(1, "few", ChangeRule, **few)) == changed
    empty = seen(1, "few", ChangeRule, **few, parts=[])
    assert refused(store.change, "person", "L1", empty) == "idempotency_conflict"
    cleared = store.change("person", "L1", seen(2, "none", ChangeRule, **few, check_text=None))
    assert (cleared.check_text, cleared.parts) == (None, ["front-door"])


def test_todays_window_confirms_no_rule_whose_effect_it_does_not_show(store):
    pid = vehicle(store)
    client = TestClient(create_app(store.projects.root, TOKEN))
    client.headers["Authorization"] = f"Bearer {TOKEN}"

    def confirm(rule, key, **more):  # Without more, this is what the window sends.
        body = {"expected_version": rule.version, "idempotency_key": key} | more
        return client.post(f"/v1/build-rules/{rule.rule_id}/confirm", json=body)

    instead = propose(store, "a", **FOR_S1)
    own = propose(store, "b", only_project=pid)
    plain = propose(store, "c")
    refusal = confirm(instead, "a1")
    assert refusal.status_code == 409 and refusal.json()["error"]["code"] == "not_shown"
    message = refusal.json()["error"]["message"]
    assert "switch off the rule S1 '" in message and "it was not confirmed" in message
    other = {"replaces": {"rule_id": "S1", "version": 2}}
    assert confirm(instead, "a2", **other).json()["error"]["code"] == "not_shown"
    assert "for one vehicle only" in confirm(own, "b1").json()["error"]["message"]
    assert confirm(plain, "c1", vehicle="x").json()["error"]["code"] == "not_shown"
    assert {r.rule.state for r in store.rules().rules if r.local} == {"proposed"}
    assert confirm(instead, "a3", replaces=FOR_S1["replaces"]).is_success
    assert confirm(own, "b2", vehicle=own.vehicle).is_success
    assert confirm(plain, "c2").is_success
    assert store.withdraw("L1", seen(2, "end")).state == "withdrawn"


def test_a_rule_for_one_project_names_every_project_with_that_vehicle(store):
    service, pid = store.projects, vehicle(store)
    rule = propose(store, **FOR_S1, only_project=pid)
    own = str(service.get_project(pid).vehicle_spec.vehicle_id)
    assert rule.vehicle == own
    listed = lambda: store.rules().rules[-1].projects  # noqa: E731
    assert [(p.project_id, p.name) for p in listed()] == [(pid, "car")]
    assert store.rules().rules[0].projects is None
    twin = vehicle(store, "twin", own)
    assert {p.name for p in listed()} == {"car", "twin"}
    with service._connect() as db:  # A project that cannot be read hides no other one.
        db.execute("UPDATE revision_data SET data=x'00' WHERE project_id=?", (str(twin),))
    assert {p.name for p in listed()} == {"car"}
    rolled = {"project_id": str(pid), "base_revision": 1, "idempotency_key": "back"}
    rolled |= {"schema_version": "1.2", "operation": "rollback", "args": {"revision": 0}}
    service.submit(Command.model_validate(rolled))
    assert listed() == []
    changed = store.change("person", "L1", seen(1, "more", ChangeRule, **FIELDS | FOR_S1))
    assert changed.vehicle == own
    empty = service.create_project(CreateProject(name="e", creation_key="e")).project_id
    assert refused(propose, store, "e", **SEAM, only_project=empty) == "no_vehicle"


def test_the_request_of_an_older_client_is_still_the_same(store):
    request = ProposeRule(**FIELDS, idempotency_key="old").model_dump(mode="json")
    assert not {"replaces", "only_project"} & set(request)


WIDTH = {"kind": "seam_width", "gap_mm": 4, "tolerance_mm": 0.5}
JOINT = {"kind": "joint_width", "between": [["frame"], ["bonnet"]], "gap_mm": 3, "tolerance_mm": 1}


@pytest.mark.parametrize("by", ["ai", "person"])
def test_a_rule_for_an_unknown_kind_of_part_is_refused(store, by):
    limits = {"unchecked": None, "limits_basis": "decided"}
    for key, wrong in (("a", {"parts": ["bonnet"]}), ("b", limits | {"check": JOINT})):
        with pytest.raises(DomainError, match="kind bonnet.*front-door, .*hood") as error:
            propose(store, key, by, **wrong)
        assert error.value.code == "unknown_part_kind"
        # A person can want a rule for a part that nothing builds yet, and reads what to do.
        says = "without parts and without a check" in error.value.message
        assert says == ("quality concern" in error.value.message) == (by == "person")
    assert own(store) == []
    propose(store, "a", by, parts=["hood"])  # The refused request took no key.
    change = seen(1, "worse", ChangeRule, **FIELDS, parts=["hood", "bonnet"])
    with pytest.raises(DomainError, match="kind bonnet"):
        store.change(by, "L1", change)
    assert store.book().rules[-1].parts == ["hood"]


def test_a_rule_from_before_the_kinds_were_checked_stays_usable(store, monkeypatch):
    monkeypatch.setattr(ves.rule_store, "must_be_known", lambda *_: None)
    old = propose(store, parts=["bonnet"])
    monkeypatch.undo()
    assert propose(store, parts=["bonnet"]) == old
    changed = store.change("ai", "L1", seen(1, "text", ChangeRule, **FIELDS | {"text": "Other"}))
    assert (changed.version, changed.parts) == (2, ["bonnet"])


def test_every_public_rule_names_known_kinds_only():
    kinds = ves.rule_store.known_kinds()
    assert {"body", "hood", "front-door", "trunk-lid", "panel", "frame", "wheel"} <= kinds
    lists = {name for r in public_rules() if r.check for name, v in r.check if type(v) is list}
    assert lists <= set(ves.rule_store.KIND_LISTS)


def test_an_ai_client_reads_where_another_rule_counts(store):
    server = create_server(store.projects.root)

    def said():
        _, found = asyncio.run(server.call_tool("list_build_rules", {}))
        return {r["rule"]["rule_id"]: r["counts_instead"] for r in found["rules"]}

    assert set(said().values()) == {None}
    more = {"check": WIDTH, "unchecked": None, "limits_basis": "decided"}
    more["replaces"] = {"rule_id": "S1", "version": 1}
    propose(store, "doors", "ai", parts=["front-door"], **more)
    assert said()["S1"] is None  # It is only proposed.
    propose(store, "hood", "person", parts=["hood"], **more)
    assert said()["S1"] == "L2 for the parts hood. For everything else this rule counts"
    propose(store, "all", "person", **more)
    assert said()["S1"] == "L2 for the parts hood; L3 for all parts"
