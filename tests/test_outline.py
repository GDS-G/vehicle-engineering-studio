"""Outlines of a person and the smooth line between their points.

After a wanted change of the curve, write its results again: python tests/test_outline.py
"""

import json
import math
import random
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from ves.generators.curves import interpolate
from ves.outline import Outline, check_line, crossing, curve, half_widths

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
        ({"use": "section", "x": 10, "closed": False}, "cannot come from"),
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


PICTURE = {
    "sha256": "sha256:" + "0" * 64,
    "view": "left",
    "mm_per_pixel": 2.5,
    "position_mm": [0, 800],
}
DOOR = [[900, 400], [900, 1000], [-100, 1000], [-100, 400]]
HOOD = [[2100, 0], [2050, 600], [900, 700], [850, 0]]
NOSE = [[850, 200], [900, 700], [600, 1300], [0, 1400]]
PANEL = {"use": "panel", "corners": []}


@pytest.mark.parametrize(
    "change, version",
    [
        ({}, "1.3"),
        ({"drawing": PICTURE}, "1.3"),
        ({**PANEL, "points": DOOR, "closed": False}, "1.3"),
        ({**PANEL, "points": DOOR}, "1.6"),
        ({**PANEL, "points": DOOR, "closed": False, "panel": "front_door"}, "1.6"),
        ({**PANEL, "points": DOOR, "closed": False, "panel": "other"}, "1.6"),
        ({**PANEL, "view": "plan", "points": HOOD, "panel": "hood", "corners": [0, 3]}, "1.6"),
        ({**PANEL, "view": "plan", "points": HOOD, "panel": "hood", "closed": False}, "1.6"),
        ({"view": "front", "points": NOSE, "closed": False, "corners": []}, "1.6"),
        ({"view": "rear", "points": NOSE, "closed": False, "corners": []}, "1.6"),
        ({**SECTION, "points": NOSE}, "1.3"),
        ({"drawing": {**PICTURE, "size_px": [1, 1_000_000]}}, "1.6"),
        ({"drawing": {**PICTURE, "tilt_degrees": 0}}, "1.6"),
        ({"drawing": {**PICTURE, "tilt_degrees": -15, "tilt_error_degrees": 0}}, "1.6"),
    ],
)
def test_what_an_outline_needs_and_that_unused_fields_are_left_out(change, version):
    made = Outline.model_validate(outline(**change))
    assert made.version() == version
    saved = made.model_dump(mode="json")
    assert Outline.model_validate(saved) == made
    assert ("panel" in saved) == ("panel" in change)
    given = {"size_px", "tilt_degrees", "tilt_error_degrees"} & set(change.get("drawing", {}))
    assert {k for k in saved["drawing"] or {} if k.startswith(("size", "tilt"))} == given


@pytest.mark.parametrize(
    "change, message",
    [
        ({"panel": "hood"}, "Only an outline used as panel"),
        ({**PANEL, "points": DOOR, "panel": "roof"}, "'other'"),
        ({**PANEL, "points": DOOR[:2]}, "three points"),
        (
            {**PANEL, "points": [DOOR[0], DOOR[2], DOOR[1], DOOR[3]], "corners": [0, 1, 2, 3]},
            "cross",
        ),
        ({**PANEL, "view": "plan", "points": [*HOOD[:-1], [850, -5]]}, "left half"),
        ({**PANEL, "view": "front", "points": [[-5, 300], [700, 300], [700, 600]]}, "left half"),
        ({"view": "front", "points": NOSE, "corners": []}, "other lines in use are open"),
        ({"view": "rear", "points": NOSE[::-1], "closed": False, "corners": []}, "bottom to top"),
        ({"drawing": {**PICTURE, "size_px": [0, 10]}}, "greater than or equal to 1"),
        ({"drawing": {**PICTURE, "size_px": [10, 1_000_001]}}, "less than or equal"),
        ({"drawing": {**PICTURE, "size_px": [10.5, 10]}}, "valid integer"),
        ({"drawing": {**PICTURE, "size_px": [10]}}, "Field required"),
        ({"drawing": {**PICTURE, "tilt_degrees": 15.1}}, "less than or equal to 15"),
        ({"drawing": {**PICTURE, "tilt_degrees": -15.1}}, "greater than or equal to -15"),
        ({"drawing": {**PICTURE, "tilt_degrees": 1, "tilt_error_degrees": -1}}, "greater than"),
        ({"drawing": {**PICTURE, "tilt_error_degrees": 1}}, "needs tilt_degrees"),
    ],
)
def test_wrong_panel_size_or_tilt_is_refused(change, message):
    with pytest.raises(ValidationError, match=message):
        Outline.model_validate(outline(**change))


def rounded(power, count):
    """Evenly spread points on half of a rounded box, seen from above."""
    fine = []
    for i in range(4001):
        c, s = math.cos(math.pi * i / 4000), math.sin(math.pi * i / 4000)
        x = 2300 * math.copysign(abs(c) ** (2 / power), c)
        fine.append((x, 900 * abs(s) ** (2 / power) if 0 < i < 4000 else 0.0))
    at = [0.0]
    for a, b in zip(fine, fine[1:], strict=False):
        at.append(at[-1] + math.dist(a, b))
    places = [at[-1] * i / (count - 1) for i in range(count)]
    xs, ys = ([p[k] for p in fine] for k in (0, 1))
    return [(interpolate(at, xs, w), interpolate(at, ys, w)) for w in places]


@pytest.mark.parametrize("count", [9, 12, 16, 24, 40, 60])
@pytest.mark.parametrize("power", [2, 3, 4, 5, 8])
def test_round_nose_and_tail_are_accepted_and_cut(power, count):
    points = rounded(power, count)
    made = Outline.model_validate(outline(**(PLAN_LINE | {"points": points})))
    line = half_widths(made.points)
    assert all(a[0] > b[0] for a, b in zip(line, line[1:], strict=False))
    assert set(points) <= set(line) and min(y for _, y in line) == 0
    assert (line[0], line[-1]) == (points[0], points[-1])


def test_plan_with_a_flat_nose_is_accepted_and_a_wild_bulge_is_not():
    for points in (PLAN, [[2200, 0], [2190, 700], [1500, 850], [-2300, 800], [-2310, 0]]):
        Outline.model_validate(outline(**(PLAN_LINE | {"points": points})))
    wild = [[2200, 0], [2199, 2500], [0, 2600], [-2300, 0]]
    with pytest.raises(ValidationError, match="add a point there"):
        Outline.model_validate(outline(**(PLAN_LINE | {"points": wild})))
    Outline.model_validate(outline(**(PLAN_LINE | {"points": wild, "corners": [1]})))


def test_crossings_are_found_in_lines_of_any_direction():
    def separate(line):
        edges = list(zip(line, line[1:], strict=False))

        def turn(a, b, c):
            return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

        return not any(
            turn(a, b, c) * turn(a, b, d) <= 0 and turn(c, d, a) * turn(c, d, b) <= 0
            for i, (a, b) in enumerate(edges)
            for c, d in edges[i + 2 :]
        )

    rng, seen = random.Random(3), set()
    for _ in range(600):
        wide, tall = rng.choice([(1, 9), (9, 1), (4, 4)])
        line = [(i * wide + rng.uniform(-6, 6), i * tall + rng.uniform(-6, 6)) for i in range(9)]
        found = crossing(line, False) is not None
        assert found != separate(line)
        assert found == (crossing([(y, x) for x, y in line], False) is not None)
        seen.add(found)
    assert seen == {True, False}


def test_upright_lines_are_checked_as_fast_as_level_ones():
    level = [(i * 1.0, 0.0) for i in range(4000)]
    upright = [(y, x) for x, y in level]

    def seconds(line):
        spent = []
        for _ in range(3):
            start = time.perf_counter()
            assert crossing(line, False) is None
            spent.append(time.perf_counter() - start)
        return min(spent)

    # Comparing every piece with every other would take more than a hundred times as long.
    assert seconds(upright) < 5 * seconds(level)


def test_smooth_line_stays_on_the_left_half():
    edge = [[2000, 700], [2150, 10], [2160, 0], [1500, 0], [900, 600]]
    with pytest.raises(ValidationError, match="across the centre plane"):
        Outline.model_validate(outline(**(PLAN_LINE | {"use": "panel", "points": edge})))
    roof = [[800, 300], [850, 800], [100, 1390], [0, 1400], [0, 1420]]
    Outline.model_validate(outline(**(SECTION | {"points": roof})))  # Less than 1 mm across.


@pytest.mark.parametrize(
    "view, drawn, good",
    [
        ("side", "right", True),
        ("side", "top", False),
        ("side", "front", False),
        ("plan", "under", True),
        ("plan", "left", False),
        ("front", "front", True),
        ("front", "rear", False),
        ("rear", "rear", True),
    ],
)
def test_outline_lies_on_a_drawing_of_its_own_view(view, drawn, good):
    drawing = {
        "sha256": "sha256:" + "0" * 64,
        "view": drawn,
        "mm_per_pixel": 2,
        "position_mm": [0, 0],
    }
    data = outline(view=view, use="reference", drawing=drawing)
    if good:
        Outline.model_validate(data)
    else:
        with pytest.raises(ValidationError, match="cannot lie on"):
            Outline.model_validate(data)


def test_corners_must_be_stated():
    data = outline()
    del data["corners"]
    with pytest.raises(ValidationError, match="corners"):
        Outline.model_validate(data)


def test_smooth_line_is_checked_and_not_only_the_pieces_between_points():
    points = [[700, 200], [100, 100], [1000, 200], [0, 0], [0, 600]]
    check_line("side", "silhouette", True, None, points)
    with pytest.raises(ValueError, match="crosses itself"):
        check_line("side", "silhouette", True, None, points, [])


if __name__ == "__main__":
    CURVES.write_text(json.dumps(results(), indent=1) + "\n", encoding="utf-8", newline="\n")
