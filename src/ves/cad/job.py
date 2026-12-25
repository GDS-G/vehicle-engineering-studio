"""CAD recipe jobs, worker side. Loaded only in a job worker process."""

from ves.cad.report import CadError
from ves.cad.worker import MAX_TIMEOUT_S, run_recipe
from ves.jobs import JobContext, JobFailure

# Every CadError code, and whether another attempt with the same recipe could end differently.
RETRYABLE = {
    "boolean_mismatch": False,
    "cancel_check_failed": False,
    "cancelled": False,
    "edge_selection": False,
    "empty_result": False,
    "export_failed": False,
    "face_selection": False,
    "file_error": True,  # A full disk, or a file held open by another program.
    "internal_error": False,
    "invalid_axis": False,
    "invalid_profile": False,
    "invalid_recess": False,
    "invalid_bead": False,
    "invalid_crease": False,
    "invalid_recipe": False,
    "invalid_report": False,
    "invalid_request": False,
    "invalid_sheet": False,
    "invalid_solid": False,
    "invalid_target": False,
    "kernel_error": False,
    "kernel_load_failed": False,
    "kernel_missing": False,
    "no_effect": False,
    "output_exists": False,
    "roundtrip_mismatch": False,
    "self_intersection": False,
    "solid_count": False,
    "timeout": False,
    "too_complex": False,
    "wrong_round": False,
    "worker_crashed": True,  # Same rule as for a job worker that crashes.
}


def build(context: JobContext) -> dict:
    try:
        # The job's own time limit and cancel stop this process, and the CAD process with it.
        result = run_recipe(context.params.recipe, context.output, timeout_s=MAX_TIMEOUT_S)
    except CadError as error:
        step = f"Step {error.step_id}: " if error.step_id else ""
        raise JobFailure(error.code, step + error.message, RETRYABLE[error.code]) from error
    log = result.output / "worker.log"
    if not log.stat().st_size:
        log.unlink()
    return result.report.model_dump(mode="json")
