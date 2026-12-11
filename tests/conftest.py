from pathlib import Path

import pytest


def pytest_configure(config):
    # pytest removes/recreates basetemp: verify containment before its first tmp_path fixture.
    if config.option.basetemp:
        target = Path(config.option.basetemp).resolve()
        build = (Path(config.rootpath) / "Build").resolve()
        if build not in target.parents:
            raise pytest.UsageError("--basetemp must be below this repository's Build directory")
        target.parent.mkdir(parents=True, exist_ok=True)
