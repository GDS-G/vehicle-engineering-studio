"""The measuring is cut into shares. What counts is that nothing gets lost or changes with it."""

import copy
import hashlib

import pytest
from build123d import Box, Pos, export_brep

from ves.buildrules import check, kernel
from ves.buildrules.shares import MOST_SHARES, joined, shares
from ves.buildrules.subject import Subject, SubjectPart
from ves.cad.report import CadError
from ves.generators import measure

NOISE = {"kind": "no_shared_volume", "noise_mm3": 10}


def asked(rule_id, kind, parts=(), places=(), **more):
    own = {"rule_id": rule_id, "parts": list(parts), "places": list(places)}
    return own | {"check": {"kind": kind} | more}


def request(names, *rules):
    parts = [{"name": n, "role": "body", "file": f"{n}.brep", "wrong": None} for n in names]
    return {"parts": parts, "missing": [], "asked": list(rules)}


def answered(cut):
    """What a process would say to each piece: its number."""
    return [
        {
            "answers": [
                {"piece": p["piece"], "findings": [{"piece": p["piece"]}], "tally": None}
                for p in own["asked"]
            ]
        }
        for own in cut
    ]


def test_all_rules_about_one_edge_are_in_one_share():
    seams = [{"name": n, "parts": [n, "body"]} for n in ("door", "hood")]
    whole = request(
        ["body", "door", "hood", "frame"],
        asked("S1", "seam_width", places=seams),
        asked("S7", "flush_seam", places=seams),
        asked("B5", "bends_one_way", places=[{"name": "sill", "parts": ["body"]}]),
        asked("B6", "free_opening", ["body", "frame"], [{"name": "hole"}]),
    )
    cut = shares(whole)
    looked = [
        (
            {p["name"] for p in own["parts"]},
            [(a["rule_id"], a["places"][0]["name"]) for a in own["asked"]],
        )
        for own in cut
    ]
    assert looked == [
        ({"door", "body"}, [("S1", "door"), ("S7", "door")]),
        ({"hood", "body"}, [("S1", "hood"), ("S7", "hood")]),
        ({"body"}, [("B5", "sill")]),
        ({"body", "frame"}, [("B6", "hole")]),
    ]
    found = joined(whole["asked"], cut, answered(cut))
    pieces = [f["piece"] for own in found.values() for f in own]
    assert sorted(pieces) == list(range(6)), "Each piece counts once"
    assert all(own == sorted(own, key=lambda f: f["piece"]) for own in found.values())


@pytest.mark.parametrize(("number", "count"), [(0, 1), (1, 1), (3, 1), (21, 2), (60, MOST_SHARES)])
def test_each_part_is_looked_at_once(number, count):
    names = [f"p{i:02}" for i in range(number)]
    whole = request(names, asked("S5", **NOISE, parts=names), asked("S6", "valid_solid", names))
    cut = shares(whole)
    assert len(cut) == count
    pieces = [p for own in cut for p in own["asked"]]
    assert sorted(n for p in pieces if p["rule_id"] == "S6" for n in p["parts"]) == names
    pairs = [p for p in pieces if p["rule_id"] == "S5"]
    assert [p["share"] for p in pairs] == [[i, len(cut)] for i in range(len(cut))]


@pytest.mark.parametrize("lost", ["share", "piece", "answers"])
def test_a_missing_answer_is_an_error(lost):
    places = [{"name": n, "parts": [n, "body"]} for n in ("door", "hood")]
    whole = request(["body", "door", "hood"], asked("S1", "seam_width", places=places))
    cut = shares(whole)
    results = answered(cut)
    if lost == "share":
        results.pop()
    elif lost == "piece":
        results[1]["answers"].pop()
    else:
        results[1] = {}
    with pytest.raises(CadError) as error:
        joined(whole["asked"], cut, results)
    assert error.value.code == "worker_crashed"


def boxes(folder, places):
    entries = []
    for i, at in enumerate(places):
        export_brep(Pos(*at) * Box(10, 10, 10), folder / f"p{i}.brep")
        entries.append(
            {"name": f"p{i}", "role": "body", "file": str(folder / f"p{i}.brep"), "wrong": None}
        )
    return entries


def test_pairs_in_shares_say_the_same_as_all_at_once(tmp_path, monkeypatch):
    """Overlaps in different shares, one part that is missing and one that touches."""
    entries = boxes(tmp_path, [(0, 0, 0), (9, 0, 0), (0, 9, 0), (40, 0, 0), (50, 0, 0)])
    entries.append({"name": "p5", "role": "body", "file": None, "wrong": "It is gone"})
    names = [e["name"] for e in entries]
    whole = {"parts": entries, "missing": [], "asked": [asked("S5", **NOISE, parts=names)]}
    parts = kernel.Parts(copy.deepcopy(entries))
    once = kernel.no_shared_volume(parts, names, NOISE, [])
    assert [f["status"] for f in once].count("not_met") == 2
    monkeypatch.setattr("ves.buildrules.shares.PAIRS", 4)
    cut = shares(whole)
    assert len(cut) == MOST_SHARES
    results = [kernel.run(own) for own in cut]
    assert joined(whole["asked"], cut, results)["S5"] == once

    # A share that failed says so, and the pairs of the others are no pass for all.
    monkeypatch.setattr(kernel, "shared_volumes", lambda *_: 1 / 0)
    results[2] = kernel.run(cut[2])
    found = joined(whole["asked"], cut, results)["S5"]
    assert "met" not in [f["status"] for f in found]
    assert {"status": "not_checked", "reason": "The check failed: ZeroDivisionError"} in found


@pytest.mark.parametrize("cores", [1, 16])
def test_the_number_of_cores_does_not_change_the_report(tmp_path, monkeypatch, cores):
    parts = []
    for entry in boxes(tmp_path, [(0, 0, 0), (9.5, 0, 0), (30, 0, 0)]):
        name, file = entry["name"], tmp_path / f"{entry['name']}.brep"
        digest = "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()
        parts.append(SubjectPart(name=name, role="body", file=file.name, sha256=digest))
    subject = Subject(vehicle="test-car", parts=parts)
    monkeypatch.setattr("ves.buildrules.shares.PAIRS", 1)
    here = check.check_build(subject, tmp_path)
    monkeypatch.setattr(measure, "_cores", lambda: cores)
    log = tmp_path / "kept.log"
    assert check.check_build(subject, tmp_path, log=log) == here
    assert log.read_text("utf-8").count("p0 / p1: 50 mm3") == 1
