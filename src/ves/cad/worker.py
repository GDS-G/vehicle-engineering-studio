"""Runs one recipe in its own process. run_recipe is the only supported entry point.

Every call starts a new interpreter, so kernel objects never cross a thread or a process.
Callers receive plain data and files.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from ves.assembly import PartDefinition
from ves.cad.recipe import MAX_RECIPE_BYTES, Recipe, recipe_digest
from ves.cad.report import TOLERANCES, CadError, CadReport, part_definition
from ves.process import Worker, applied_memory_limit

DEFAULT_TIMEOUT_S = 120.0
MAX_TIMEOUT_S = 3600.0
MEMORY_LIMIT_BYTES = 4 * 1024**3
FILE_LIMIT_BYTES = 512 * 1024**2
RENAME_WAIT_S = 5.0
# The worker needs no secrets, so tokens in the caller's environment are not passed on.
PASSED_ENVIRONMENT = {
    "APPDATA", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "LOCALAPPDATA", "PATH", "SYSTEMROOT",
    "TEMP", "TMP", "TMPDIR", "USERPROFILE", "WINDIR",
}  # fmt: skip


@dataclass(frozen=True)
class CadResult:
    output: Path
    recipe: Recipe
    report: CadReport
    part: PartDefinition


def load_recipe(source: Recipe | Mapping | Path) -> Recipe:
    if isinstance(source, Recipe):
        return source
    try:
        if isinstance(source, Path):
            if source.stat().st_size > MAX_RECIPE_BYTES:
                raise CadError("invalid_recipe", "Recipe file is larger than 1 MiB")
            return Recipe.model_validate_json(source.read_bytes())
        return Recipe.model_validate(source)
    except OSError as error:
        raise CadError("invalid_recipe", f"Cannot read the recipe: {error.strerror}") from error
    except ValidationError as error:
        issues = [
            f"{'.'.join(str(p) for p in e['loc']) or 'recipe'}: {e['msg']}" for e in error.errors()
        ]
        more = f" (and {len(issues) - 5} more)" if len(issues) > 5 else ""
        raise CadError("invalid_recipe", "; ".join(issues[:5]) + more) from error


def _ask(cancelled: Callable[[], bool]) -> bool:
    try:
        return cancelled()
    except Exception as error:
        raise CadError(
            "cancel_check_failed", f"The cancelled function raised {type(error).__name__}"
        ) from error


def _wait(worker: Worker, timeout_s: float, cancelled: Callable[[], bool] | None):
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            return worker.wait(0.1)
        except subprocess.TimeoutExpired:
            if cancelled and _ask(cancelled):
                raise CadError("cancelled", "The caller cancelled the run") from None
            if time.monotonic() >= deadline:
                raise CadError("timeout", f"The worker exceeded {timeout_s:g} seconds") from None


def _failure(stage: Path, returncode: int) -> CadError:
    try:
        data = json.loads((stage / "failure.json").read_text("utf-8"))
        return CadError(
            data["code"], data["message"], data["step_id"], crossings=data.get("crossings", ())
        )
    except (OSError, ValueError, KeyError):
        with (stage / "worker.log").open("rb") as stream:
            stream.seek(max(0, stream.seek(0, os.SEEK_END) - 2000))
            tail = stream.read().decode("utf-8", "replace").strip().splitlines()
        return CadError(
            "worker_crashed",
            f"The worker exited with code {returncode}: {tail[-1] if tail else 'no output'}",
        )


def check_timeout(timeout_s: float):
    if not 0 < timeout_s <= MAX_TIMEOUT_S:
        raise CadError(
            "invalid_request", f"timeout_s must be above 0 and at most {MAX_TIMEOUT_S:g}"
        )


def run_child(module: str, stage: Path, timeout_s: float, cancelled: Callable[[], bool] | None):
    """Run a module of this package in its own process, inside stage. Raise if it fails."""
    with (stage / "worker.log").open("wb") as log:
        worker = Worker(
            [sys.executable, "-I", "-m", module],
            cwd=stage,
            env={k: v for k, v in os.environ.items() if k.upper() in PASSED_ENVIRONMENT},
            log=log,
            memory_bytes=MEMORY_LIMIT_BYTES,
        )
        with worker:
            returncode = _wait(worker, timeout_s, cancelled)
    if returncode != 0:
        raise _failure(stage, returncode)


def _verify(recipe: Recipe, stage: Path) -> CadResult:
    """Do not trust the child: recheck its report, limits and digests from this process."""
    try:
        report = CadReport.model_validate_json((stage / "report.json").read_bytes())
    except (OSError, ValidationError) as error:
        raise CadError("invalid_report", "The worker left no usable report") from error
    expected = (recipe_digest(recipe), recipe.purpose, TOLERANCES)
    if (report.recipe_digest, report.purpose, report.tolerances) != expected:
        raise CadError("invalid_report", "The report does not match the submitted recipe")
    if [a.role for a in report.artifacts] != ["step", "brep"]:
        raise CadError("invalid_report", "The report needs one STEP and one BREP artifact")
    for artifact in report.artifacts:
        data = (stage / artifact.file).read_bytes()
        if "sha256:" + hashlib.sha256(data).hexdigest() != artifact.sha256:
            raise CadError("invalid_report", f"{artifact.file} does not match its digest")
    return CadResult(stage, recipe, report, part_definition(recipe, report))


def _rename(source: Path, target: Path):
    """Windows can hold the folder for a moment after the worker is killed, so retry briefly."""
    deadline = time.monotonic() + RENAME_WAIT_S
    while True:
        try:
            source.rename(target)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def _as_cad_error(error: Exception) -> CadError:
    if isinstance(error, CadError):
        return error
    if isinstance(error, OSError):
        return CadError("file_error", f"A file operation failed: {error}")
    if isinstance(error, ValidationError):
        return CadError("invalid_report", f"The result does not fit the part contract: {error}")
    return CadError("internal_error", f"{type(error).__name__}: {error}")


def run_recipe(
    recipe: Recipe | Mapping | Path,
    output: Path,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    cancelled: Callable[[], bool] | None = None,
) -> CadResult:
    """Build recipe into output, a folder that must not exist yet.

    output appears only after every check passes. On failure raise CadError and keep the partial
    work in a sibling folder named in error.evidence. Safe to call from several threads.
    """
    recipe = load_recipe(recipe)
    check_timeout(timeout_s)
    run_id = uuid4().hex[:12]
    try:
        output = Path(output).resolve()
        if output.exists():
            raise CadError("output_exists", f"{output.name} already exists; use a new folder")
        stage = output.with_name(f".{output.name}.{run_id}.partial")
        stage.mkdir(parents=True)
    except (OSError, ValueError) as error:
        raise CadError("file_error", f"Cannot create the output folder: {error}") from error
    try:
        text = json.dumps(recipe.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"
        (stage / "recipe.json").write_text(text, encoding="utf-8", newline="\n")
        run_child("ves.cad.worker", stage, timeout_s, cancelled)
        result = _verify(recipe, stage)
        part = result.part.model_dump_json(indent=2) + "\n"
        (stage / "part.json").write_text(part, encoding="utf-8", newline="\n")
        if output.exists():
            raise CadError("output_exists", f"{output.name} was created during the run")
        _rename(stage, output)
    except Exception as caught:
        error = _as_cad_error(caught)
        evidence = output.with_name(f"{output.name}.failed-{run_id}")
        try:
            _rename(stage, evidence)
        except OSError:
            evidence = stage
        raise CadError(
            error.code, error.message, error.step_id, evidence, error.crossings
        ) from caught
    return CadResult(output, recipe, result.report, result.part)


def _limit_file_size():
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT_BYTES, FILE_LIMIT_BYTES))
    except (ImportError, ValueError, OSError):  # Windows has no equivalent; macOS may refuse.
        pass


def load_kernel():
    try:
        from ves.cad import kernel
    except Exception as error:
        if isinstance(error, ModuleNotFoundError) and error.name in ("build123d", "OCP"):
            raise CadError(
                "kernel_missing",
                "The CAD extra is not installed; run uv sync --locked --extra cad",
            ) from error
        raise CadError(
            "kernel_load_failed",
            f"The CAD kernel did not load: {type(error).__name__}: {error}",
        ) from error
    return kernel


def child_main(work: Callable[[Path], None]) -> int:
    """Child process. Run work in the working folder and write a CadError to failure.json."""
    stage = Path.cwd()
    _limit_file_size()
    try:
        work(stage)
        return 0
    except CadError as error:
        failure = {"code": error.code, "message": error.message, "step_id": error.step_id}
        if error.crossings:
            failure["crossings"] = error.crossings
        (stage / "failure.json").write_text(json.dumps(failure, indent=2), encoding="utf-8")
        return 2


def _build(stage: Path):
    # The parent validated this file, so the input size limit does not apply to its rewrite.
    recipe = Recipe.model_validate_json((stage / "recipe.json").read_bytes())
    built = load_kernel().build(recipe, stage)
    memory = applied_memory_limit(MEMORY_LIMIT_BYTES)
    report = CadReport(memory_limit_bytes=memory, tolerances=TOLERANCES, **built)
    text = report.model_dump_json(indent=2) + "\n"
    (stage / "report.json").write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    """Reads recipe.json from the working folder and writes beside it."""
    return child_main(_build)


if __name__ == "__main__":
    raise SystemExit(main())
