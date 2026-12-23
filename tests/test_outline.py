"""Outlines of a person and the smooth line between their points.

After a wanted change of the curve, write its results again: python tests/test_outline.py
"""

import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from ves.outline import Outline, check_line, curve

CURVES = Path(__file__).parents[1] / "fixtures/generators/invented-curves.json"
SIDE = [[2200, 300], [2150, 700], [900, 950], [300, 1400], [-900, 1420], [-1900, 950], [-2300, 350]]
OVAL = [[600 * math.cos(math.tau * i / 9), 300 * math.sin(math.tau * i / 9)] for i in range(9)]
PLAN = [[2200, 0], [2150, 500], [1500, 850], [0, 900], [-1700, 840], [-2250, 480], [-2300, 0]]
CASES = {
    "open": (PLAN, False, []),
    "open, corner": (PLAN, False, [2]),
    "open, two points": (PLAN[:2], False, []),
    "open, corners at both ends": (PLAN[:4], False, [0, 3]),
    "closed": (OVAL, True, []),
    "closed, three points": (SIDE[::3], True, []),
    "closed, one corner": (SIDE, True, [3]),
    "closed, corner at the start": (SIDE, True, [0]),
    "closed, corners next to each other": (SIDE, True, [0, 2, 3, 6]),
}


def outline(**change) -> dict:
    return {
        "outline_id": "5c7f0a9e-52c5-4f6b-9a55-1f0f3b1f6d01",
        "slug": "side",
        "view": "side",
        "use": "silhouette",
        "closed": True,
        "points": SIDE,
        "corners": [0, 6],
        "provenance": "Invented for tests",
        **change,
    }


def results() -> dict:
    cases = [
        {"name": n, "points": p, "closed": c, "corners": k, "parts": 8, "curve": curve(p, c, k)}
        for n, (p, c, k) in CASES.items()
    ]
    return {"note": "Invented lines and the results of ves.outline.curve", "cases": cases}


def test_other_programs_can_check_their_copy_of_the_curve():
    stored = json.loads(CURVES.read_text(encoding="utf-8"))["cases"]
    made = results()["cases"]
    assert [c["name"] for c in stored] == [c["name"] for c in made]
    for old, new in zip(stored, made, strict=True):
        assert {k: old[k] for k in ("closed", "corners", "parts")} == {
            k: new[k] for k in ("closed", "corners", "parts")
        }
        for name in ("points", "curve"):
            assert len(old[name]) == len(new[name])
            for a, b in zip(old[name], new[name], strict=True):
                assert a == pytest.approx(b, abs=1e-9)


@pytest.mark.parametrize("name", CASES)
def test_curve_passes_through_every_point(name):
    points, closed, corners = CASES[name]
    line = curve(points, closed, corners)
    assert len(line) == (len(points) - (not closed)) * 8 + 1
    for i, p in enumerate(points):
        assert line[i * 8] == pytest.approx(p, abs=1e-9)
    if closed:
        assert line[-1] == line[0]


def bend(line, i):
    """Turn in degrees at a point of a closed line."""
    ring = line[:-1]
    a, b, c = ring[i - 1], ring[i], ring[(i + 1) % len(ring)]
    before = math.atan2(b[1] - a[1], b[0] - a[0])
    after = math.atan2(c[1] - b[1], c[0] - b[0])
    return abs(math.degrees(math.remainder(after - before, math.tau)))


def test_closed_line_has_no_kink_at_its_start_and_no_preferred_start():
    line = curve(OVAL, True)
    assert bend(line, 0) < 0.8 * bend(curve([*OVAL, OVAL[0]], False), 0)
    turned = curve(OVAL[4:] + OVAL[:4], True)
    for i in range(72):
        assert turned[i] == pytest.approx(line[(i + 32) % 72], abs=1e-9)
    assert bend(curve(SIDE, True, [3]), 24) > 20  # A marked corner stays one.


def test_outline_of_a_project():
    made = Outline.model_validate(
        outline(
            drawing={
                "sha256": "sha256:" + "0" * 64,
                "view": "left",
                "mm_per_pixel": 2.5,
                "position_mm": [0, 800],
                "quarter_turns": 1,
            }
        )
    )
    assert made.accuracy_mm is None
    assert Outline.model_validate_json(made.model_dump_json()) == made


PLAN_LINE = {"view": "plan", "closed": False, "corners": []}
SECTION = {"view": "front", "use": "section", "closed": False, "corners": [], "x": 0}


@pytest.mark.parametrize(
    "change, message",
    [
        ({"corners": [6, 0]}, "rising order"),
        ({"corners": [2, 2]}, "rising order"),
        ({"corners": [7]}, "does not exist"),
        ({"points": [*SIDE, SIDE[0]]}, "no end point"),
        ({"points": SIDE[:2], "corners": []}, "three points"),
        ({"closed": False}, "are closed"),
        ({"x": 10}, "station"),
        ({"view": "front", "closed": False}, "cannot come from"),
        ({"points": [[i * 2, i * i] for i in range(501)]}, "at most 500"),
        ({**PLAN_LINE, "points": [*PLAN[:-1], [-2300, -5]]}, "left half"),
        ({**PLAN_LINE, "points": PLAN[::-1]}, "runs rearward"),
        ({**SECTION, "x": None, "points": [[800, 300], [600, 1400]]}, "station"),
        ({**SECTION, "points": [[600, 1400], [800, 300]]}, "bottom to top"),
        ({"points": [[0, 0], [1000, 1000], [1000, 0], [0, 1000]], "corners": []}, "crosses itself"),
    ],
)
def test_wrong_outline_is_refused(change, message):
    with pytest.raises(ValidationError, match=message):
        Outline.model_validate(outline(**change))


def test_corners_must_be_stated():
    data = outline()
    del data["corners"]
    with pytest.raises(ValidationError, match="corners"):
        Outline.model_validate(data)


def test_smooth_line_is_checked_and_not_only_the_pieces_between_points():
    points = [[700, 200], [100, 100], [1000, 200], [0, 0], [0, 600]]
    check_line("side", "silhouette", True, None, points)
    with pytest.raises(ValueError, match="crosses itself"):
        check_line("side", "silhouette", True, None, points, curve(points, True))


if __name__ == "__main__":
    CURVES.write_text(json.dumps(results(), indent=1) + "\n", encoding="utf-8", newline="\n")
