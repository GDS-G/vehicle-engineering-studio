"""Recipe schema tests. None of these need the CAD kernel."""

import copy
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from ves.cad import CadError, Recipe, part_provenance, recipe_digest
from ves.cad.fixtures import FIXTURES, NOTE, fixture_text
from ves.cad.worker import load_recipe

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "fixtures" / "cad"
SQUARE = {"kind": "rectangle", "width": 10, "height": 10}


def recipe(*steps, **changes) -> dict:
    data = json.loads(fixture_text("box"))
    return {**data, "steps": list(steps) or data["steps"], **changes}


def box(name="box", **changes) -> dict:
    return {"op": "extrude", "id": name, "profile": SQUARE, "distance": 10, **changes}


def rejects(data, text):
    with pytest.raises(CadError) as caught:
        load_recipe(data)
    assert caught.value.code == "invalid_recipe"
    assert text in caught.value.message, caught.value.message


@pytest.mark.parametrize("name", FIXTURES)
def test_committed_fixture_matches_its_generator_and_is_labelled_synthetic(name):
    text = (FOLDER / f"{name}.json").read_text("utf-8")
    assert text == fixture_text(name)
    loaded = load_recipe(FOLDER / f"{name}.json")
    assert loaded.purpose == "synthetic_test"
    assert loaded.provenance == NOTE and "SYNTHETIC" in NOTE


def test_fixtures_are_distinct_parts():
    parts = [build() for build in FIXTURES.values()]
    assert len({p.part_id for p in parts}) == len({recipe_digest(p) for p in parts}) == 3


def test_digest_ignores_formatting_but_not_content():
    data = json.loads(fixture_text("rim"))
    shuffled = dict(reversed(data.items()))
    assert recipe_digest(Recipe.model_validate(shuffled)) == recipe_digest(FIXTURES["rim"]())
    data["steps"][1]["distance"] += 0.001
    assert recipe_digest(Recipe.model_validate(data)) != recipe_digest(FIXTURES["rim"]())


def test_new_fields_leave_stored_digests_alone():
    """This digest was made before edges could be chosen by the skin they lie on."""
    old = "sha256:0239e34aae71fb65e2bb7458be79b71d6ddae8626a1e8324ef5156e5053b98ba"
    assert recipe_digest(FIXTURES["rim"]()) == old
    data = json.loads(fixture_text("rim"))
    step = next(s for s in data["steps"] if "edges" in s)
    step["edges"]["on"] = [step["target"]]
    assert recipe_digest(Recipe.model_validate(data)) != old


def test_edges_are_looked_for_only_on_earlier_steps():
    def chosen(on):
        edges = {"minimum_mm": (-9,) * 3, "maximum_mm": (9,) * 3, "expected_count": 4, "on": on}
        return {"op": "fillet", "id": "f", "target": "box", "size": 1, "edges": edges}

    assert load_recipe(recipe(box(), chosen(["box"]))).steps[1].edges.on == ["box"]
    rejects(recipe(box(), chosen(["later"])), "no earlier step")
    rejects(recipe(box(), chosen(["f"])), "no earlier step")
    rejects(recipe(box(), chosen(["box", "box"])), "twice")
    rejects(recipe(box(), chosen([])), "at least 1")
    # Being looked at is not enough: every step must still add to the result.
    rejects(recipe(box(), box("spare"), chosen(["box", "spare"])), "never reach the result")


@pytest.mark.parametrize(
    "change", [{"depth": 0}, {"wall_angle_rad": 1.6}, {"wall_angle_rad": 0.1}, {"rim_radius": 0}]
)
def test_recess_limits(change):
    step = {"op": "recess", "id": "r", "target": "box", "profile": SQUARE, "depth": 3}
    assert load_recipe(recipe(box(), step)).steps[1].wall_angle_rad == math.pi / 2
    rejects(recipe(box(), {**step, **change}), next(iter(change)))


@pytest.mark.parametrize("purpose", ["vehicle_part", "approved", "Preliminary_test", "", None])
def test_vehicle_geometry_is_not_accepted(purpose):
    rejects(recipe(purpose=purpose), "purpose")


def test_purpose_must_be_stated():
    data = recipe()
    del data["purpose"]
    rejects(data, "purpose")


def test_preliminary_parts_are_labelled():
    synthetic = load_recipe(recipe())
    preliminary = load_recipe(recipe(purpose="preliminary_test"))
    digest = recipe_digest(preliminary)
    assert digest != recipe_digest(synthetic)
    assert part_provenance(preliminary) == f"PRELIMINARY TEST. {NOTE} Recipe {digest}."
    # Stored synthetic parts are matched by this exact text, so it must not change.
    assert part_provenance(synthetic) == f"{NOTE} Recipe {recipe_digest(synthetic)}."
    longest = load_recipe(recipe(purpose="preliminary_test", provenance="x" * 1900))
    assert len(part_provenance(longest)) <= 2000


@pytest.mark.parametrize(
    ("steps", "text"),
    [
        ([{"op": "python", "id": "x", "code": "import os"}], "op"),
        ([box(code="1")], "Extra inputs"),
        ([box(distance=0)], "greater than or equal to 0.01"),
        ([box(distance=1e9)], "less than or equal to 50000"),
        ([box(distance=math.nan)], "finite"),
        ([box("Bad Id")], "pattern"),
        ([box(), box()], "Duplicate step ID"),
        ([box("a"), box("b")], "never reach the result"),
        ([box("a"), {"op": "union", "id": "b", "target": "a", "tools": ["z"]}], "not an earlier"),
        ([box("a"), {"op": "union", "id": "b", "target": "a", "tools": ["a"]}], "same input twice"),
        ([box(f"s{i}") for i in range(129)], "at most 128"),
        (
            [box(profile={"kind": "polygon", "points": [(0, 0), (9, 9), (9, 0), (0, 5)]})],
            "cross or touch",
        ),
        ([box(profile={"kind": "polygon", "points": [(0, 0), (5, 0), (9, 0)]})], "no area"),
        (
            [box(profile={"kind": "polygon", "points": [(0, 0), (0, 0), (9, 9)]})],
            "closer than 0.01 mm",
        ),
        (
            [
                box(
                    profile={
                        "kind": "curve",
                        "start": (0, 0),
                        "segments": [
                            {"kind": "line", "to": (9, 0)},
                            {"kind": "line", "to": (9, 9)},
                        ],
                    }
                )
            ],
            "end exactly at its start",
        ),
        (
            [{"op": "revolve", "id": "r", "profile": SQUARE, "axis": {"direction": (0, 2, 0)}}],
            "unit vector",
        ),
        (
            [
                {
                    "op": "loft",
                    "id": "l",
                    "sections": [
                        {"profile": SQUARE, "placement": {}},
                        {"profile": {"kind": "circle", "radius": 5}, "placement": {}},
                    ],
                }
            ],
            "share one profile kind",
        ),
    ],
)  # fmt: skip
def test_bad_recipes_fail_with_a_clear_reason(steps, text):
    rejects(recipe(*steps), text)


def test_corners_belong_between_the_drawn_segments_of_a_smooth_loft():
    corner = {"kind": "corner", "radius": 1}
    lines = [{"kind": "line", "to": p} for p in ((9, 0), (9, 9), (0, 0))]

    def loft(segments, **changes):
        profile = {"kind": "curve", "start": (0, 0), "segments": segments}
        places = [{"translation_mm": (0, 0, z)} for z in (0, 9)]
        sections = [{"profile": profile, "placement": place} for place in places]
        return {"op": "loft", "id": "l", "sections": sections, **changes}

    good = [lines[0], corner, *lines[1:]]
    load_recipe(recipe(loft(good)))
    for wrong in ([corner, *lines], [*lines, corner], [lines[0], corner, corner, *lines[1:]]):
        rejects(recipe(loft(wrong)), "drawn segment before and after")
    rejects(recipe(loft(good, ruled=True)), "smooth loft")
    profile = {"kind": "curve", "start": (0, 0), "segments": good}
    plate = {"op": "extrude", "id": "e", "profile": profile, "distance": 5}
    rejects(recipe(plate), "only be used in a loft section")


def test_total_point_limit():
    ring = [
        (100 * math.cos(2 * math.pi * i / 256), 100 * math.sin(2 * math.pi * i / 256))
        for i in range(256)
    ]
    sections = [
        {"profile": {"kind": "polygon", "points": ring}, "placement": {"translation_mm": (0, 0, z)}}
        for z in range(17)
    ]
    rejects(recipe({"op": "loft", "id": "l", "sections": sections}), "4352 points")


def test_text_that_would_not_fit_the_part_contract_is_refused_before_building():
    load_recipe(recipe(provenance="x" * 1900, parameters={"note": "x" * 500}))
    rejects(recipe(provenance="x" * 1901), "provenance")
    rejects(recipe(parameters={"note": "x" * 501}), "at most 500")


def test_recipe_file_errors(tmp_path):
    rejects(tmp_path / "absent.json", "Cannot read")
    path = tmp_path / "recipe.json"
    path.write_text("{", "utf-8")
    rejects(path, "Invalid JSON")
    path.write_text(" " * (1024 * 1024 + 1), "utf-8")
    rejects(path, "larger than 1 MiB")


def test_validation_does_not_change_the_input():
    data = recipe()
    before = copy.deepcopy(data)
    load_recipe(data)
    assert data == before


def test_importing_the_package_does_not_load_the_kernel():
    code = "import sys, ves.cad, ves.cad.worker, ves.cad.fixtures; print('OCP' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "False", done.stderr
