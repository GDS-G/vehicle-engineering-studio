"""Writes finished parts as one STEP assembly and one GLB, in a process of its own.

Both keep the parts apart: one named product or node for each. The GLB is in metres with Y up, as
glTF demands; the turn from the project frame is on its root node.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

from ves.generators.measure import run_worker, work

STEP_TIMESTAMP = "2000-01-01T00:00:00"  # The same parts give the same file.
SURFACE_MM = 1.0  # Largest distance between the pictures' triangles and the surface.
ANGLE_RAD = 0.3
ASSEMBLY, GLB = "assembly.step", "vehicle.glb"
_JSON_CHUNK = 0x4E4F534A


def export(parts: dict[str, Path], folder: Path, timeout_s: float) -> dict:
    """parts: name to BREP file. Writes assembly.step and vehicle.glb into the folder."""
    request = {"parts": {name: str(file) for name, file in parts.items()}}
    return run_worker("ves.generators.export", "export", request, folder, timeout_s)


def _name_nodes(data: bytes, parts: list[str]) -> bytes:
    """Marks the node of each part, so that readers need not rely on its name."""
    size, kind = struct.unpack_from("<II", data, 12)
    if kind != _JSON_CHUNK:
        raise RuntimeError("The GLB does not begin with its description")
    document = json.loads(data[20 : 20 + size])
    nodes = {n.get("name"): n for n in document["nodes"] if "mesh" in n or "children" in n}
    for name in parts:
        if name not in nodes:
            raise RuntimeError(f"The GLB has no node for {name}")
        nodes[name]["extras"] = {"ves_part": name}
    text = json.dumps(document, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    rest = data[20 + size :]
    head = struct.pack("<4sII", b"glTF", 2, 20 + len(text) + len(rest))
    return head + struct.pack("<II", len(text), _JSON_CHUNK) + text + rest


def run(request: dict) -> dict:
    from build123d import Compound, Unit, export_gltf, export_step, import_brep
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools

    shapes = []
    for name, file in request["parts"].items():
        solid = import_brep(Path(file)).solids()[0]
        # export_gltf keeps a mesh that is fine enough. Its own would take the distance as a share
        # of each edge, and a long roof would get flat places 10 mm below the surface.
        BRepTools.Clean_s(solid.wrapped)
        BRepMesh_IncrementalMesh(solid.wrapped, SURFACE_MM, False, ANGLE_RAD, True)
        solid.label = name
        shapes.append(solid)
    whole = Compound(label="vehicle", children=shapes)
    if not export_step(whole, ASSEMBLY, timestamp=STEP_TIMESTAMP):
        raise RuntimeError("The STEP assembly could not be written")
    made = export_gltf(
        whole,
        GLB,
        unit=Unit.MM,
        binary=True,
        linear_deflection=SURFACE_MM,
        angular_deflection=ANGLE_RAD,
    )
    if not made:
        raise RuntimeError("The GLB could not be written")
    Path(GLB).write_bytes(_name_nodes(Path(GLB).read_bytes(), list(request["parts"])))
    return {"assembly": ASSEMBLY, "glb": GLB}


if __name__ == "__main__":
    raise SystemExit(work("export", run))
