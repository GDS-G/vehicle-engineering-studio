"""Real processes: memory limits, and no process left behind by a crash or a kill."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ves.process import MEMORY_LIMITED, ONE_THREAD_EACH, Worker

MIB = 1024**2
limited = pytest.mark.skipif(not MEMORY_LIMITED, reason="No memory limit on this system")

# Writes to a file for as long as it runs, so a test can see on any system that it has ended.
BEAT = """
import sys, time
with open(sys.argv[1], "ab", buffering=0) as beat:
    while True:
        beat.write(b".")
        time.sleep(0.02)
"""
CHILD = """
import os, subprocess, sys, time
subprocess.Popen([sys.executable, "-c", sys.argv[2], sys.argv[1]])
while not os.path.exists(sys.argv[1]) or not os.path.getsize(sys.argv[1]):
    time.sleep(0.01)
"""
CRASH = CHILD + "os._exit(70)"
HANG = CHILD + "time.sleep(60)"
# A service whose worker runs another Worker, as a CAD job does, whose worker has a child.
NEST = """
import os, sys, time
from pathlib import Path
from ves.process import Worker
depth, folder, beat, hang, code = int(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:]
command = [sys.executable, "-c", hang, str(folder / "beat"), beat]
if depth:
    command = [sys.executable, "-c", code, str(depth - 1), str(folder), beat, hang, code]
with (folder / f"log-{depth}").open("wb") as log:
    with Worker(command, cwd=folder, env=dict(os.environ), log=log, memory_bytes=2**30) as worker:
        worker.wait()
"""


def start(tmp_path, code, *args, memory_bytes=None, env=None):
    with (tmp_path / "log").open("wb") as log:
        return Worker(
            [sys.executable, "-c", code, *map(str, args)],
            cwd=tmp_path,
            env=env or dict(os.environ),
            log=log,
            memory_bytes=memory_bytes,
        )


def output(tmp_path) -> str:
    return (tmp_path / "log").read_text("utf-8", "replace")


def beating(path: Path) -> bool:
    before = path.stat().st_size
    time.sleep(1)
    return path.stat().st_size > before


def assert_ends(path: Path):
    deadline = time.monotonic() + 15
    while beating(path):
        assert time.monotonic() < deadline, "The child process is still running"


def test_worker_gets_only_what_it_was_given(tmp_path, monkeypatch):
    environment = dict(os.environ)
    monkeypatch.setenv("SECRET", "not-a-real-secret")
    code = "import os, sys; print(os.getcwd(), sys.stdin.read() == '', 'SECRET' in os.environ)"
    with start(tmp_path, code + "; sys.exit(7)", env=environment) as worker:
        assert worker.wait(30) == 7
    assert worker.returncode == 7  # Stopping a finished worker keeps its exit code.
    assert output(tmp_path).split()[-2:] == ["True", "False"]


def test_a_worker_with_a_memory_limit_reserves_no_memory_per_core(tmp_path):
    code = f"import json, os; print(json.dumps([os.environ.get(n) for n in {[*ONE_THREAD_EACH]}]))"
    given = dict(os.environ) | dict.fromkeys(ONE_THREAD_EACH, "24")
    with start(tmp_path, code, memory_bytes=600 * MIB, env=given) as worker:
        assert worker.wait(30) == 0, output(tmp_path)
    assert json.loads(output(tmp_path)) == ["1", "1", "1", "2"]
    with start(tmp_path, code, env=given) as worker:  # Without a limit nothing is changed.
        assert worker.wait(30) == 0, output(tmp_path)
    assert json.loads(output(tmp_path)) == ["24"] * 4
    assert given["OMP_NUM_THREADS"] == "24"  # Nor is what the caller handed over.


def test_timeout_leaves_the_worker_running_until_it_is_stopped(tmp_path):
    with start(tmp_path, "import time; time.sleep(60)") as worker:
        with pytest.raises(subprocess.TimeoutExpired):
            worker.wait(0.1)
        assert worker.returncode is None
    assert worker.returncode not in (None, 0)
    worker.stop()


@limited
def test_memory_limit(tmp_path):
    code = "import sys; block = bytearray(int(sys.argv[1])); print('allocated')"
    with start(tmp_path, code, 100 * MIB, memory_bytes=600 * MIB) as worker:
        assert worker.wait(30) == 0, output(tmp_path)
    with start(tmp_path, code, 700 * MIB, memory_bytes=600 * MIB) as worker:
        assert worker.wait(30) == 1
    assert "MemoryError" in output(tmp_path)


@limited
def test_children_are_limited_too(tmp_path):
    block = "block = bytearray({} * 1024**2)"
    parent = "import subprocess, sys; {}; sys.exit(subprocess.call([sys.executable, '-c', {!r}]))"
    alone = parent.format("pass", block.format(700))
    with start(tmp_path, alone, memory_bytes=600 * MIB) as worker:
        assert worker.wait(30) == 1
    assert "MemoryError" in output(tmp_path)
    # Each half fits. Together they pass the limit, which counts per process on Linux.
    together = parent.format(block.format(350), block.format(350))
    with start(tmp_path, together, memory_bytes=600 * MIB) as worker:
        assert worker.wait(30) == (1 if os.name == "nt" else 0), output(tmp_path)


def test_crashed_worker_leaves_no_child(tmp_path):
    beat = tmp_path / "beat"
    with start(tmp_path, CRASH, beat, BEAT) as worker:
        assert worker.wait(30) == 70, output(tmp_path)
        assert beating(beat)  # The child outlives the crash, so stopping it is what ends it.
    assert_ends(beat)


def test_stopped_worker_leaves_no_child(tmp_path):
    beat = tmp_path / "beat"
    with start(tmp_path, HANG, beat, BEAT):
        deadline = time.monotonic() + 30
        while not beat.exists():
            assert time.monotonic() < deadline, output(tmp_path)
            time.sleep(0.02)
    assert_ends(beat)


# Closing thousands of files makes the end of a process slow enough to see who waits for it.
HOLD = """
import os, sys, time
others = [os.open(sys.argv[1], os.O_RDONLY) for _ in range(int(sys.argv[3]))]
held = open(sys.argv[2], "wb")
open(sys.argv[2] + ".ready", "w").close()
time.sleep(60)
"""
HOLDERS = """
import subprocess, sys, time
for i in range(6):
    subprocess.Popen([sys.executable, "-c", *sys.argv[1:3], f"{sys.argv[3]}{i}", sys.argv[4]])
time.sleep(60)
"""


def test_files_of_every_child_can_be_deleted_after_the_stop(tmp_path):
    (tmp_path / "source").touch()
    count = 4000 if os.name == "nt" else 100
    names = [tmp_path / f"held{i}" for i in range(6)]
    with start(tmp_path, HOLDERS, HOLD, tmp_path / "source", tmp_path / "held", count):
        deadline = time.monotonic() + 60
        while not all(Path(f"{name}.ready").exists() for name in names):
            assert time.monotonic() < deadline, output(tmp_path)
            time.sleep(0.02)
    for name in names:
        name.unlink()  # Windows refuses this while a process holds the file open.


@pytest.mark.parametrize("depth", [0, 1])
def test_killed_service_leaves_no_process(tmp_path, depth):
    command = [sys.executable, "-c", NEST, str(depth), str(tmp_path), BEAT, HANG, NEST]
    service = subprocess.Popen(command)
    beat = tmp_path / "beat"
    try:
        deadline = time.monotonic() + 60
        while not beat.exists():
            assert service.poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
        assert beating(beat)
    finally:
        service.kill()
        service.wait()
    assert_ends(beat)
