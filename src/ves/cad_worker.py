"""Allowlisted synthetic CAD fixture. Never evaluates user-supplied modeling code."""

import argparse
import hashlib
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def smoke(output: Path) -> dict:
    from build123d import Box, export_brep, export_step, import_brep, import_step

    output.mkdir(parents=True, exist_ok=False)
    box = Box(10, 20, 30)
    if not box.is_valid or abs(box.volume - 6000) > 1e-6:
        raise RuntimeError("CAD box validity or volume failed")
    step, brep = output / "box.step", output / "box.brep"
    export_step(box, step)
    export_brep(box, brep)
    artifacts = []
    for path, reader in ((step, import_step), (brep, import_brep)):
        restored = reader(path)
        extent = restored.bounding_box().size
        bounds = [extent.X, extent.Y, extent.Z]
        if not restored.is_valid or abs(restored.volume - 6000) > 1e-6:
            raise RuntimeError(f"Invalid roundtrip: {path.name}")
        if any(abs(a - b) > 1e-5 for a, b in zip(bounds, [10, 20, 30], strict=True)):
            raise RuntimeError(f"Dimension roundtrip failed: {path.name}")
        artifacts.append(
            {
                "file": path.name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "size_bytes": path.stat().st_size,
                "bounds_mm": bounds,
            }
        )
    try:
        kernel = {"distribution": "cadquery-ocp-novtk", "version": version("cadquery-ocp-novtk")}
    except PackageNotFoundError:
        kernel = {"distribution": "cadquery-ocp", "version": version("cadquery-ocp")}
    report = {
        "status": "pass",
        "fixture": "synthetic-box-10x20x30-mm",
        "author": "Codex through ChatGPT",
        "vehicle_input": False,
        "volume_mm3": box.volume,
        "build123d": version("build123d"),
        "kernel": kernel,
        "artifacts": artifacts,
        "limits": "STEP/BREP only; no Blender, GLB, surfacing or vehicle qualification",
    }
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(smoke(args.output)))


if __name__ == "__main__":
    main()
