"""The readings of a vehicle, shared between processes. All data is invented."""

import importlib.util
import json
import subprocess
import sys
import time

import pytest

from ves.cad.report import CadError
from ves.generators import measure as measuring
from ves.generators.measure import _joined, _shares, measure, run_shares


@pytest.mark.parametrize("count", [1, 2, 4, 50])
def test_every_reading_is_in_one_share_only(count):
    request = {
        "parts": {"frame": "f", "body": "b", "hood": "h", "door": "d"},
        "cylinders": {"tyre": {}},
        "points": {"low": 1},
        "lines": {"roof": 2},
        "skin": {},
        "seams": {f"s{i}": {"part": "hood" if i < 30 else "door"} for i in range(40)},
        "seam_lines": {"hood": 3},
        "skins": {"hood": [0, 0, 1], "door": [0, 1, 0]},
        "walls": {f"w{i}": i for i in range(120)},
        "covers": {"w7": "door", "w110": "hood"},
        "pairs": [["body", "frame"], ["body", "tyre"], ["body", "hood"]],
        "overlap_limit_mm3": 10.0,
    }
    shares = _shares(request, count)
    assert 1 <= len(shares) <= count
    for key in ("points", "lines", "seams", "seam_lines", "skins", "walls", "covers"):
        names = [name for share in shares for name in share[key]]
        assert sorted(names) == sorted(request[key]), key
    assert sorted(p for s in shares for p in s["pairs"]) == sorted(request["pairs"])
    assert sorted(p for s in shares for p in s["measured"]) == sorted(request["parts"])
    for share in shares:  # A cover belongs to its wall, a line to the skin of its panel.
        assert share["covers"].keys() <= share["walls"].keys()
        assert share["seam_lines"].keys() <= share["skins"].keys()
        assert share["parts"] == request["parts"] and share["cylinders"] == request["cylinders"]

    def answer(share):
        return {
            "parts": {p: p for p in share["measured"]},
            "walls": dict(share["walls"]),
            "depths": dict(share["walls"]),
            "skins": dict(share["skins"]),
            "seam_lines": dict(share["seam_lines"]),
            "pairs": {f"{a}/{b}": 0 for a, b in share["pairs"]},
            "points": dict(share["points"]),
        }

    joined = _joined(request, [answer(share) for share in shares])
    assert joined == answer({**request, "measured": list(request["parts"])})
    assert list(joined["walls"]) == list(request["walls"])
    assert list(joined["pairs"]) == ["body/frame", "body/tyre", "body/hood"]
    del joined["walls"]["w3"]
    with pytest.raises(CadError, match="no walls for w3"):
        _joined(request, [joined])


def test_an_error_in_one_process_fails_the_measuring(tmp_path, monkeypatch):
    def worker(module, name, request, folder, *_):
        if "hood" in request["measured"]:
            raise CadError("worker_crashed", "The measure step failed: no memory")
        return {"parts": {p: {} for p in request["measured"]}}

    monkeypatch.setattr(measuring, "run_worker", worker)
    monkeypatch.setattr(measuring, "_cores", lambda: 4)
    request = {key: {} for key in ("cylinders", "points", "lines", "skin", "walls")}
    request |= {"parts": dict.fromkeys(("frame", "hood", "body"), ""), "pairs": []}
    with pytest.raises(CadError, match="no memory"):
        measure(request, tmp_path, 9)


def test_shares_start_one_after_the_other_and_answer_in_order(tmp_path, monkeypatch):
    running, most, seen = set(), [], []

    def worker(module, name, request, folder, timeout_s, memory):
        running.add(request["n"])
        most.append(len(running))
        seen.append((folder.name, memory))
        time.sleep(0.05)
        running.discard(request["n"])
        if request["n"] == bad:
            raise CadError("worker_crashed", "no memory")
        return {"n": request["n"]}

    bad = None
    monkeypatch.setattr(measuring, "run_worker", worker)
    monkeypatch.setattr(measuring, "_cores", lambda: 2)
    shares = [{"n": n} for n in range(7)]
    assert run_shares("m", "look", shares, tmp_path, 9) == shares
    assert max(most) == 2 and sorted(f for f, _ in seen) == [f"look-{n}" for n in range(1, 8)]
    assert {m for _, m in seen} == {measuring.SHARE_LIMIT_BYTES}

    seen.clear()
    run_shares("m", "look", shares[:1], tmp_path, 9)
    assert seen == [("look-1", measuring.MEMORY_LIMIT_BYTES)]

    for few in shares[:1], shares:  # A given limit is the same for one process and for several.
        seen.clear()
        run_shares("m", "look", few, tmp_path, 9, 3 * 1024**3)
        assert {m for _, m in seen} == {3 * 1024**3}

    seen.clear()
    bad = 0
    with pytest.raises(CadError, match="no memory"):
        run_shares("m", "look", shares, tmp_path, 9)
    assert len(seen) < 7
    bad = None
    with pytest.raises(CadError, match="took over 0.12 s"):
        run_shares("m", "look", shares, tmp_path, 0.12)


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_one_process_measures_the_same_as_four(tmp_path, monkeypatch):
    from build123d import Box, Pos, export_brep

    solids = {
        "body": Box(900, 600, 100) - Pos(0, 0, 50) * Box(406, 306, 90),
        "hood": Pos(0, 0, 49.5) * Box(400, 300, 1),
        "frame": Pos(0, 0, -80) * Box(900, 500, 40),
    }
    for name, solid in solids.items():
        export_brep(solid.solids()[0], tmp_path / f"{name}.brep")
    up, out = [0.0, 0.0, 1.0], [0.0, 1.0, 0.0]
    line = {"others": ["body", "frame"], "facing": up, "depth_mm": 0.5}
    seams = {
        f"hood@{x}": {"part": "hood", "others": ["body"], "at": [x, 151.0, 50.0], "out": up}
        for x in range(-180, 181, 20)
    }
    request = {
        "parts": {name: str(tmp_path / f"{name}.brep") for name in solids},
        "cylinders": {"tyre": {"centre": [0, 0, -300], "radius": 100, "width": 80}},
        "points": {"deck": {"part": "body", "at": [300.0, 0.0, 60.0]}},
        "lines": {},
        "skin": {"deck": {"part": "body", "at": [300.0, 0.0, 55.0], "out": up, "along": ""}},
        "walls": {f"side@{x}": [[x, 300.0, 0.0], out] for x in range(-400, 401, 10)},
        "covers": {"side@0": "hood"},
        "seams": seams,
        "seam_lines": {"hood": line | {"corners": 4, "inward_bends": 0}},
        "skins": {"hood": up},
        "pairs": [["body", "frame"], ["body", "hood"], ["frame", "tyre"], ["frame", "hood"]],
        "overlap_limit_mm3": 10.0,
    }
    found, used = [], []
    for cores in (1, 4):
        monkeypatch.setattr(measuring, "_cores", lambda cores=cores: cores)
        folder = tmp_path / str(cores)
        folder.mkdir()
        found.append(measure(request, folder, 300))
        used.append(len(list(folder.glob("measure-*"))))
    assert used == [1, 4]
    assert json.dumps(found[0]) == json.dumps(found[1])
    assert found[0]["seam_lines"]["hood"]["least"]["value"] == pytest.approx(3, abs=0.01)
    assert found[0]["pairs"]["body/hood"]["gap_mm"] == pytest.approx(3, abs=0.01)


def test_a_worker_reserves_no_memory_for_each_core(tmp_path, monkeypatch):
    """With 12 cores and more that was more than a share may take."""
    given = []

    class Worker(measuring.Worker):
        def __init__(self, command, **more):
            given.append(more["env"])
            raise CadError("worker_crashed", "seen")

    monkeypatch.setattr(measuring, "Worker", Worker)
    names = "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "MALLOC_ARENA_MAX"
    for name in names:
        monkeypatch.setenv(name, "16")
    with pytest.raises(CadError, match="seen"):
        run_shares("m", "look", [{}], tmp_path, 9)
    assert [given[0][name] for name in names] == ["1", "1", "1", "2"]


def test_no_process_is_left_when_the_step_is_killed(tmp_path):
    """As when a job is cancelled. Each share writes on until it is stopped."""
    beat = "import time\nwhile True:\n    open('beat', 'a').write('.')\n    time.sleep(0.05)"
    step = f"""
import sys
from pathlib import Path
from ves.generators import measure
real = measure.Worker
measure.Worker = lambda command, **more: real([sys.executable, "-c", {beat!r}], **more)
measure._cores = lambda: 2
measure.run_shares("m", "look", [{{}}, {{}}], Path({str(tmp_path)!r}), 60)
"""
    files = [tmp_path / f"look-{n}/beat" for n in (1, 2)]

    def sizes():
        return [f.stat().st_size if f.exists() else 0 for f in files]

    def wait(until):
        end = time.monotonic() + 30
        while not until() and time.monotonic() < end:
            time.sleep(0.1)
        return until()

    def quiet():
        before = sizes()
        time.sleep(1)
        return sizes() == before

    with subprocess.Popen([sys.executable, "-c", step]) as parent:
        try:
            assert wait(lambda: all(sizes()))
        finally:
            parent.kill()
    assert wait(quiet)
