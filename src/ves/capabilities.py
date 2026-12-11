from importlib.metadata import PackageNotFoundError, version

from ves import __version__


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
        "schema_version": "1.0",
        "stage": "production-foundation-prototype",
        "operations": ["set_vehicle_spec", "create_checkpoint"],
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
        "unavailable": {
            "vehicle_generation": "M04-M06 not implemented; approved images or AI CAD required",
            "source_intake": "M04 image/CAD admission and provenance gates not implemented",
            "desktop_viewport": "M07 not implemented",
            "blender": "M03/M08 bridge not implemented or qualified",
            "jobs": "Durable asynchronous jobs, cancel/resume not implemented",
            "publication": "Human approval and G0-G6 validation not implemented",
            "engine_adapters": "Neutral/engine/Common World export qualification pending",
            "remote_mcp": "HTTPS/OAuth/project ACL deployment not implemented",
        },
    }
