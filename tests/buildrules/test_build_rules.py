"""The rules as data, what a data folder adds, and the report. No CAD kernel is needed."""

import json
import tempfile
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from ves.buildrules import book as books
from ves.buildrules.book import Book, Deviation, RuleError
from ves.buildrules.report import CheckedPart, Finding, RuleReport, make_report, said
from ves.buildrules.rules import Rule, page_rules, public_history, public_rules

PAGE = Path(__file__).parents[2] / "docs" / "vehicle-build-rules.md"
ONE, TWO = UUID(int=1), UUID(int=2)
NEW = {"decided_by": "owner", "text": "Door handles lie flush.", "unchecked": "A person looks"}
DAY, LATER = date(2026, 12, 24), date(2026, 12, 28)


def test_the_public_rules_equal_the_page():
    page = page_rules(PAGE.read_text("utf-8"))
    rules = {r.rule_id: r for r in public_rules()}
    assert list(rules) == list(page)
    for rule_id, (text, check) in page.items():
        assert (rules[rule_id].text, rules[rule_id].check_text) == (text, check)
        assert rules[rule_id].decided_by == ("owner" if "(owner" in text else "team")
        assert rules[rule_id].state == "active"


def test_a_public_rule_cannot_change_without_a_new_version():
    history = public_history()
    for rule in public_rules():
        assert len(history[rule.rule_id]) == rule.version
        assert history[rule.rule_id][-1] == rule.digest()


def test_the_page_is_read_strictly():
    assert page_rules("| ID | Rule |\n| --- | --- |\n| T1 | One. |") == {"T1": ("One.", None)}
    with pytest.raises(ValueError, match="B1 twice"):
        page_rules("| B1 | One. | Look. |\n| B1 | Two. | Look. |")
    with pytest.raises(ValueError, match="too many"):
        page_rules("| B1 | One. | Look. | More. |")


@pytest.mark.parametrize(
    "change",
    (
        {"unchecked": None},
        {"check": {"kind": "valid_solid"}},
        {"limits_basis": "decided"},
        {"state": "replaced"},
        {"replaced_by": "B1"},
        {"rule_id": "L0"},
        {"unchecked": None, "limits_basis": "decided", "check": {"kind": "python", "code": "1"}},
        {
            "unchecked": None,
            "limits_basis": "decided",
            "check": {"kind": "seam_width", "gap_mm": 3, "tolerance_mm": float("nan")},
        },
    ),
)
def test_rules_that_make_no_sense_are_refused(change):
    Rule(**NEW, rule_id="L1")
    with pytest.raises(ValidationError):
        Rule(**(NEW | {"rule_id": "L1"} | change))


def test_what_an_ai_adds_waits_for_a_person():
    book, rule = books.add_rule(Book(), "ai", **NEW)
    assert (rule.rule_id, rule.version, rule.state) == ("L1", 1, "proposed")
    book, rule = books.change_rule(book, "ai", "L1", text="Door handles lie flush with the skin.")
    assert (rule.version, rule.state) == (2, "proposed")
    with pytest.raises(RuleError, match="Only a person"):
        books.confirm_rule(book, "ai", "L1", 2)
    with pytest.raises(RuleError, match="Read version 2 first"):
        books.confirm_rule(book, "person", "L1", 1)  # The text that the person has read.
    book, rule = books.confirm_rule(book, "person", "L1", 2)
    assert (rule.version, rule.state) == (3, "active")
    with pytest.raises(RuleError, match="Only a person"):
        books.change_rule(book, "ai", "L1", text="Anything goes.")
    with pytest.raises(RuleError, match="Only a person"):
        books.change_rule(book, "mcp", "L1", text="Anything goes.")
    with pytest.raises(RuleError, match="not proposed"):
        books.confirm_rule(book, "person", "L1", 3)
    assert [r.version for r in book.rules] == [1, 2, 3]
    assert books.present(book)[-1] == rule


def test_a_change_cannot_touch_number_and_state():
    book, _ = books.add_rule(Book(), "person", **NEW)
    for change in ({"state": "active"}, {"version": 7}, {"rule_id": "L9"}):
        with pytest.raises((RuleError, TypeError)):
            books.change_rule(book, "person", **({"rule_id": "L1"} | change))
    for rule_id in ("B1", "L2"):
        with pytest.raises(RuleError, match="no rule"):
            books.change_rule(book, "person", rule_id, text="Other.")


def test_a_local_rule_ends_when_the_page_has_it():
    book, _ = books.add_rule(Book(), "person", **NEW)
    for wrong in ("L1", "B99"):
        with pytest.raises(RuleError, match="no other confirmed rule"):
            books.replace_rule(book, "person", "L1", wrong)
    waiting, _ = books.add_rule(book, "ai", **NEW)
    with pytest.raises(RuleError, match="no other confirmed rule L2"):
        books.replace_rule(waiting, "person", "L1", "L2")
    book, _ = books.replace_rule(book, "person", "L1", "S2")
    assert "L1" not in {r.rule_id for r in books.present(book)}
    with pytest.raises(RuleError, match="replaced by S2"):
        books.change_rule(book, "person", "L1", text="Other.")
    book, rule = books.add_rule(book, "person", **NEW)
    assert rule.rule_id == "L2"  # A number is never used twice.


@pytest.mark.parametrize("by", ("ai", "person"))
def test_a_person_can_withdraw_a_rule(by):
    book, rule = books.add_rule(Book(), by, **NEW)
    with pytest.raises(RuleError, match="Only a person"):
        books.withdraw_rule(book, "ai", "L1")
    book, gone = books.withdraw_rule(book, "person", "L1")
    assert (gone.version, gone.state, gone.text) == (2, "withdrawn", rule.text)
    assert "L1" not in {r.rule_id for r in books.present(book)}
    for change in (
        lambda: books.withdraw_rule(book, "person", "L1"),
        lambda: books.confirm_rule(book, "person", "L1", 2),
        lambda: books.change_rule(book, "person", "L1", text="Other."),
        lambda: books.replace_rule(book, "person", "L1", "S2"),
    ):
        with pytest.raises(RuleError, match="L1 was withdrawn"):
            change()
    with pytest.raises(RuleError, match="no rule S1 of this data folder"):
        books.withdraw_rule(book, "person", "S1")
    assert books.add_rule(book, "person", **NEW)[1].rule_id == "L2"


def test_a_rule_keeps_its_kind_of_check():
    book, _ = books.add_rule(Book(), "person", **NEW)
    seam_check = {"kind": "seam_width", "gap_mm": 4, "tolerance_mm": 0.5}
    given = {"unchecked": None, "limits_basis": "decided"}
    book, _ = books.change_rule(book, "person", "L1", check=seam_check, **given)
    wider = seam_check | {"gap_mm": 5}
    book, rule = books.change_rule(book, "person", "L1", check=wider)
    assert (rule.version, rule.check.gap_mm) == (3, 5)
    for change in (
        {"check": {"kind": "valid_solid"}},
        {"check": None, "limits_basis": None, "unchecked": "A person looks"},
    ):
        with pytest.raises(RuleError, match="keeps its kind"):
            books.change_rule(book, "person", "L1", **change)


def test_a_book_keeps_every_version_and_no_public_rule():
    rule = Rule(**NEW, rule_id="L1")
    for rules in (
        [rule, rule],
        [rule.model_copy(update={"version": 2}), rule],
        [rule.model_copy(update={"rule_id": "B1"})],
    ):
        with pytest.raises(ValidationError):
            Book(rules=rules)


def test_entries_that_a_store_could_not_read_do_not_hide_the_others():
    rule = Rule(**NEW, rule_id="L4", version=3)
    lost = Deviation(
        deviation_id=ONE, vehicle="test-car", rule_id="L2", rule_version=1, reason="Lost",
        decided_by="owner", on=DAY,
    )  # fmt: skip
    book = Book(rules=[rule], deviations=[lost])
    assert books.present(book)[-1] == rule
    assert books.accepted(book, "test-car") == [lost]
    assert books.change_rule(book, "person", "L4", text="Other.")[1].version == 4
    assert books.add_rule(book, "person", **NEW)[1].rule_id == "L5"
    assert books.add_rule(book, "person", first_free=9, **NEW)[1].rule_id == "L9"
    assert books.add_rule(book, "person", first_free=2, **NEW)[1].rule_id == "L5"


def accepted(book, by="person", **change):
    fields = {
        "deviation_id": ONE, "vehicle": "test-car", "rule_id": "S1", "rule_version": 1,
        "place": "hood-seam", "parts": ["body", "hood"], "value": 3.8, "reason": "Fits the art",
        "decided_by": "owner", "on": DAY,
    }  # fmt: skip
    return books.accept(book, by, **(fields | change))


def seam(value, limit=3.5, **change):
    status = "not_met" if value > limit else "met"
    data = {"status": status, "place": "hood-seam", "parts": ["hood", "body"], "value": value}
    return Finding(**(data | {"unit": "mm", "limit": limit} | change))


def part(name, digit="0"):
    return CheckedPart(name=name, role=name, sha256="sha256:" + digit * 64)


PARTS = [part("hood"), part("body", "1")]


def report(book, *findings, parts=PARTS, vehicle="test-car", rule_id="S1"):
    deviations = books.accepted(book, vehicle)
    made = make_report(vehicle, parts, books.present(book), {rule_id: findings}, deviations)
    assert RuleReport.model_validate_json(made.model_dump_json()) == made
    return next(r for r in made.results if r.rule_id == rule_id), made


def test_an_accepted_deviation_covers_its_own_place_up_to_its_value():
    book, _ = accepted(Book())
    result, made = report(book, seam(3.8))
    assert result.status == "not_met"  # Accepted is not the same as met.
    assert (result.findings[0].accepted.deviation_id, result.findings[0].accepted.version) == (
        ONE,
        1,
    )
    assert made.counts()["accepted"] == 1
    assert report(book, seam(3.6))[0].findings[0].accepted
    for other in (seam(3.9), seam(3.8, place="trunk-seam"), seam(3.8, parts=["body", "door"])):
        assert report(book, other)[0].findings[0].accepted is None
    assert report(book, seam(3.8), vehicle="other-car")[0].findings[0].accepted is None
    result, made = report(book, seam(3.8), seam(4.2, place="trunk-seam"))
    assert made.counts()["accepted"] == 0  # One place is still open.
    unknown = Finding(status="not_checked", reason="No place is stated")
    assert report(book, seam(3.8), unknown)[1].counts()["accepted"] == 0


def test_a_value_can_be_worse_when_it_is_lower():
    book, _ = accepted(Book(), value=2.2)
    low = {"status": "not_met", "limit": 2.5, "worse": "lower"}
    assert report(book, seam(2.3, **low))[0].findings[0].accepted
    assert report(book, seam(2.1, **low))[0].findings[0].accepted is None


def test_deviations_are_confirmed_and_withdrawn_by_a_person():
    book, found = accepted(Book(), by="ai")
    assert found.state == "proposed"
    assert report(book, seam(3.8))[0].findings[0].accepted is None
    with pytest.raises(RuleError, match="Only a person"):
        books.settle(book, "ai", ONE, 1, "active", DAY)
    with pytest.raises(RuleError, match="Read version 1 first"):
        books.settle(book, "person", ONE, 2, "active", DAY)
    book, _ = books.settle(book, "person", ONE, 1, "active", DAY)
    assert report(book, seam(3.8))[0].findings[0].accepted.version == 2
    book, _ = books.settle(book, "person", ONE, 2, "withdrawn", LATER, "The seam was corrected")
    assert book.deviations[-1].on == LATER
    assert report(book, seam(3.8))[0].findings[0].accepted is None
    with pytest.raises(RuleError, match="withdrawn"):
        books.settle(book, "person", ONE, 3, "active", DAY)
    assert len(book.deviations) == 3
    with pytest.raises(RuleError, match="there already"):
        accepted(book)
    for change in ({"rule_id": "B99"}, {"rule_version": 2}):
        with pytest.raises(RuleError, match="no rule"):
            accepted(book, deviation_id=TWO, **change)


def test_only_what_is_in_force_for_this_vehicle_covers_a_finding():
    """Also if the caller hands over every deviation there is."""
    active, _ = accepted(Book())
    proposed, _ = accepted(Book(), by="ai")
    gone, _ = books.settle(active, "person", ONE, 1, "withdrawn", LATER)
    for deviations, vehicle, covered in (
        (active.deviations, "test-car", True),
        (active.deviations, "other-car", False),
        (proposed.deviations, "test-car", False),
        (gone.deviations, "test-car", False),
        (gone.deviations[::-1], "test-car", False),
    ):
        made = make_report(vehicle, PARTS, public_rules(), {"S1": [seam(3.8)]}, deviations)
        result = next(r for r in made.results if r.rule_id == "S1")
        assert (result.findings[0].accepted is not None) == covered


def test_an_accepted_fault_does_not_cover_one_elsewhere():
    def shared(x, value):
        return Finding(status="not_met", parts=["hood", "body"], value=value, unit="mm3",
                       limit=10, at_mm=(x, 0, 500))  # fmt: skip

    book, _ = accepted(Book(), rule_id="S5", **said(shared(1000, 500), PARTS))
    for x, value, covered in ((1000, 499, True), (1040, 500, True), (1060, 499, False),
                              (-2000, 499, False), (1000, 501, False)):  # fmt: skip
        found = report(book, shared(x, value), rule_id="S5")[0].findings[0]
        assert (found.accepted is not None) == covered


def test_a_fault_without_a_value_is_covered_only_if_it_is_the_same():
    def fault(words, at=None):
        return Finding(status="not_met", parts=["body"], reason=words, at_mm=at)

    small = fault("One small open edge")
    book, _ = accepted(Book(), rule_id="S6", **said(small, PARTS))
    changed = [part("hood"), part("body", "2")]
    other_hood = [part("hood", "3"), part("body", "1")]
    for finding, parts, covered in (
        (small, PARTS, True),
        (small, other_hood, True),
        (small, changed, False),  # The same words, but perhaps another fault.
        (fault("It has no solid"), PARTS, False),
    ):
        found = report(book, finding, rule_id="S6", parts=parts)[0].findings[0]
        assert (found.accepted is not None) == covered
    book, _ = accepted(Book(), rule_id="S6", **said(fault("Open", (0, 0, 0)), PARTS))
    for at, covered in (((0, 0, 20), True), ((0, 0, 90), False), (None, False)):
        found = report(book, fault("Open", at), rule_id="S6", parts=changed)[0].findings[0]
        assert (found.accepted is not None) == covered


def test_a_value_without_a_place_is_covered_only_in_the_same_files():
    def shared(value):
        return Finding(status="not_met", parts=["hood", "body"], value=value, unit="mm3", limit=10)

    book, _ = accepted(Book(), rule_id="S5", **said(shared(500), PARTS))
    changed = [part("hood"), part("body", "2")]
    for parts, value, covered in ((PARTS, 499, True), (PARTS, 501, False), (changed, 499, False)):
        found = report(book, shared(value), rule_id="S5", parts=parts)[0].findings[0]
        assert (found.accepted is not None) == covered


def test_a_status_follows_from_the_value():
    for value, limit, worse, status in (
        (500, 10, "higher", "met"), (5, 10, "higher", "not_met"),
        (2, 2.5, "lower", "met"), (3, 2.5, "lower", "not_met"),
    ):  # fmt: skip
        with pytest.raises(ValidationError, match="does not follow"):
            Finding(status=status, value=value, unit="mm", limit=limit, worse=worse)
    Finding(status="met", value=10, unit="mm", limit=10)


def test_a_changed_rule_has_to_be_accepted_again():
    book, _ = books.add_rule(Book(), "person", **NEW)
    place = {"rule_id": "L1", "place": None, "parts": [], "value": None}
    wrong = Finding(status="not_met", reason="The handle stands out")
    book, _ = accepted(book, **(place | said(wrong, PARTS)))
    assert report(book, wrong, rule_id="L1")[0].findings[0].accepted
    book, _ = books.change_rule(book, "person", "L1", text="Door handles lie 1 mm deep.")
    result, _ = report(book, wrong, rule_id="L1")
    assert (result.version, result.findings[0].accepted) == (2, None)


def test_every_rule_has_a_result_and_says_why_it_was_not_checked():
    result, made = report(Book(), seam(3.0))
    assert (result.status, result.version, result.limits_basis) == ("met", 1, "proposed")
    assert [r.rule_id for r in made.results] == [r.rule_id for r in public_rules()]
    others = [r for r in made.results if r.rule_id != "S1"]
    assert all(r.status == "not_checked" and r.findings[0].reason for r in others)
    assert made.counts() == {"met": 1, "not_met": 0, "not_checked": len(others), "accepted": 0}
    unknown = Finding(status="not_checked", reason="No place is stated")
    assert report(Book(), seam(3.0), unknown)[0].status == "not_checked"
    assert report(Book(), seam(4.0), unknown)[0].status == "not_met"
    with pytest.raises(ValueError, match="B99"):
        make_report("test-car", [], public_rules(), {"B99": [unknown]})


def test_a_report_tells_which_rules_were_used():
    book, _ = books.add_rule(Book(), "ai", **NEW)
    _, before = report(Book(), seam(3.0))
    _, after = report(book, seam(3.0))
    assert before.rules_sha256 != after.rules_sha256
    assert after.results[-1].proposed
    changed = json.loads(before.model_dump_json())
    changed["results"][-1]["status"] = "met"
    with pytest.raises(ValidationError, match="follows from"):
        RuleReport.model_validate(changed)


@pytest.fixture
def folder():
    """Outside this checkout, where the tests of CI keep their files."""
    with tempfile.TemporaryDirectory(prefix="ves-rules-") as name:
        yield Path(name)


def test_the_book_is_kept_in_the_data_folder_only(folder):
    empty = Book()
    assert books.load(folder) == empty
    book, _ = books.add_rule(empty, "person", **NEW)
    books.save(folder, empty, book)
    assert books.load(folder) == book
    with pytest.raises(RuleError, match="Somebody else"):
        books.save(folder, empty, book)
    with pytest.raises(RuleError, match="never changed"):
        books.save(folder, book, empty)
    (folder / "checkout" / ".git").mkdir(parents=True)
    with pytest.raises(RuleError, match="Git checkout"):
        books.save(folder / "checkout" / "data", empty, book)
    (folder / books.FILE).write_text("{", "utf-8")
    with pytest.raises(RuleError, match="cannot be read"):
        books.load(folder)
