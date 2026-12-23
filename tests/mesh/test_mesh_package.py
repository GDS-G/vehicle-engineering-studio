"""The bridge must work from an installed wheel, not only from a source checkout."""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from mesh_support import simple_job

from ves.mesh.fixture import synthetic_assembly

ROOT = Path(__file__).parents[2]
SOURCE = ROOT / "workers" / "blender_export.py"


def run(*command, cwd):
    # A checkout on PYTHONPATH would hide a file that is missing from the wheel.
    environment = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")}
    result = subprocess.run(
        [str(c) for c in command], cwd=cwd, env=environment, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.fixture(scope="module")
def installed(tmp_path_factory):
    """Python of a new environment that holds only the built wheel and its locked dependencies."""
    folder = tmp_path_factory.mktemp("wheel")
    uv = os.environ.get("UV") or shutil.which("uv")
    assert uv, "uv is needed to build the wheel"
    run(uv, "build", "--wheel", "--out-dir", folder / "dist", ROOT, cwd=folder)
    (wheel,) = (folder / "dist").glob("*.whl")
    locked = folder / "locked.txt"
    export = ["export", "--locked", "--no-dev", "--no-emit-project", "--no-hashes"]
    run(uv, *export, "--project", ROOT, "--output-file", locked, cwd=folder)
    run(uv, "venv", "--python", "3.12", folder / "env", cwd=folder)
    python = folder / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    run(uv, "pip", "install", "--python", python, "-r", locked, wheel, cwd=folder)
    return python


def test_installed_package_has_the_worker(installed, tmp_path):
    code = "from ves.mesh.bridge import WORKER; print(WORKER)"
    worker = Path(run(installed, "-I", "-c", code, cwd=tmp_path).strip())
    assert worker.is_relative_to(installed.parents[1])
    assert worker.read_bytes() == SOURCE.read_bytes()


def test_installed_package_exports_through_blender(blender, installed, tmp_path):
    job = simple_job(synthetic_assembly())
    (tmp_path / "input.json").write_text(job.model_dump_json(), encoding="utf-8")
    code = (
        "import json\n"
        "from pathlib import Path\n"
        "from ves.mesh.bridge import run_blender\n"
        "from ves.mesh.job import MeshJob\n"
        "job = MeshJob.model_validate_json(Path('input.json').read_bytes())\n"
        "export = run_blender(job, Path('out'))\n"
        "print(json.dumps([str(export.glb), export.job_sha256]))\n"
    )
    output = run(installed, "-I", "-c", code, cwd=tmp_path)
    glb, digest = json.loads(output.splitlines()[-1])
    assert Path(glb).read_bytes()[:4] == b"glTF"
    assert hashlib.sha256((tmp_path / "out" / "job.json").read_bytes()).hexdigest() == digest
