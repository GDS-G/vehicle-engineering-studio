from importlib.metadata import PackageNotFoundError, version

from ves import __version__
from ves.contracts import OPERATIONS, SCHEMA_VERSION
from ves.jobs import JOB_TYPES
from ves.process import applied_memory_limit


def installed_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def capabilities() -> dict:
    cad = installed_version("build123d")
    return {
        "application": "Vehicle Engineering Studio",
        "version": __version__,
        "schema_version": SCHEMA_VERSION,
        "stage": "production-foundation-prototype",
        "operations": list(OPERATIONS),
        "transports": ["cli", "local-rest-bearer", "local-mcp-stdio"],
        "coordinates": {
            "units": "mm",
            "handedness": "right",
            "forward": "+X",
            "left": "+Y",
            "up": "+Z",
            "export_units": "not_implemented",
        },
        "cad_smoke": {
            "installed": cad is not None,
            "build123d": cad,
            "qualification": "run ves cad-smoke; installation alone is not a pass",
        },
        "assembly_checks": ["socket-position", "socket-angle", "socket-open", "artifact-missing"],
        "job_types": [
            {
                "name": kind.name,
                "version": kind.version,
                "summary": kind.summary,
                "available": (missing := kind.missing()) is None,
                "missing": missing,
                "requires": kind.requires,
                "memory_limit_bytes": applied_memory_limit(kind.memory_bytes),
                "timeout_s": kind.timeout_s,
                "file_limit_bytes": kind.artifact_bytes,
                "params": kind.params.model_json_schema(),
            }
            for kind in JOB_TYPES.values()
        ],
        "separate_commands": [
            {
                "command": "ves backup NEW_FILE",
                "summary": "Save the whole store to one file while VES runs",
            },
            {
                "command": "ves verify-backup FILE",
                "summary": "Check a backup completely",
            },
            {
                "command": "ves restore FILE NEW_FOLDER",
                "summary": "Check a backup and restore it to a new or empty folder",
            },
            {
                "command": "python -m ves.cad --recipe FILE --output NEW_FOLDER",
                "summary": "Build one synthetic CAD recipe to STEP and BREP",
            },
            {
                "command": "python -m ves.mesh smoke --output NEW_FOLDER",
                "summary": "Export the synthetic assembly to GLB with a pinned Blender",
            },
        ],
        "unavailable": {
            "fit_and_motion": "No joint sweeps, no clearance of moving parts. build-rules-check "
            "finds solids of a vehicle build that overlap, and measures its seams",
            "vehicle_generation": "Drafts only, by the job vehicle-build from spec and outlines",
            "source_intake": "A person loads drawings in the window. No provenance gates",
            "blender": "GLB export of the rest pose only. No pictures with light and materials, no "
            "textures or LODs. The tool get_build_picture draws plain views of a vehicle build",
            "job_limits": "No CPU cap on workers. Memory caps on Windows and Linux only",
            "artifact_transfer": "REST downloads the files of a job. Only drawings can be uploaded",
            "publication": "Human approval and G0-G6 validation not implemented",
            "engine_adapters": "Neutral/engine/Common World export qualification pending",
            "remote_mcp": "HTTPS/OAuth/project ACL deployment not implemented",
        },
    }
