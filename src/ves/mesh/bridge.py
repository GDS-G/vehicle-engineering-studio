"""Run the Blender worker and the Khronos validator as separate, time-limited processes."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from ves.assembly import Assembly
from ves.mesh.check import check_glb
from ves.mesh.job import MeshJob, Tolerance, write_job
from ves.mesh.tessellate import PartShape, build_job
from ves.mesh.toolchain import BLENDER_VERSION, ToolchainError, find_blender, find_validator

WORKER = Path(__file__).resolve().parents[3] / "workers" / "blender_export.py"
# Only what the process needs to start. Tokens and other settings never reach Blender.
_PASSED = ("PATH", "SYSTEMROOT", "WINDIR", "LANG", "LD_LIBRARY_PATH", "NUMBER_OF_PROCESSORS")


class BridgeError(RuntimeError):
    pass


@dataclass(frozen=True)
class Export:
    glb: Path
    job: MeshJob
    job_sha256: str
    glb_sha256: str


def _run(command: list[str], timeout: float, **options) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=timeout, **options
        )
    except subprocess.TimeoutExpired as error:
        raise BridgeError(
            f"{Path(command[0]).name} exceeded {timeout} s and was stopped"
        ) from error


def run_blender(
    job: MeshJob, output: Path, *, timeout: float = 300, worker: Path = WORKER
) -> Export:
    """Write job.json and assembly.glb into a new folder."""
    blender = find_blender()
    if blender is None:
        raise ToolchainError("VES_BLENDER_PATH is not set. See docs/runbooks/blender.md")
    if not worker.is_file():
        raise BridgeError("Blender worker not found; run from a source checkout")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    job_path, glb = output / "job.json", output / "assembly.glb"
    job_digest = write_job(job, job_path)
    with tempfile.TemporaryDirectory(prefix="ves-blender-") as home:
        environment = {k: os.environ[k] for k in _PASSED if k in os.environ}
        environment |= {
            "HOME": home,
            "USERPROFILE": home,
            "APPDATA": home,
            "TEMP": home,
            "TMP": home,
            "TMPDIR": home,
            "BLENDER_USER_RESOURCES": home,
        }
        result = _run(
            [
                str(blender),
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "--offline-mode",
                "--python-exit-code",
                "3",
                "--python",
                str(worker),
                "--",
                "--job",
                str(job_path),
                "--output",
                str(glb),
            ],
            timeout,
            cwd=home,
            env=environment,
        )
    (output / "blender.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    if result.returncode or not glb.is_file():
        tail = "\n".join((result.stdout + result.stderr).splitlines()[-15:])
        raise BridgeError(f"Blender failed with exit code {result.returncode}\n{tail}")
    if f"VES_BLENDER_VERSION {BLENDER_VERSION}" not in result.stdout:
        raise BridgeError("The worker did not confirm the pinned Blender version")
    return Export(glb, job, job_digest, hashlib.sha256(glb.read_bytes()).hexdigest())


def run_validator(glb: Path, *, timeout: float = 120) -> dict | None:
    """Khronos glTF Validator report, or None when VES_GLTF_VALIDATOR_PATH is unset."""
    validator = find_validator()
    if validator is None:
        return None
    result = _run([str(validator), "-o", "-a", str(glb)], timeout)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise BridgeError(f"glTF Validator gave no report: {result.stderr[-500:]}") from error


def export_assembly(
    assembly: Assembly,
    shapes: Mapping[tuple[UUID, int], PartShape],
    output: Path,
    *,
    tolerance: Tolerance | None = None,
    timeout: float = 300,
) -> dict:
    """Tessellate, export, then read the GLB back without Blender. Writes report.json."""
    export = run_blender(build_job(assembly, shapes, tolerance), output, timeout=timeout)
    report = check_glb(export.glb.read_bytes(), assembly, export.job, export.job_sha256)
    validation = run_validator(export.glb)
    issues = validation["issues"] if validation else None
    report |= {
        "blender": BLENDER_VERSION,
        "job_sha256": export.job_sha256,
        "glb_sha256": export.glb_sha256,
        "gltf_validator": {
            "version": validation["validatorVersion"],
            "errors": issues["numErrors"],
            "warnings": issues["numWarnings"],
            "messages": issues["messages"],
        }
        if validation
        else "not_run",
    }
    if issues and issues["numErrors"]:
        report["status"] = "fail"
    path = export.glb.with_name("report.json")
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report
