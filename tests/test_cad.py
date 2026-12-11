import hashlib
import importlib.util
import json
import subprocess
import sys

import pytest


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_real_cad_roundtrip(tmp_path):
    output = tmp_path / "cad-fixture"
    completed = subprocess.run(
        [sys.executable, "-m", "ves.cad_worker", "--output", str(output)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    report = json.loads((output / "report.json").read_text("utf-8"))
    assert report["status"] == "pass" and report["vehicle_input"] is False
    assert abs(report["volume_mm3"] - 6000) < 1e-6
    for artifact in report["artifacts"]:
        path = output / artifact["file"]
        assert path.stat().st_size > 100
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]
    # Existing evidence must never be overwritten by another smoke invocation.
    retry = subprocess.run(
        [sys.executable, "-m", "ves.cad_worker", "--output", str(output)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert retry.returncode != 0
