"""Run the Blender worker and the Khronos validator as separate, time-limited processes."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from ves.assembly import Assembly
from ves.mesh.check import check_glb
from ves.mesh.job import MeshJob, Tolerance, write_job
from ves.mesh.tessellate import PartShape, build_job
from ves.mesh.toolchain import BLENDER_VERSION, ToolchainError, find_blender, find_validator
from ves.process import Worker


def _find_worker() -> Path:
    """The wheel ships the script beside this module. A source checkout keeps it in workers/."""
    here = Path(__file__).resolve()
    packaged = here.with_name("blender_export.py")
    return packaged if packaged.is_file() else here.parents[3] / "workers" / packaged.name


WORKER = _find_worker()
# Only what the process needs to start. Tokens and other settings never reach Blender.
MEMORY_MB = 8192
_PASSED = ("PATH", "SYSTEMROOT", "WINDIR", "LANG", "LD_LIBRARY_PATH", "NUMBER_OF_PROCESSORS")


class BridgeError(RuntimeError):
    """code is timeout, cancelled, blender_failed, version_unconfirmed, worker_missing or
    validator_failed. Only blender_failed, a crash or bad exit code, may be worth a retry."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class Export:
    """glb is not checked yet, and its name says so."""

    glb: Path
    job: MeshJob
    job_sha256: str


def _write_report(folder: Path, report: dict) -> dict:
    text = json.dumps(report, indent=2, allow_nan=False) + "\n"
    (folder / "report.json").write_text(text, encoding="utf-8")
    return report


def _write_failure(folder: Path, job_sha256: str, stage: str, error: Exception):
    _write_report(
        folder,
        {
            "status": "fail",
            "stage": stage,
            "error": f"{type(error).__name__}: {error}",
            "code": getattr(error, "code", None),
            "blender": BLENDER_VERSION,
            "job_sha256": job_sha256,
        },
    )


def _wait(worker: Worker, timeout: float, cancelled: Callable[[], bool] | None) -> int:
    deadline = time.monotonic() + timeout
    while True:
        try:
            return worker.wait(0.1)
        except subprocess.TimeoutExpired:
            if cancelled and cancelled():
                raise BridgeError("cancelled", "Blender was cancelled by the caller") from None
            if time.monotonic() >= deadline:
                raise BridgeError(
                    "timeout", f"Blender exceeded {timeout:g} s and was stopped"
                ) from None


def _start_blender(blender, script, arguments, expected, timeout, cancelled, memory_mb):
    """Run the script and require the expected file, which decides where the log goes."""
    output = expected.parent
    log_path = output / "blender.log"
    with tempfile.TemporaryDirectory(prefix="ves-blender-", ignore_cleanup_errors=True) as home:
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
        command = [str(blender), "--background", "--factory-startup", "--disable-autoexec"]
        command += ["--offline-mode", "--python-exit-code", "3", "--python", str(script), "--"]
        command += [str(a) for a in arguments]
        try:
            # Writing straight to the log keeps Blender's output even when it is stopped.
            with log_path.open("wb") as log:
                worker = Worker(
                    command,
                    cwd=Path(home),
                    env=environment,
                    log=log,
                    memory_bytes=memory_mb * 1024**2 or None,
                )
                with worker:  # Leaving it stops Blender and everything it started.
                    code = _wait(worker, timeout, cancelled)
        finally:
            for crash in Path(home).glob("*.crash.txt"):
                shutil.copyfile(crash, output / crash.name)
    text = log_path.read_text("utf-8", errors="replace")
    if code or not expected.is_file():
        tail = "\n".join(text.splitlines()[-15:])
        raise BridgeError("blender_failed", f"Blender failed with exit code {code}\n{tail}")
    if f"VES_BLENDER_VERSION {BLENDER_VERSION}" not in text:
        raise BridgeError(
            "version_unconfirmed", "The worker did not confirm the pinned Blender version"
        )


def run_worker(
    job: MeshJob,
    output: Path,
    name: str,
    extra: Mapping[str, str],
    *,
    timeout: float,
    worker: Path,
    cancelled: Callable[[], bool] | None,
    memory_mb: int,
) -> str:
    """Run a worker script that must create the file name in a new folder. Returns the job digest.

    extra holds further input files: the script argument and the text to write as <argument>.json.
    """
    blender = find_blender()
    if blender is None:
        raise ToolchainError("VES_BLENDER_PATH is not set. See docs/runbooks/blender.md")
    if not worker.is_file():
        raise BridgeError("worker_missing", f"Blender worker not found: {worker}")
    output.mkdir(parents=True, exist_ok=False)
    job_path = output / "job.json"
    digest = write_job(job, job_path)
    try:
        arguments = ["--job", job_path, "--output", output / name]
        for argument, text in extra.items():
            path = output / f"{argument}.json"
            path.write_text(text, encoding="utf-8")
            arguments += [f"--{argument}", path]
        _start_blender(blender, worker, arguments, output / name, timeout, cancelled, memory_mb)
    except Exception as error:
        _write_failure(output, digest, "blender", error)
        raise
    return digest


def run_blender(
    job: MeshJob,
    output: Path,
    *,
    timeout: float = 300,
    worker: Path = WORKER,
    cancelled: Callable[[], bool] | None = None,
    memory_mb: int = MEMORY_MB,
) -> Export:
    """Write job.json and assembly.unverified.glb into a new folder.

    cancelled is polled every 0.1 s and stops Blender when it returns True. memory_mb caps
    Blender on Windows and Linux, and 0 removes the limit. Any failure leaves report.json with
    status fail.
    """
    glb = output.resolve() / "assembly.unverified.glb"
    digest = run_worker(
        job,
        glb.parent,
        glb.name,
        {},
        timeout=timeout,
        worker=worker,
        cancelled=cancelled,
        memory_mb=memory_mb,
    )
    return Export(glb, job, digest)


def run_validator(glb: Path, *, timeout: float = 120) -> dict | None:
    """Khronos glTF Validator report, or None when VES_GLTF_VALIDATOR_PATH is unset."""
    validator = find_validator()
    if validator is None:
        return None
    try:
        result = subprocess.run(
            [str(validator), "-o", "-a", str(glb)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired as error:
        raise BridgeError(
            "validator_failed", f"glTF Validator exceeded {timeout:g} s and was stopped"
        ) from error
    except json.JSONDecodeError as error:
        raise BridgeError(
            "validator_failed", f"glTF Validator gave no report: {result.stderr[-500:]}"
        ) from error


def _verify(export: Export, assembly: Assembly) -> dict:
    data = export.glb.read_bytes()
    report = check_glb(data, assembly, export.job, export.job_sha256)
    validation = run_validator(export.glb)
    issues = validation["issues"] if validation else None
    report |= {
        "blender": BLENDER_VERSION,
        "job_sha256": export.job_sha256,
        "glb_sha256": hashlib.sha256(data).hexdigest(),
        # Unverified means the caller supplied a shape that no declared BREP artifact vouches for.
        "cad_sources": [
            {
                "part_id": str(part.part_id),
                "revision": part.revision,
                "slug": part.slug,
                "brep": part.source_brep,
                "verified": part.source_brep is not None,
            }
            for part in export.job.parts
        ],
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
    return report


def export_assembly(
    assembly: Assembly,
    shapes: Mapping[tuple[UUID, int], PartShape],
    output: Path,
    *,
    tolerance: Tolerance | None = None,
    timeout: float = 300,
    cancelled: Callable[[], bool] | None = None,
    memory_mb: int = MEMORY_MB,
) -> dict:
    """Tessellate, export, then read the GLB back without Blender.

    The folder always receives report.json. The file is named assembly.glb only after a pass.
    """
    job = build_job(assembly, shapes, tolerance)
    export = run_blender(job, output, timeout=timeout, cancelled=cancelled, memory_mb=memory_mb)
    folder = export.glb.parent
    try:
        report = _write_report(folder, _verify(export, assembly))
        if report["status"] == "pass":
            export.glb.rename(folder / "assembly.glb")
    except Exception as error:
        _write_failure(folder, export.job_sha256, "check", error)
        raise
    return report
