"""Kernel results compared with volumes and positions derived without the kernel."""

import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ves.assembly import Assembly, PartDefinition
from ves.cad import TOLERANCES, CadError
from ves.cad.fixtures import (
    LOFT_SECTIONS,
    RIM,
    SPOKE_ROOT,
    SPOKE_TIP,
    barrel_points,
    fixture_text,
)
from ves.cad.worker import load_recipe, run_recipe
from ves.process import MEMORY_LIMITED

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]
FOLDER = Path(__file__).resolve().parents[2] / "fixtures" / "cad"
PI = math.pi
H = math.sqrt(0.5)
SQUARE = {"kind": "rectangle", "width": 10, "height": 10}


def recipe(*steps, **changes) -> dict:
    return {**json.loads(fixture_text("box")), "steps": list(steps), "sockets": [], **changes}


def box(name="box", size=(10, 10, 10), at=(0, 0, 0)) -> dict:
    return {
        "op": "extrude",
        "id": name,
        "profile": {"kind": "rectangle", "width": size[0], "height": size[1]},
        "distance": size[2],
        "placement": {"translation_mm": at},
    }


def solids(*steps, **changes):
    from ves.cad.kernel import evaluate

    return evaluate(load_recipe(recipe(*steps, **changes)))


def volume(*steps, **changes) -> float:
    return sum(s.volume for s in solids(*steps, **changes))


def fails(code, *steps, step_id=None, **changes) -> str:
    with pytest.raises(CadError) as caught:
        solids(*steps, **changes)
    assert caught.value.code == code, str(caught.value)
    if step_id:
        assert caught.value.step_id == step_id
    return caught.value.message


def simpson(function, low, high, count=2000) -> float:
    step = (high - low) / count
    inner = sum((4 if i % 2 else 2) * function(low + i * step) for i in range(1, count))
    return (function(low) + inner + function(high)) * step / 3


def ring_volume(points) -> float:
    """Pappus: a closed (radius, height) polygon turned once about radius 0."""
    ring = [*points, points[0]]
    moment = 0.0
    for (r0, y0), (r1, y1) in zip(ring, ring[1:], strict=False):
        moment += (r0 + r1) * (r0 * y1 - r1 * y0) / 6
    return abs(2 * PI * moment)


def expected_rim_volume() -> float:
    r = RIM
    x0, x1 = r["spoke_start_x_mm"], r["spoke_end_x_mm"]

    def at(x, key):
        return SPOKE_ROOT[key] + (SPOKE_TIP[key] - SPOKE_ROOT[key]) * (x - x0) / (x1 - x0)

    # Visible spoke volume between the hub cylinder and the barrel's inner wall. The spoke lies
    # wholly inside the hub's axial range and ends inside the barrel wall, so nothing else overlaps.
    def ring(radius):
        half = PI / 5
        for _ in range(60):  # Angle at which the arc leaves the tapered side of the spoke.
            half = math.asin(at(radius * math.cos(half), "width") / 2 / radius)
        return simpson(lambda t: at(radius * math.cos(t), "height") * radius, -half, half, 40)

    hub, inner = r["hub_radius_mm"], r["seat_radius_mm"] - r["wall_mm"]
    spokes = r["spoke_count"] * simpson(ring, hub, inner, 400)
    depth = r["hub_outboard_y_mm"] - r["hub_inboard_y_mm"]
    bore, c = r["bore_radius_mm"], r["bore_chamfer_mm"]
    holes = bore**2 + r["bolt_count"] * r["bolt_hole_radius_mm"] ** 2
    chamfer = 2 * PI * (bore + c / 3) * c * c / 2
    return ring_volume(barrel_points()) + PI * (hub**2 - holes) * depth - chamfer + spokes


def expected_loft_volume() -> float:
    """Three evenly spaced sections give a quadratic blend of each ellipse radius."""

    def blend(index, s):
        a, b, c = (row[index] for row in LOFT_SECTIONS)
        return 2 * a * (s - 0.5) * (s - 1) - 4 * b * s * (s - 1) + 2 * c * s * (s - 0.5)

    return simpson(lambda s: PI * blend(3, s) * blend(4, s) * LOFT_SECTIONS[-1][0], 0, 1)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    folder = tmp_path_factory.mktemp("cad")
    names = ("box", "rim", "loft")
    with ThreadPoolExecutor(3) as pool:
        runs = pool.map(lambda n: run_recipe(FOLDER / f"{n}.json", folder / n), names)
        return dict(zip(names, runs, strict=True))


@pytest.mark.parametrize(
    ("name", "expected", "relative"),
    [
        ("box", 6000.0, 1e-9),
        ("rim", expected_rim_volume(), 1e-6),
        # The kernel approximates ellipses with B-splines when lofting.
        ("loft", expected_loft_volume(), 1e-5),
    ],
)
def test_fixture_volume_matches_independent_value(built, name, expected, relative):
    assert built[name].report.measured.volume_mm3 == pytest.approx(expected, rel=relative)


@pytest.mark.parametrize("name", ["box", "rim", "loft"])
def test_fixture_round_trip_files_and_part_contract(built, name):
    result = built[name]
    names = {"recipe.json", "part.step", "part.brep", "report.json", "part.json", "worker.log"}
    assert {p.name for p in result.output.iterdir()} == names
    assert result.report.measured.solids == 1 and result.report.tolerances == TOLERANCES
    for artifact in result.report.artifacts:
        data = (result.output / artifact.file).read_bytes()
        assert artifact.sha256 == "sha256:" + hashlib.sha256(data).hexdigest()
        assert artifact.size_bytes == len(data)
        assert artifact.measured.valid and artifact.measured.solids == 1
        for key, limit in TOLERANCES.items():
            assert getattr(artifact.deviation, key) <= limit
    part = PartDefinition.model_validate_json((result.output / "part.json").read_bytes())
    assert part == result.part and part.bounds == result.report.measured.bounds
    assert [a.artifact_id for a in part.artifacts] == [a.sha256 for a in result.report.artifacts]
    assert part.parameters == result.recipe.parameters and part.sockets == result.recipe.sockets
    assert part.mass_kg is None and part.unknown_reasons["mass_kg"]
    assert "SYNTHETIC" in part.provenance and result.report.recipe_digest in part.provenance
    Assembly(parts=[part])


def test_rim_dimensions_and_bolt_pattern_from_the_step_file(built):
    from build123d import GeomType, Vector, import_step

    shape = import_step(built["rim"].output / "part.step")
    box = shape.bounding_box()
    assert tuple(box.min) == pytest.approx((-246, -115, -246), abs=1e-4)
    assert tuple(box.max) == pytest.approx((246, 115, 246), abs=1e-4)
    holes = [
        f for f in shape.faces()
        if f.geom_type == GeomType.CYLINDER and abs(f.radius - RIM["bolt_hole_radius_mm"]) < 1e-6
    ]  # fmt: skip
    centers = [f.axis_of_rotation.position for f in holes]
    assert len(centers) == RIM["bolt_count"]
    assert all(math.hypot(c.X, c.Z) == pytest.approx(56, abs=1e-6) for c in centers)
    angles = sorted(math.degrees(math.atan2(c.Z, c.X)) % 360 for c in centers)
    gaps = [(b - a) % 360 for a, b in zip(angles, [*angles[1:], angles[0]], strict=True)]
    assert gaps == pytest.approx([72] * 5, abs=1e-6)
    # Probe the solid: metal in every spoke, open windows between them, a hollow barrel.
    body = shape.solids()[0]
    for i in range(10):
        turn = i * PI / 5
        point = Vector(150 * math.cos(turn), 62, 150 * math.sin(turn))
        assert body.is_inside(point) is (i % 2 == 0)
    assert body.is_inside(Vector(202, 0, 0)) and not body.is_inside(Vector(150, 0, 0))


def test_loft_passes_through_its_middle_section(built):
    from build123d import Vector, import_brep

    body = import_brep(built["loft"].output / "part.brep").solids()[0]
    x, y, z, a, b = LOFT_SECTIONS[1]
    for turn in range(0, 360, 30):
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        assert body.is_inside(Vector(x, y + 0.999 * a * c, z + 0.999 * b * s))
        assert not body.is_inside(Vector(x, y + 1.001 * a * c, z + 1.001 * b * s))


def test_regeneration_and_concurrent_runs_agree(built, tmp_path):
    with ThreadPoolExecutor(3) as pool:
        runs = list(
            pool.map(lambda i: run_recipe(FOLDER / "rim.json", tmp_path / f"r{i}"), range(3))
        )
    first = built["rim"].report.measured
    for run in runs:
        measured = run.report.measured
        assert run.report.recipe_digest == built["rim"].report.recipe_digest
        assert measured.volume_mm3 == pytest.approx(first.volume_mm3, rel=1e-9)
        assert measured.faces == first.faces


def test_revolve_partial_turn_and_either_winding():
    points = [(10, 0), (14, 0), (14, 6), (10, 6)]
    for ring in (points, points[::-1]):
        step = {
            "op": "revolve", "id": "r", "axis": {"direction": (0, 1, 0)}, "angle_rad": PI / 2,
            "profile": {"kind": "polygon", "points": ring},
        }  # fmt: skip
        assert volume(step) == pytest.approx(ring_volume(points) / 4)
        step = {"op": "extrude", "id": "e", "distance": 5, "profile": step["profile"]}
        assert volume(step) == pytest.approx(4 * 6 * 5)


def test_curve_profile_with_line_and_arc():
    profile = {
        "kind": "curve",
        "start": (-10, 0),
        "segments": [
            {"kind": "line", "to": (10, 0)},
            {"kind": "arc", "through": (0, 10), "to": (-10, 0)},
        ],
    }
    step = {"op": "extrude", "id": "e", "distance": 4, "profile": profile}
    assert volume(step) == pytest.approx(PI * 100 / 2 * 4)


def test_spline_profile_loft_is_a_prism_between_equal_sections():
    profile = {
        "kind": "curve",
        "start": (0, 0),
        "segments": [
            {"kind": "line", "to": (40, 0)},
            {"kind": "spline", "through": [(30, 12), (10, 15)], "to": (0, 0)},
        ],
    }
    area = volume({"op": "extrude", "id": "e", "distance": 1, "profile": profile})
    sections = [
        {"profile": profile, "placement": {"translation_mm": (0, 0, z)}} for z in (0, 20, 50)
    ]
    assert volume({"op": "loft", "id": "l", "sections": sections}) == pytest.approx(50 * area)


def test_sweeps_match_area_times_path_length():
    bend = {"kind": "polyline", "points": [(0, 0, 0), (100, 0, 0), (100, 80, 0)]}
    step = {"op": "sweep", "id": "s", "profile": {"kind": "circle", "radius": 5}, "path": bend}
    assert volume({**step, "x_axis": (0, 0, 1)}) == pytest.approx(PI * 25 * 180, rel=1e-6)
    curve = {"kind": "spline", "points": [(0, 0, 0), (100, 0, 0), (200, 60, 30)]}
    swept = solids({**step, "path": curve, "x_axis": (0, 0, 1)})[0]
    from build123d import Edge

    length = Edge.make_spline(curve["points"]).length
    assert swept.volume == pytest.approx(PI * 25 * length, rel=1e-4)


def test_booleans_and_placement():
    a, b = box("a"), box("b", at=(5, 0, 0))
    for op, expected in (("union", 1500), ("cut", 500), ("intersect", 500)):
        assert volume(a, b, {"op": op, "id": "x", "target": "a", "tools": ["b"]}) == pytest.approx(
            expected
        )
    turned = {"rotation_xyzw": (0, H, 0, H), "translation_mm": (1, 2, 3)}  # Local Z to part X.
    placed = solids(
        box(size=(2, 4, 6)), {"op": "place", "id": "p", "target": "box", "transform": turned}
    )
    bounds = placed[0].bounding_box()
    assert tuple(bounds.min) == pytest.approx((1, 0, 2), abs=1e-5)
    assert tuple(bounds.max) == pytest.approx((7, 4, 4), abs=1e-5)


def test_fillet_and_chamfer_on_selected_edges():
    region = {"minimum_mm": (-20, -20, 0), "maximum_mm": (20, 20, 30), "curve": "line"}
    base = box(size=(20, 20, 30))
    corner = {"minimum_mm": (10, 10, 0), "maximum_mm": (10, 10, 30), "expected_count": 1}
    for op, removed in (("fillet", (1 - PI / 4) * 9), ("chamfer", 4.5)):
        step = {"op": op, "id": "t", "target": "box", "size": 3, "edges": corner}
        assert volume(base, step) == pytest.approx(12000 - removed * 30)
    step = {"op": "fillet", "id": "t", "target": "box", "size": 3}
    text = fails("edge_selection", base, {**step, "edges": {**region, "expected_count": 4}})
    assert text == "Selected 12 edges; expected 4"
    fails("kernel_error", base, {**step, "size": 25, "edges": corner}, step_id="t")


def test_kernel_failures_name_the_step_and_reason():
    axis = {"direction": (0, 1, 0)}
    turn = {"op": "revolve", "id": "r", "profile": SQUARE, "axis": axis}
    assert "crosses the revolve axis" in fails("invalid_axis", turn, step_id="r")
    off_plane = {**turn, "axis": {"direction": (0, 0, 1)}}
    assert "profile plane" in fails("invalid_axis", off_plane)
    a, far = box("a"), box("far", at=(100, 0, 0))
    fails("no_effect", a, far, {"op": "cut", "id": "c", "target": "a", "tools": ["far"]})
    fails("empty_result", a, far, {"op": "intersect", "id": "c", "target": "a", "tools": ["far"]})
    big = box("big", size=(50, 50, 50), at=(0, 0, -10))
    fails("empty_result", a, big, {"op": "cut", "id": "c", "target": "a", "tools": ["big"]})
    joined = {"op": "union", "id": "u", "target": "a", "tools": ["far"]}
    assert "2 solids; expected 1" in fails("solid_count", a, far, joined)
    assert volume(a, far, joined, expected_solids=2) == pytest.approx(2000)


def test_self_intersections_are_rejected():
    hairpin = {"kind": "spline", "points": [(0, 0, 0), (20, 0, 0), (20, 10, 0), (0, 10, 0)]}
    step = {
        "op": "sweep", "id": "s", "profile": {"kind": "circle", "radius": 8},
        "path": hairpin, "x_axis": (0, 0, 1),
    }  # fmt: skip
    fails("self_intersection", step, step_id="s")
    loop = {
        "kind": "curve", "start": (0, 0),
        "segments": [
            {"kind": "spline", "through": [(20, 20), (20, 0)], "to": (0, 20)},
            {"kind": "line", "to": (0, 0)},
        ],
    }  # fmt: skip
    fails("invalid_profile", {"op": "extrude", "id": "e", "profile": loop, "distance": 5})


def test_failed_run_keeps_evidence_and_never_creates_the_output(tmp_path):
    output = tmp_path / "bad"
    bad = recipe({"op": "revolve", "id": "r", "profile": SQUARE, "axis": {"direction": (0, 1, 0)}})
    with pytest.raises(CadError) as caught:
        run_recipe(bad, output)
    error = caught.value
    assert (error.code, error.step_id) == ("invalid_axis", "r")
    assert not output.exists() and list(tmp_path.iterdir()) == [error.evidence]
    assert json.loads((error.evidence / "failure.json").read_text("utf-8"))["code"] == error.code


def test_existing_output_is_never_overwritten(tmp_path):
    (tmp_path / "keep").mkdir()
    with pytest.raises(CadError, match="output_exists"):
        run_recipe(FOLDER / "box.json", tmp_path / "keep")
    assert [p.name for p in tmp_path.iterdir()] == ["keep"]


def test_timeout_and_cancellation_stop_the_worker(tmp_path):
    started = time.monotonic()
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "rim.json", tmp_path / "slow", timeout_s=0.2)
    assert caught.value.code == "timeout"
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "rim.json", tmp_path / "stop", cancelled=lambda: True)
    assert caught.value.code == "cancelled"
    assert time.monotonic() - started < 10
    names = sorted(p.name.rsplit("-", 1)[0] for p in tmp_path.iterdir())
    assert names == ["slow.failed", "stop.failed"]


def test_worker_gets_no_caller_secrets_and_crashes_are_reported(tmp_path, monkeypatch):
    from ves.cad import worker

    seen = {}

    def fake(command, **options):
        seen.update(options["env"])
        return real(
            [command[0], "-c", "import os; print('boom', flush=True); os._exit(9)"], **options
        )

    real = worker.Worker
    monkeypatch.setenv("VES_API_TOKEN", "not-a-real-token")
    monkeypatch.setattr(worker, "Worker", fake)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "crash")
    assert caught.value.code == "worker_crashed"
    assert "code 9: boom" in caught.value.message
    assert "VES_API_TOKEN" in os.environ and "VES_API_TOKEN" not in seen


def test_parent_rejects_tampered_artifacts(tmp_path, monkeypatch, built):
    from ves.cad import worker

    source = built["box"].output

    def fake(command, **options):
        stage = Path(options["cwd"])
        for name in ("part.step", "part.brep", "report.json"):
            (stage / name).write_bytes((source / name).read_bytes())
        (stage / "part.brep").write_bytes(b"changed")
        return real([command[0], "-c", "pass"], **options)

    real = worker.Worker
    monkeypatch.setattr(worker, "Worker", fake)
    with pytest.raises(CadError, match="part.brep does not match its digest"):
        run_recipe(FOLDER / "box.json", tmp_path / "tampered")


def only_evidence(folder, error):
    """The folder named by the error is the only thing the failed run left behind."""
    assert error.evidence.is_dir() and list(folder.iterdir()) == [error.evidence]
    assert ".failed-" in error.evidence.name


def replace_worker(monkeypatch, code, prepare=None):
    from ves.cad import worker

    real = worker.Worker

    def fake(command, **options):
        if prepare:
            prepare(Path(options["cwd"]))
        return real([command[0], "-c", code], **options)

    monkeypatch.setattr(worker, "Worker", fake)


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"volume_mm3": 1000 * (1 + 2e-6)}, "volume_relative"),
        ({"area_mm2": 600 * (1 - 2e-6)}, "area_relative"),
        ({"centroid_mm": [0, 2e-4, 0]}, "centroid_mm"),
        ({"bounds": {"minimum_mm": (-5, -5, -5), "maximum_mm": (5, 5, 5.0002)}}, "bounds_mm"),
        ({"volume_mm3": math.nan}, "volume_relative"),
        ({"solids": 2}, "solids changed from 1 to 2"),
        ({"faces": 7}, "faces changed from 6 to 7"),
        ({"valid": False}, "invalid solid"),
    ],
)
def test_read_back_comparison_rejects_each_kind_of_change(change, text):
    from ves.cad.kernel import compare

    source = {
        "valid": True,
        "solids": 1,
        "faces": 6,
        "volume_mm3": 1000.0,
        "area_mm2": 600.0,
        "centroid_mm": [0, 0, 0],
        "bounds": {"minimum_mm": (-5, -5, -5), "maximum_mm": (5, 5, 5)},
    }
    assert set(compare(source, source)) == set(TOLERANCES)
    with pytest.raises(CadError, match=text) as caught:
        compare(source, {**source, **change})
    assert caught.value.code == "roundtrip_mismatch"


def test_build_compares_the_file_it_wrote(tmp_path, monkeypatch):
    from ves.cad import kernel

    def shrunk(shape, path, **options):
        return write(shape.scale(0.999), path, **options)

    write = kernel.export_step
    monkeypatch.setattr(kernel, "export_step", shrunk)
    with pytest.raises(CadError, match="roundtrip_mismatch"):
        kernel.build(load_recipe(recipe(box())), tmp_path)


@pytest.mark.skipif(not MEMORY_LIMITED, reason="No memory limit on this system")
def test_memory_limit_is_applied_and_enforced(tmp_path, monkeypatch, built):
    from ves.cad import worker

    assert built["box"].report.memory_limit_bytes == worker.MEMORY_LIMIT_BYTES == 4 * 1024**3
    monkeypatch.setattr(worker, "MEMORY_LIMIT_BYTES", 128 * 1024**2)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "small")
    # The worker may lack the memory to report the reason itself, above all on Windows.
    assert caught.value.code in ("kernel_load_failed", "worker_crashed"), str(caught.value)
    only_evidence(tmp_path, caught.value)


@pytest.mark.skipif(sys.platform != "linux", reason="Uses a POSIX resource limit")
def test_report_gives_the_limit_that_is_in_force(tmp_path):
    script = (
        "import resource, sys; from pathlib import Path; from ves.cad.worker import run_recipe\n"
        "resource.setrlimit(resource.RLIMIT_AS, (3 * 1024**3, 3 * 1024**3))\n"
        "print(run_recipe(Path(sys.argv[1]), Path(sys.argv[2])).report.memory_limit_bytes)"
    )
    command = [sys.executable, "-c", script, str(FOLDER / "box.json"), str(tmp_path / "box")]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == str(3 * 1024**3), done.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="File size is limited on Linux only")
def test_file_size_limit_reports_an_export_failure(tmp_path, monkeypatch):
    low = "from ves.cad import worker; worker.FILE_LIMIT_BYTES = 8192; "
    replace_worker(monkeypatch, low + "raise SystemExit(worker.main())")
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "small")
    assert caught.value.code == "export_failed", str(caught.value)


def test_missing_artifact_is_a_cad_error_with_evidence(tmp_path, monkeypatch, built):
    source = built["box"].output

    def prepare(stage):
        for name in ("part.brep", "report.json"):
            (stage / name).write_bytes((source / name).read_bytes())

    replace_worker(monkeypatch, "pass", prepare)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "missing")
    assert caught.value.code == "file_error"
    only_evidence(tmp_path, caught.value)


def test_part_contract_mismatch_is_a_cad_error_with_evidence(tmp_path, monkeypatch, built):
    from ves.cad import worker

    def refuse(recipe, report):
        return PartDefinition.model_validate({})

    source = built["box"].output

    def prepare(stage):
        for name in ("part.step", "part.brep", "report.json"):
            (stage / name).write_bytes((source / name).read_bytes())

    replace_worker(monkeypatch, "pass", prepare)
    monkeypatch.setattr(worker, "part_definition", refuse)
    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "unfit")
    assert caught.value.code == "invalid_report"
    only_evidence(tmp_path, caught.value)


def test_failing_cancel_function_is_a_cad_error_with_evidence(tmp_path):
    def broken():
        raise RuntimeError("caller fault")

    with pytest.raises(CadError) as caught:
        run_recipe(FOLDER / "box.json", tmp_path / "broken", cancelled=broken)
    assert caught.value.code == "cancel_check_failed"
    only_evidence(tmp_path, caught.value)


def test_unusable_output_path_is_a_cad_error(tmp_path):
    (tmp_path / "file").write_text("x", "utf-8")
    for output in (tmp_path / "file" / "out", tmp_path / ("n" * 300)):
        with pytest.raises(CadError) as caught:
            run_recipe(FOLDER / "box.json", output)
        assert caught.value.code == "file_error" and caught.value.evidence is None
    assert [p.name for p in tmp_path.iterdir()] == ["file"]


def test_long_text_survives_whole_and_input_limit_ignores_the_rewrite(tmp_path):
    text = "\u00e9" * 1890 + " LICENCE-X"
    parameters = {f"p{i}": "\u00e9" * 500 for i in range(256)}
    data = recipe(box(), provenance=text, parameters=parameters)
    path = tmp_path / "recipe.json"
    sockets = json.loads(fixture_text("box"))["sockets"]
    data["sockets"] = [
        {
            **sockets[0],
            "socket_id": f"00000000-0000-4000-8000-{i:012d}",
            "name": f"s{i}",
            "mates_with": [f"{'m' * 90}{j}" for j in range(16)],
        }
        for i in range(256)
    ]
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    assert path.stat().st_size < 1024 * 1024
    result = run_recipe(path, tmp_path / "out")
    assert text in result.part.provenance and result.part.parameters == parameters


def test_briefly_locked_folder_is_renamed_after_a_retry(tmp_path, monkeypatch):
    from ves.cad import worker

    calls = []

    def locked_twice(self, target):
        calls.append(target)
        if len(calls) < 3:
            raise PermissionError(13, "in use")
        return rename(self, target)

    rename = Path.rename
    monkeypatch.setattr(Path, "rename", locked_twice)
    (tmp_path / "a").mkdir()
    worker._rename(tmp_path / "a", tmp_path / "b")
    assert len(calls) == 3 and [p.name for p in tmp_path.iterdir()] == ["b"]
    monkeypatch.setattr(worker, "RENAME_WAIT_S", 0)
    calls.clear()
    with pytest.raises(PermissionError):
        worker._rename(tmp_path / "b", tmp_path / "c")
