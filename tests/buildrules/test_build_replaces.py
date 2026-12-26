"""A rule of the data folder that counts instead of a public one."""

import importlib.util

import pytest

from ves.buildrules import book as books
from ves.buildrules.book import Book, RuleError, StaleRule, present
from ves.buildrules.report import Finding, Places, RuleReport, make_report, seen, together
from ves.buildrules.rules import (
    Contradiction,
    Replaces,
    Rule,
    counting,
    public_rules,
    seam_target,
)

S1 = next(r for r in public_rules() if r.rule_id == "S1")
WIDTH = {"kind": "seam_width", "gap_mm": 4, "tolerance_mm": 0.5}
DOOR = {
    "decided_by": "owner",
    "text": "The gap around a front door is 4 mm.",
    "parts": ["front-door"],
    "check": WIDTH,
    "limits_basis": "decided",
    "replaces": {"rule_id": "S1", "version": S1.version},
}


def gap(book, role, vehicle="test-car"):
    return counting(present(book), "S1", role, vehicle).check.gap_mm


def test_the_confirmed_value_counts_for_its_parts_only():
    book, _ = books.add_rule(Book(), "ai", **DOOR)
    assert gap(book, "front-door") == 3  # A proposed rule replaces nothing.
    book, _ = books.confirm_rule(book, "person", "L1", 1)
    assert (gap(book, "front-door"), gap(book, "hood")) == (4, 3)
    wide = DOOR | {"parts": [], "check": WIDTH | {"gap_mm": 5}}
    book, _ = books.add_rule(book, "person", **wide)
    assert (gap(book, "front-door"), gap(book, "hood")) == (4, 5)
    book, _ = books.withdraw_rule(book, "person", "L1")
    assert gap(book, "front-door") == 5
    book, _ = books.withdraw_rule(book, "person", "L2")
    assert (gap(book, "front-door"), gap(book, "hood")) == (3, 3)


def test_a_rule_for_one_vehicle_goes_before_the_others():
    book, _ = books.add_rule(Book(), "person", **DOOR)
    own = DOOR | {"parts": [], "check": WIDTH | {"gap_mm": 6}, "vehicle": "test-car"}
    book, _ = books.add_rule(book, "person", **own)
    assert [gap(book, "front-door", car) for car in ("test-car", "other")] == [6, 4]
    assert [gap(book, "hood", car) for car in ("test-car", "other")] == [6, 3]
    door = own | {"parts": ["front-door"], "check": WIDTH | {"gap_mm": 7}}
    book, _ = books.add_rule(book, "person", **door)
    assert (gap(book, "front-door"), gap(book, "hood")) == (7, 6)
    with pytest.raises(StaleRule, match="L3 replaces S1"):
        books.add_rule(book, "person", **door)
    book, _ = books.add_rule(book, "person", **(door | {"vehicle": "other"}))
    with pytest.raises(RuleError, match="no other confirmed rule L2"):
        books.replace_rule(book, "person", "L1", "L2")


def test_a_contradiction_is_said_and_never_decided():
    rules = [*public_rules(), *(Rule(**DOOR, rule_id=f"L{n}") for n in (1, 2))]
    with pytest.raises(Contradiction, match="L1 and L2 both replace S1"):
        counting(rules, "S1", "front-door", None)
    assert counting(rules, "S1", "hood", None).rule_id == "S1"


def of_doors(front, rear=None, **change):
    """Rules of a data folder: the gap of the front door, and that of the rear door or of all."""
    found = [Rule(**(DOOR | {"check": WIDTH | {"gap_mm": front}}), rule_id="L1")]
    if rear:
        other = {"parts": ["rear-door"], "check": WIDTH | {"gap_mm": rear}} | change
        found.append(Rule(**(DOOR | other), rule_id="L2"))
    return found


def test_the_one_gap_between_two_parts_has_one_target():
    def target(rules, one="front-door", other="rear-door", vehicle="test-car"):
        found = [
            seam_target([*public_rules(), *rules], *roles, vehicle)
            for roles in ((one, other), (other, one))
        ]
        assert found[0] == found[1]  # Both sides ask for the same gap.
        return found[0].gap_mm, [r.rule_id for r in found[0].rules]

    assert target([]) == (3, ["S1"])
    assert target(of_doors(5)) == (5, ["L1"])  # A public rule gives way.
    assert target(of_doors(5), other="body") == (5, ["L1"])
    assert target(of_doors(5), one="hood") == (3, ["S1"])
    assert target(of_doors(5, 3)) == (4, ["L1", "L2"])
    assert target(of_doors(5, 5)) == (5, ["L1"])
    # One for certain parts goes before one for all, and one for this vehicle before both.
    assert target(of_doors(5, 4, parts=[])) == (5, ["L1"])
    assert target(of_doors(5, 6, vehicle="test-car")) == (6, ["L2"])
    assert target(of_doors(5, 6, vehicle="other")) == (5, ["L1"])

    strict = of_doors(5, 3, check=WIDTH | {"gap_mm": 3, "tolerance_mm": 0.2})
    mean = seam_target([*public_rules(), *strict], "front-door", "rear-door", None)
    assert mean.tolerance_mm == 0.2
    assert mean.words == "4 mm, the mean of L1 (5 mm) and L2 (3 mm)"
    twice = [*public_rules(), *(Rule(**DOOR, rule_id=f"L{n}") for n in (1, 2))]
    with pytest.raises(Contradiction, match="L1 and L2 both replace S1"):
        seam_target(twice, "rear-door", "front-door", None)


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_the_gap_between_two_doors_is_measured_against_its_own_target(tmp_path):
    from build123d import Box, Pos
    from test_build_checks import subject

    from ves.buildrules.check import check_build

    def said(rules, between, front=5, rear=3):
        """Two doors beside each other in one opening. X = 0 is the middle of their gap."""
        plate = Box(700, 400, 15)
        half = between / 2
        plate -= Pos(-(200 + half + front) / 2, 0, 0) * Box(200 - half + front, 200 + 2 * front, 99)
        plate -= Pos((200 + half + rear) / 2, 0, 0) * Box(200 - half + rear, 200 + 2 * rear, 99)
        plate -= Box(2 * half + 2, 200 + 2 * min(front, rear), 99)
        door = Box(200 - half, 200, 15)
        shapes = {
            "front": ("front-door", Pos(-(200 + half) / 2, 0, 0) * door),
            "rear": ("rear-door", Pos((200 + half) / 2, 0, 0) * door),
            "body": ("body", plate),
        }
        skin = {"facing": (0, 0, 1), "expected_count": 1}
        places = []
        for name, other, low, high in (("front", "rear", -201, 0), ("rear", "front", 0, 201)):
            box = {"minimum_mm": (low, -101, 7), "maximum_mm": (high, 101, 8)}
            place = {"kind": "seam", "name": f"seam-{name}", "source": "test", "corners": 4}
            place |= {"parts": [name, "body", other], "skin": skin | box, "depth_mm": 5}
            places.append(place)
        report = check_build(subject(tmp_path, shapes, places), tmp_path, Book(rules=rules))
        found = {r.rule_id: r for r in report.results}
        return {n: found[n] for n in ("S1", "L1", "L2") if n in found}

    def wrong(result):
        return {(f.place, tuple(f.parts), round(f.value, 2)) for f in open_ones(result)}

    def open_ones(result):
        return [f for f in result.findings if f.status != "met"]

    # The mean of two rules of the same rank, found from both sides.
    found = said(of_doors(5, 3), 4)
    assert {n: r.status for n, r in found.items() if n != "S1"} == {"L1": "met", "L2": "met"}
    reasons = {f.reason for f in found["L1"].findings if set(f.parts) == {"front", "rear"}}
    assert reasons == {"What counts here is 4 mm, the mean of L1 (5 mm) and L2 (3 mm)"}
    assert {f.reason for f in found["L1"].findings if "body" in f.parts} == {None}
    # Only the shared stretch is wrong if it alone has another width.
    found = said(of_doors(5, 3), 5)
    assert wrong(found["L1"]) == {("seam-front", ("front", "rear"), 5.0)}
    assert wrong(found["L2"]) == {("seam-rear", ("rear", "front"), 5.0)}
    shared = open_ones(found["L2"])[0]
    assert shared.limit == 4.5 and shared.length_mm == pytest.approx(200, abs=5)
    # The public rule gives way, and its own result says which rule counted instead.
    found = said(of_doors(5), 5)
    assert {n: r.status for n, r in found.items()} == {"S1": "met", "L1": "met"}
    assert "5 mm by rule L1" in " ".join(f.reason or "" for f in found["S1"].findings)
    assert wrong(said(of_doors(5), 3)["S1"]) == {("seam-rear", ("rear", "front"), 3.0)}
    # Two rules for the same door are still a contradiction, which leaves the seams open.
    found = said([*of_doors(5, 3), of_doors(5, 3)[1].model_copy(update={"rule_id": "L3"})], 4)
    assert {r.status for r in found.values()} == {"not_checked"}
    (only,) = found["L1"].findings
    assert "L2 and L3 both replace S1" in only.reason


def test_a_wrong_gap_where_the_width_changes_names_both_widths(monkeypatch):
    from ves.buildrules import kernel

    whole = [3.0, 3.0, 3.0, 4.0, None, 5.0, 5.0, 5.0, 6.0, 5.0, 5.0, 5.0]
    beside = {"a": range(4), "b": range(5, 12)}  # A closed line, so the last lies by the first.

    def read(parts, place):
        own = beside[place["parts"][1]] if "|" in place["name"] else range(12)
        places = [
            {"gap_mm": g if i in own else None, "at_mm": (2.0 * i, 0, 0), "length_mm": 2.0}
            for i, g in enumerate(whole)
        ]
        line = {"faults": [], "points": 12, "spacing_mm": 2.0}
        line["gap_smallest"] = {"value": 3.0, "at_mm": (0.0, 0, 0)}
        line["gap_largest"] = {"value": 6.0, "at_mm": (16.0, 0, 0)}
        return {"line": line, "places": places, "kinks": [], "dents": []}

    monkeypatch.setattr(kernel, "seam_line", read)
    limits = {"tolerance_mm": 0.5}
    targets = {"a": {"gap_mm": 3} | limits, "b": {"gap_mm": 5} | limits}
    place = {"name": "s", "parts": ["door", "a", "b"], "targets": targets}
    parts = type("Stand", (), {"wrong": {}})()
    found = kernel.seam_width(parts, [], {"gap_mm": 3} | limits, [place])
    fade, far = (f for f in found if f["status"] == "not_met")
    assert (fade["value"], far["value"]) == (4.0, 6.0)
    assert fade["reason"] == (
        "The width changes here: 3 mm count on this stretch and 5 mm on the next"
    )
    assert "reason" not in far  # In the middle of its stretch nothing changes.
    assert not any("run" in f for f in found)


def test_a_gap_with_an_unclear_neighbour_is_a_doubt(monkeypatch):
    from ves.buildrules import kernel

    def said(alone, extreme=3.0, middle=3.0):
        def read(parts, place):
            if "|" not in place["name"]:
                gaps = [3.0, middle, 5.0]
            elif alone is None:
                return {"reason": "It failed"}
            else:
                gaps = alone[place["parts"][1]]
            places = [
                {"gap_mm": g, "at_mm": (2.0 * i, 0, 0), "length_mm": 2.0}
                for i, g in enumerate(gaps)
            ]
            line = {"faults": [], "points": 3, "spacing_mm": 2.0}
            line["gap_smallest"] = {"value": extreme, "at_mm": (3.0, 0, 0)}
            line["gap_largest"] = {"value": 5.0, "at_mm": (4.0, 0, 0)}
            return {"line": line, "places": places, "kinks": [], "dents": []}

        monkeypatch.setattr(kernel, "seam_line", read)
        limits = {"tolerance_mm": 0.5}
        targets = {"a": {"gap_mm": 3} | limits, "b": {"gap_mm": 5} | limits}
        place = {"name": "s", "parts": ["door", "a", "b"], "targets": targets}
        parts = type("Stand", (), {"wrong": {}})()
        found = kernel.seam_width(parts, [], {"gap_mm": 3} | limits, [place])
        return [f for f in found if f["status"] != "met"]

    clear = {"a": [3.0, 3.0, None], "b": [None, 9.0, 5.0]}
    assert said(clear) == []
    (one,) = said(clear | {"a": [3.0, 8.0, None]})  # The second place fits neither.
    assert one["status"] == "not_checked" and "not clear which part" in one["reason"]
    assert {f["status"] for f in said(None)} == {"not_checked"}
    # Between the last place beside one part and the first beside the other one of them has to fit.
    assert said(clear, extreme=2.8) == []
    assert [f["status"] for f in said(clear, extreme=1.0)] == ["not_checked"]


def test_a_replacement_never_switches_a_check_off():
    for change, message in (
        ({"check": {"kind": "valid_solid"}}, "same kind"),
        ({"check": None, "limits_basis": None, "unchecked": "By eye."}, "same kind"),
        ({"replaces": {"rule_id": "S99", "version": 1}}, "no public rule"),
        (
            {"replaces": {"rule_id": "S5", "version": 1}, "check": {"kind": "no_shared_volume"}},
            "several parts",
        ),
    ):
        with pytest.raises(RuleError, match=message):
            books.add_rule(Book(), "person", **(DOOR | change))
    for change in ({"replaces": {"rule_id": "L2", "version": 1}}, {"rule_id": "S1"}):
        with pytest.raises(ValueError, match="only a public one"):
            Rule(**({"rule_id": "L1"} | DOOR | change))


def test_two_rules_cannot_count_for_the_same_parts():
    book, _ = books.add_rule(Book(), "person", **DOOR)
    both = DOOR | {"parts": ["rear-door", "front-door"]}
    with pytest.raises(StaleRule, match="L1 replaces S1"):
        books.add_rule(book, "person", **both)
    book, _ = books.add_rule(book, "ai", **both)
    with pytest.raises(StaleRule, match="L1 replaces S1"):
        books.confirm_rule(book, "person", "L2", 1)
    book, _ = books.add_rule(book, "person", **(DOOR | {"parts": ["rear-door"]}))
    with pytest.raises(StaleRule, match="L1 replaces S1"):
        books.change_rule(book, "person", "L3", parts=["front-door"])


def test_a_public_rule_that_changed_since_has_to_be_read_again(monkeypatch):
    book, _ = books.add_rule(Book(), "ai", **DOOR)
    newer = [r.model_copy(update={"version": r.version + 1}) for r in public_rules()]
    monkeypatch.setattr(books, "public_rules", lambda: newer)
    with pytest.raises(StaleRule, match="S1 has changed"):
        books.confirm_rule(book, "person", "L1", 1)


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_each_seam_is_measured_against_the_rule_that_counts(tmp_path):
    from build123d import Pos
    from test_build_checks import subject
    from test_build_lines import SEAM, SKIN, lid_in_plate

    from ves.buildrules.check import check_build

    def seams(rules, roles=("front-door", "hood"), start=None):
        """Two panels, each with a gap of 4 mm; the second lies a metre further along X."""
        shapes, places = {}, []
        for i, role in enumerate(roles):
            made = lid_in_plate(gap=4)
            shapes[f"p{i}"] = (role, Pos(1000 * i, 0, 0) * made["lid"])
            shapes[f"around{i}"] = ("body", Pos(1000 * i, 0, 0) * made["plate"])
            skin = dict(SKIN)
            for end in ("minimum_mm", "maximum_mm"):
                skin[end] = (SKIN[end][0] + 1000 * i, *SKIN[end][1:])
            change = {"name": f"seam{i}", "parts": [f"p{i}", f"around{i}"], "skin": skin}
            places.append(type(SEAM)(**(SEAM.model_dump() | change)))
        book = start or Book()
        for rule in rules:
            book, _ = books.add_rule(book, "person", **rule)
        report = check_build(subject(tmp_path, shapes, places), tmp_path, book)
        found = {r.rule_id: r for r in report.results}
        return {
            name: (found[name].status, {f.place for f in found[name].findings})
            for name in ("S1", "L1", "L2")
            if name in found
        }, found

    both = {"seam0", "seam1"}
    assert seams([])[0] == {"S1": ("not_met", both)}
    said, found = seams([DOOR])
    assert said == {"S1": ("not_met", {"seam1"}), "L1": ("met", {"seam0"})}
    assert (found["L1"].replaces, found["S1"].replaces) == (
        Replaces(rule_id="S1", version=S1.version),
        None,
    )
    assert seams([DOOR], ["front-door"])[0] == {"L1": ("met", {"seam0"})}
    everywhere = DOOR | {"parts": []}
    assert seams([everywhere])[0] == {"L1": ("met", both)}
    narrow = DOOR | {"check": WIDTH | {"gap_mm": 2}}
    assert seams([everywhere, narrow])[0] == {
        "L1": ("met", {"seam1"}),
        "L2": ("not_met", {"seam0"}),
    }
    beside = {k: v for k, v in DOOR.items() if k != "replaces"}
    assert seams([beside])[0] == {"S1": ("not_met", both), "L1": ("met", {"seam0"})}
    car = everywhere | {"vehicle": "test-car", "check": WIDTH | {"gap_mm": 2}}
    assert seams([DOOR, car])[0] == {"L2": ("not_met", both)}
    assert seams([car | {"vehicle": "other"}])[0] == {"S1": ("not_met", both)}
    two = Book(rules=[Rule(**DOOR, rule_id=f"L{n}") for n in (1, 2)])
    said, found = seams([], start=two)
    assert {status for status, _ in said.values()} == {"not_checked"} and len(said) == 3
    assert "both replace S1" in found["L1"].findings[0].reason


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_a_check_of_pairs_is_replaced_as_a_whole(tmp_path):
    from test_build_checks import box, subject

    from ves.buildrules.check import check_build

    shapes = {
        "a": ("body", box((0, 100), (0, 100), (0, 100))),
        "b": ("frame", box((95, 200), (0, 10), (0, 10))),  # They share 500 mm3.
    }
    version = next(r.version for r in public_rules() if r.rule_id == "S5")
    book = Book()
    for noise, vehicle in ((1000, None), (100, "test-car")):
        check = {"kind": "no_shared_volume", "noise_mm3": noise}
        change = {"parts": [], "check": check, "vehicle": vehicle}
        change["replaces"] = {"rule_id": "S5", "version": version}
        book, _ = books.add_rule(book, "person", **(DOOR | change))
        report = check_build(subject(tmp_path, shapes), tmp_path, book)
        found = {r.rule_id: r.status for r in report.results}
        assert "S5" not in found and len({"L1", "L2"} & set(found)) == 1
    assert found["L2"] == "not_met"


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_a_rule_of_pairs_for_one_kind_of_part_looks_at_all_others(tmp_path):
    from test_build_checks import box, subject

    from ves.buildrules.check import check_build

    shapes = {
        "body": ("body", box((0, 1000), (0, 500), (0, 300))),
        "frame": ("frame", box((50, 950), (50, 450), (-60, 40))),  # 40 mm high in the body.
        "lid": ("lid", box((0, 100), (0, 100), (1000, 1010))),
    }
    check, book = {"kind": "no_shared_volume", "noise_mm3": 100}, Book()
    for parts in (["frame"], ["lid"], ["fender"]):
        change = {"parts": parts, "check": check, "replaces": None}
        book, _ = books.add_rule(book, "person", **(DOOR | change))

    def found(some):
        made = subject(tmp_path, {name: shapes[name] for name in some})
        return {r.rule_id: r for r in check_build(made, tmp_path, book).results}

    all_three = found(shapes)
    (overlap,) = [f for f in all_three["L1"].findings if f.status == "not_met"]
    assert overlap.parts == ["body", "frame"] and overlap.value == pytest.approx(14_400_000)
    assert "of 2 pairs" in all_three["L1"].findings[-1].reason
    # A person who meant only the frame against the body reads here that it was every part.
    said = "Each part of the kind frame with every other part: "
    assert all_three["L1"].findings[-1].reason.startswith(said)
    assert all_three["L2"].status == "met" and "of 2 pairs" in all_three["L2"].findings[0].reason
    assert all_three["S5"].status == "not_met"
    assert "of the kind" not in all_three["S5"].findings[-1].reason
    assert all_three["L3"].status == "not_checked"  # There is no such part.
    alone = found(["frame"])  # Nothing to compare is no pass.
    assert {alone[rule].status for rule in ("L1", "S5")} == {"not_checked"}


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_a_place_that_was_left_out_lets_no_rule_pass(tmp_path):
    from test_build_checks import subject
    from test_build_lines import SEAM, lid_in_plate

    from ves.buildrules.check import check_build
    from ves.buildrules.subject import Subject

    made = lid_in_plate()
    whole = subject(
        tmp_path, {"lid": ("hood", made["lid"]), "plate": ("body", made["plate"])}, [SEAM]
    )

    def said(book=None, **change):
        one = {"kind": "seam", "name": "other", "reason": "its line has a hole"} | change
        gone = Subject(**(whole.model_dump() | {"left_out": [one]}))
        found = check_build(gone, tmp_path, book).results
        return {r.rule_id: r for r in found if r.rule_id in ("S1", "S2", "L1", "B7")}

    assert {r.status for r in check_build(whole, tmp_path).results if r.rule_id == "S1"} == {"met"}
    for change in ({"parts": ["lid", "plate"]}, {}):
        found = said(**change)
        assert (found["S1"].status, found["S2"].status) == ("not_checked", "not_checked")
        assert sorted((f.place, f.status) for f in found["S1"].findings)[-1] == (
            "other",
            "not_checked",
        )
        assert any(f.status == "met" and f.place == "lid" for f in found["S1"].findings)
        assert any("its line has a hole" in (f.reason or "") for f in found["S1"].findings)
    only = said(kind="pillar")["B7"]
    assert "its line has a hole" in only.findings[0].reason
    door = {k: v for k, v in DOOR.items() if k != "replaces"} | {"parts": ["hood"]}
    book, _ = books.add_rule(Book(), "person", **door)
    of_body = said(book, parts=["plate"])  # Not a seam of the hood, so L1 is not about it.
    assert "other" not in {f.place for f in of_body["L1"].findings}
    assert of_body["S1"].status == "not_checked"
    with pytest.raises(ValueError, match="its own name"):
        said(name="lid")
    with pytest.raises(ValueError, match="unknown part"):
        said(parts=["nobody"])


def test_the_report_names_the_places_that_nobody_measured(tmp_path, monkeypatch):
    """Three doors that could not be measured must not hide behind "0 not met"."""
    from test_build_checks import subject
    from test_build_lines import SEAM, lid_in_plate

    from ves.buildrules.check import check_build
    from ves.buildrules.subject import Subject

    made = lid_in_plate()
    parts = {"lid": ("hood", made["lid"]), "plate": ("body", made["plate"])}
    wrong = SEAM.model_dump()
    wrong |= {"name": "wrong", "skin": wrong["skin"] | {"expected_count": 7}}
    whole = subject(tmp_path, parts, [SEAM, wrong])

    def looked(build, book=None):
        report = check_build(build, tmp_path, book)
        every = {r.rule_id: r.places for r in report.results}
        named = [*report.places.partly, *report.places.not_measured]
        assert [p.name for p in report.open_places] == named  # Here none is open only partly.
        return every | {"all": report.places}, {p.name: p for p in report.open_places}

    found, still = looked(whole)
    expected = Places(measured=["lid"], not_measured=["wrong"])
    assert found["S1"] == found["S2"] == found["all"] == expected
    assert (still["wrong"].kind, still["wrong"].parts) == ("seam", ["lid", "plate"])
    assert "expected 7" in still["wrong"].reason
    assert found["S5"] is None  # It looks at pairs of parts.
    assert found["B7"] == Places()  # The build states no pillar.

    crease = {"name": "crease", "source": "drawing", "part": "lid", "form": "crease"}
    crease |= {"kind": "line", "points": [(0, 0, 0), (9, 0, 0)], "outward": (0, 0, 1)}
    more = {
        "places": [SEAM, wrong, crease],
        "left_out": [
            {"kind": "seam", "name": "other", "parts": ["lid"], "reason": "its line has a hole"},
            {"kind": "line", "name": "ridge", "reason": "it was not drawn"},
        ],
    }
    found, still = looked(Subject(**(whole.model_dump() | more)))
    assert found["S1"].not_measured == ["wrong", "other"]
    assert found["all"].not_measured == ["wrong", "crease", "other", "ridge"]
    assert (still["crease"].parts, still["crease"].reason) == (["lid"], "No rule looks there yet")
    assert (still["other"].parts, still["other"].reason) == (["lid"], "its line has a hole")
    assert still["ridge"].reason == "it was not drawn"

    door = {k: v for k, v in DOOR.items() if k != "replaces"} | {"parts": ["front-door"]}
    book, _ = books.add_rule(Book(), "person", **door)
    assert looked(whole, book)[0]["L1"] == Places()  # Neither seam is that of a front door.

    monkeypatch.setattr(
        "ves.buildrules.check.run_shares",
        lambda _m, _n, cut, *_: [
            {
                "answers": [
                    {
                        "piece": piece["piece"],
                        "findings": [
                            {"status": "not_checked", "reason": "The check failed: KeyError"}
                        ],
                        "tally": None,
                    }
                    for piece in share["asked"]
                ]
            }
            for share in cut
        ],
    )
    found, still = looked(whole)
    assert found["all"].not_measured == ["lid", "wrong"]
    assert still["lid"].reason == "The check failed: KeyError"


def test_how_far_a_place_was_measured():
    def said(place, *states):
        return [
            Finding(status=s, place=place, reason="why" if s == "not_checked" else None)
            for s in states
        ]

    found = said("a", "met") + said("b", "not_met", "not_checked") + said("c", "not_checked")
    names = ["a", "b", "c", "nobody"]
    first = seen(found, names)
    assert list(first.values()) == ["measured", "partly", "not_measured", "not_measured"]
    unread = [Finding(status="not_checked", reason="A part could not be read")]
    assert list(seen(found + unread, names).values())[0] == "partly"
    second = seen(said("a", "not_checked"), ["a"])
    assert together([first, second], ["a", "b", "c", "far"])["a"] == "partly"
    assert together([first], ["far"]) == {"far": "not_measured"}


def test_numbers_and_names_of_open_places_agree():
    whole = make_report("test-car", [], public_rules(), {}, planned=[]).model_dump()
    one = {"name": "a", "kind": "seam", "reason": "why"}
    RuleReport(**(whole | {"places": {"partly": ["a"]}, "open_places": [one]}))
    for change in ({"places": {"partly": ["a"]}}, {"open_places": [one]}):
        with pytest.raises(ValueError, match="named with its reason"):
            RuleReport(**(whole | change))


def test_a_rule_is_not_met_while_a_place_was_not_measured():
    met = {"S1": [Finding(status="met", place="a")]}
    made = make_report("test-car", [], public_rules(), met, looked={"S1": {"a": "measured"}})
    assert next(r for r in made.results if r.rule_id == "S1").status == "met"
    with pytest.raises(ValueError, match="all its places"):
        make_report(
            "test-car", [], public_rules(), met, looked={"S1": {"a": "measured", "b": "partly"}}
        )


def test_a_long_reason_of_the_build_does_not_lose_the_report(tmp_path):
    from test_build_checks import subject
    from test_build_lines import SEAM, lid_in_plate

    from ves.buildrules.check import check_build
    from ves.buildrules.subject import Subject

    plate = subject(tmp_path, {"plate": ("body", lid_in_plate()["plate"])}).model_dump()
    long = "x" * 2000
    plate["missing"] = [{"name": "lid", "role": "hood", "reason": long}]
    plate["left_out"] = [{"kind": "seam", "name": "gone", "parts": ["lid"], "reason": long}]
    report = check_build(Subject(**(plate | {"places": [SEAM]})), tmp_path)
    found = {r.rule_id: r for r in report.results}
    assert found["S6"].status == "not_met"
    for rule_id, start in (("S1", "The build could not say"), ("S6", "It was planned")):
        reasons = [f.reason for f in found[rule_id].findings if f.reason]
        assert any(r.startswith(start) and r.endswith("\u2026") for r in reasons)


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_the_thickness_of_a_sheet_can_be_replaced_for_one_part(tmp_path):
    from build123d import Box
    from test_build_checks import subject

    from ves.buildrules.check import check_build

    public = next(r for r in public_rules() if r.rule_id == "S4")
    check = public.check.model_dump() | {"thick_mm": 2}
    change = {"parts": ["hood"], "check": check, "text": "The hood is 2 mm."}
    change["replaces"] = {"rule_id": "S4", "version": public.version}
    book, _ = books.add_rule(Book(), "person", **(DOOR | change))
    shapes = {"lid": ("hood", Box(200, 200, 2)), "door": ("front-door", Box(200, 200, 1))}
    report = check_build(subject(tmp_path, shapes), tmp_path, book)
    found = {r.rule_id: r for r in report.results}
    for rule_id, part in (("L1", "lid"), ("S4", "door")):
        assert found[rule_id].status == "met", found[rule_id].findings
        assert {n for f in found[rule_id].findings for n in f.parts} == {part}
