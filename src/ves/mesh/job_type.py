"""The blender-export job: one project revision to one checked GLB file.

check_ready and check_assembly run in the service, so nothing heavy is imported at the top.
build runs only in a job worker process.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from pathlib import Path
from typing import Annotated

from pydantic import Field

from ves.assembly import Assembly, Contract, PartDefinition
from ves.cad.report import PRELIMINARY_LABEL
from ves.mesh.job import Tolerance
from ves.service import DomainError

TOOLS = ("VES_BLENDER_PATH", "VES_GLTF_VALIDATOR_PATH")
MAX_TIMEOUT_S = 3600  # The longest a job may run. The job's own limit normally stops it sooner.
SHOWN_FINDINGS = 5

# Every BridgeError code, and whether another attempt with the same input could end differently.
RETRYABLE = {
    "blender_failed": True,
    "cancelled": False,
    "timeout": False,
    "validator_failed": False,
    "version_unconfirmed": False,
    "worker_missing": False,
}


class ExportTolerance(Tolerance):
    """Finer meshes than this only cost time, and the CAD kernel fails far below it."""

    chordal_mm: Annotated[float, Field(ge=0.001, le=100, allow_inf_nan=False)] = 0.5
    angular_rad: Annotated[float, Field(ge=0.01, le=math.pi / 2, allow_inf_nan=False)] = 0.2


class BlenderExportParams(Contract):
    tolerance: ExportTolerance = Field(default_factory=ExportTolerance)


def check_ready() -> str | None:
    """What this computer still needs, or None. Versions are checked when the job runs."""
    for name in TOOLS:
        value = os.environ.get(name, "").strip()
        # Workers start in another folder, where a relative path means something else.
        if not value or not Path(value).is_absolute() or not Path(value).is_file():
            return f"{name} must be the full path of the pinned tool. See docs/runbooks/blender.md"
    return None


def used_parts(assembly: Assembly) -> list[PartDefinition]:
    used = {(i.part_id, i.part_revision) for i in assembly.instances}
    return [p for p in assembly.parts if (p.part_id, p.revision) in used]


def brep_digest(part: PartDefinition) -> str:
    """The one BREP file that a part is exported from."""
    name = f"{part.slug} revision {part.revision}"
    breps = {a.artifact_id for a in part.artifacts if a.role == "brep"}
    if len(breps) != 1:
        raise DomainError("not_exportable", f"{name} needs exactly one BREP file")
    if len(part.material_slots) > 1:
        # The part contract does not say which face uses which slot, so the export would guess.
        raise DomainError(
            "not_exportable",
            f"{name} has {len(part.material_slots)} material slots, and VES cannot tell which face "
            "uses which. Split it into one part per material, or define a revision with one slot",
        )
    return breps.pop()


def check_assembly(assembly: Assembly | None):
    """Refuse what can never be exported before a job is queued."""
    if assembly is None or not assembly.instances:
        raise DomainError("not_exportable", "The project has no placed parts")
    for part in used_parts(assembly):
        brep_digest(part)


def load_shapes(assembly: Assembly, artifact_root: Path) -> dict:
    from ves.jobs import JobFailure
    from ves.mesh.tessellate import load_brep

    shapes = {}
    for part in used_parts(assembly):
        path = artifact_root / brep_digest(part).removeprefix("sha256:")
        name = f"The BREP file of {part.slug} revision {part.revision}"
        try:
            shapes[part.part_id, part.revision] = load_brep(part, path)
        except FileNotFoundError as error:
            raise JobFailure("artifact_missing", f"{name} is not in the store") from error
        except ValueError as error:  # The bytes do not match their digest, or are not a shape.
            raise JobFailure("artifact_corrupt", f"{name} cannot be used: {error}") from error
    return shapes


def summarize(findings: list[dict]) -> str:
    lines = [f"{f['rule']}: {f['message']}" for f in findings[:SHOWN_FINDINGS]]
    if len(findings) > SHOWN_FINDINGS:
        lines.append(f"and {len(findings) - SHOWN_FINDINGS} more in report.json")
    return "; ".join(lines) or "The glTF Validator reported errors. See report.json"


def add_origin(report: dict, assembly: Assembly, base_revision: int) -> dict:
    """The GLB carries no label, so the report says what it was made from."""
    provenance = {(str(p.part_id), p.revision): p.provenance for p in used_parts(assembly)}
    sources = [
        {**source, "provenance": provenance[source["part_id"], source["revision"]]}
        for source in report["cad_sources"]
    ]
    preliminary = sum(s["provenance"].startswith(PRELIMINARY_LABEL) for s in sources)
    return {
        **report,
        "base_revision": base_revision,
        "preliminary_parts": preliminary,
        "cad_sources": sources,
    }


def build(context) -> dict:
    """context is a ves.jobs.JobContext with the assembly of the job's base revision."""
    from ves.jobs import JobFailure
    from ves.mesh.bridge import BridgeError, export_assembly
    from ves.mesh.check import GlbError
    from ves.mesh.toolchain import ToolchainError

    # Blender's temporary profile goes in the job folder, so it is removed even after a hard stop.
    tempfile.tempdir = str(context.output.parent)
    try:
        check_assembly(context.assembly)
        shapes = load_shapes(context.assembly, context.artifact_root)
        report = export_assembly(
            context.assembly,
            shapes,
            context.output,
            tolerance=context.params.tolerance,
            timeout=MAX_TIMEOUT_S,
        )
    except BridgeError as error:
        raise JobFailure(error.code, str(error), RETRYABLE[error.code]) from error
    except DomainError as error:
        raise JobFailure(error.code, error.message) from error
    except ToolchainError as error:
        raise JobFailure("toolchain_error", str(error)) from error
    except GlbError as error:
        raise JobFailure("export_check_failed", str(error)) from error
    except ValueError as error:
        raise JobFailure("invalid_geometry", str(error)) from error
    except OSError as error:  # A full disk, or a file held open by another program.
        raise JobFailure("file_error", str(error), True) from error
    except Exception as error:
        # Kernel errors share no base class in Python. The same shape always fails the same way.
        if not type(error).__module__.startswith("OCP."):
            raise
        message = f"The CAD kernel failed: {type(error).__name__} {error}".strip()
        raise JobFailure("invalid_geometry", message) from error
    if report["status"] != "pass":
        raise JobFailure("export_check_failed", summarize(report["findings"]))
    if report["gltf_validator"] == "not_run":
        raise JobFailure("toolchain_error", "The glTF Validator did not run")
    report = add_origin(report, context.assembly, context.base_revision)
    text = json.dumps(report, indent=2, allow_nan=False) + "\n"
    (context.output / "report.json").write_text(text, encoding="utf-8")
    # Only the checked file and its full report are kept. The mesh job can be made again from the
    # project revision, and can be larger than the store allows.
    for name in ("job.json", "blender.log"):
        (context.output / name).unlink()
    return {k: v for k, v in report.items() if k != "cad_sources"}  # Long, and in report.json.
