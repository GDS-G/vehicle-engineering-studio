"""Measures finished parts together in one process: distances and overlaps.

This stands in for the solid fit checks planned for ves.cad and can be replaced by them.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from ves.cad.report import CadError
from ves.process import Worker

MEMORY_LIMIT_BYTES = 4 * 1024**3
ENVIRONMENT = {
    "APPDATA", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "LOCALAPPDATA", "PATH", "SYSTEMROOT",
    "TEMP", "TMP", "TMPDIR", "USERPROFILE", "WINDIR",
}  # fmt: skip


def measure(request: dict, folder: Path, timeout_s: float) -> dict:
    """folder must exist. The request names BREP files, cylinders, points and pairs."""
    (folder / "measure-request.json").write_text(json.dumps(request, indent=1), "utf-8")
    log_path = folder / "measure.log"
    with log_path.open("wb") as log:
        worker = Worker(
            [sys.executable, "-I", "-m", "ves.generators.measure"],
            cwd=folder,
            env={k: v for k, v in os.environ.items() if k.upper() in ENVIRONMENT},
            log=log,
            memory_bytes=MEMORY_LIMIT_BYTES,
        )
        with worker:
            try:
                code = worker.wait(timeout_s)
            except subprocess.TimeoutExpired:
                raise CadError("timeout", f"Measuring took over {timeout_s:g} seconds") from None
    if code != 0:
        tail = log_path.read_text("utf-8", "replace").strip().splitlines()[-1:]
        raise CadError("worker_crashed", f"Measuring failed: {tail[0] if tail else 'no output'}")
    return json.loads((folder / "measure-result.json").read_text("utf-8"))


def _gap(a, b) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    found = BRepExtrema_DistShapeShape(a.wrapped, b.wrapped)
    if not found.IsDone():
        raise RuntimeError("The kernel found no distance")
    return found.Value()


def _shared_volume(a, b) -> float:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    common = BRepAlgoAPI_Common(a.wrapped, b.wrapped)
    if not common.IsDone():
        raise RuntimeError("The kernel could not intersect the parts")
    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(common.Shape(), properties)
    return abs(properties.Mass())


def run(request: dict) -> dict:
    from build123d import Plane, Solid, Vertex, import_brep

    shapes, result = {}, {"points": {}, "pairs": {}}
    for name, file in request["parts"].items():
        solids = import_brep(Path(file)).solids()
        if len(solids) != 1:
            raise RuntimeError(f"{name} has {len(solids)} solids; expected 1")
        shapes[name] = solids[0]
    for name, c in request["cylinders"].items():
        x, y, z = c["centre"]
        plane = Plane((x, y - c["width"] / 2, z), z_dir=(0, 1, 0))
        shapes[name] = Solid.make_cylinder(c["radius"], c["width"], plane)
    for name, point in request["points"].items():
        shell = shapes[point["part"]].shell()
        result["points"][name] = _gap(shell, Vertex(*point["at"]))
    for a, b in request["pairs"]:
        gap = _gap(shapes[a], shapes[b])
        # The distance does not depend on the kernel's intersections, which have failed before.
        volume = _shared_volume(shapes[a], shapes[b]) if gap < 1e-6 else 0.0
        result["pairs"][f"{a}/{b}"] = {"gap_mm": gap, "overlap_mm3": volume}
    return result


def main() -> int:
    folder = Path.cwd()
    request = json.loads((folder / "measure-request.json").read_text("utf-8"))
    (folder / "measure-result.json").write_text(json.dumps(run(request), indent=1), "utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
