"""The side of the body between a drawn hood section and the cabin, without the CAD kernel."""

import json
from pathlib import Path

import pytest

from ves.generators.blueprint import Blueprint
from ves.generators.build import plan

FIXTURES = Path(__file__).parents[2] / "fixtures" / "generators"
CHORD = 400  # Length of the straight line that is laid against the side.


def drawn(name: str, raised: float = 0.0, without: str | None = None) -> Blueprint:
    """An invented car whose cabin is that much taller. The hood keeps its height."""
    recipe = json.loads((FIXTURES / f"invented-traced-{name}.json").read_text(encoding="utf-8"))
    lines, height = recipe["outlines"], recipe["dimensions"]["height"]
    hood = next(n for n, o in lines.items() if o["use"] == "section" and "hood" in n)
    foot, top = max(p[1] for p in lines[hood]["points"]) + 40, height["value"]
    for own, line in lines.items():
        if line["view"] != "plan" and own != hood:
            line["points"] = [
                [y, z + raised * max(z - foot, 0) / (top - foot)] for y, z in line["points"]
            ]
    height["value"] += raised
    if without is not None:
        del lines[next(n for n, o in lines.items() if o["use"] == "section" and without in n)]
    return Blueprint.model_validate(recipe)


def deepest(blueprint: Blueprint) -> tuple[float, int, int]:
    """Depth of the side below a straight line from top to bottom, with station and height."""
    traced = plan(blueprint).body.traced
    found = (0.0, 0, 0)
    for x in range(int(traced.tail) + 150, int(traced.nose) - 150, 100):
        heights = range(int(traced.bottom(x)) + 60, int(traced.top(x)), 20)
        side = [(z, traced.width(x, z)) for z in heights]
        side = [(z, y) for z, y in side if z < traced.upper(x, y) - 10]
        for i, (low, a) in enumerate(side):
            for high, b in side[i + 2 : i + CHORD // 20 + 1]:
                for z, y in side[i + 1 :]:
                    if z >= high:
                        break
                    depth = a + (b - a) * (z - low) / (high - low) - y
                    found = max(found, (depth, x, z))
    return found


# Without its cabin section the sedan has no view that shows the cabin from the front. The assumed
# cabin then has a shoulder below the windows, which is no groove and does not come from the hood.
CASES = [("hatchback", None), ("hatchback", "hood"), ("hatchback", "cabin")]
CASES += [("sedan", None), ("sedan", "hood")]


@pytest.mark.parametrize("raised", [-150, 0, 300])
@pytest.mark.parametrize(("name", "without"), CASES)
def test_the_hood_leaves_no_groove_along_the_side(name, without, raised):
    depth, x, z = deepest(drawn(name, raised, without))
    assert depth < 2.5, f"{depth:.1f} mm at x {x}, z {z}"


@pytest.mark.parametrize("name", ["hatchback", "sedan"])
def test_the_side_still_follows_the_drawn_sections(name):
    traced = plan(drawn(name)).body.traced
    for line in traced.walls:
        heights = range(300, int(line.reach), 20)
        off = [abs(traced.width(line.x, z) - line.half(z)) for z in heights]
        assert max(off) < 10
        # Also on average: a side that is a little too wide elsewhere makes all widths smaller.
        assert sum(off) / len(off) < 4
