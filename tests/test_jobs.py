"""Job lifecycle with real worker processes. The mock worker does no CAD."""

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

import ves.jobs
from ves.capabilities import capabilities
from ves.cli import delete_all_kept_files
from ves.contracts import Command, CreateProject, JobRequest
from ves.jobs import (
    JOB_TYPES,
    JobFailure,
    JobRunner,
    JobService,
    register,
    work,
    worker_environment,
)
from ves.process import MEMORY_LIMITED
from ves.service import DomainError, ProjectService


class Bench:
    def __init__(self, root):
        self.service = ProjectService(root)
        self.jobs = JobService(self.service)
        self.runner = JobRunner(self.service, poll_s=0.02, backoff_s=0.01)
        self.id = self.service.create_project(
            CreateProject(name="Jobs", creation_key="j")
        ).project_id

    def request(self, key="job", base=0, limits=None, **params):
        return JobRequest.model_validate(
            {
                "project_id": self.id,
                "base_revision": base,
                "idempotency_key": key,
                "job_type": "mock",
                "params": params,
                **(limits or {}),
            }
        )

    def submit(self, *args, **kwargs):
        return self.jobs.submit(self.request(*args, **kwargs))

    def checkpoint(self, base=0, key="edit"):
        command = Command(
            project_id=self.id,
            base_revision=base,
            idempotency_key=key,
            operation="create_checkpoint",
            args={"label": key},
        )
        return self.service.submit(command)

    @property
    def revision(self):
        return self.service.get_project(self.id).revision

    def wait(self, job_id, *statuses, seconds=20):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            job = self.jobs.get(job_id)
            if job.status in statuses:
                return job
            time.sleep(0.02)
        raise AssertionError(f"Job stayed {job.status}: {job.error}")


@pytest.fixture
def bench(tmp_path):
    return Bench(tmp_path / "projects")


@pytest.fixture
def live(bench):
    bench.runner.start()
    yield bench
    bench.runner.stop()


def test_success_stores_artifacts_and_report_without_a_revision(bench):
    job = bench.submit(text="hello")
    assert (job.status, job.attempts, job.replayed) == ("queued", 0, False)
    bench.runner.run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert done.status == "succeeded" and done.attempts == 1 and done.error is None
    (artifact,) = done.artifacts
    assert artifact.name == "mock.txt"
    assert bench.service.artifacts.get(artifact.artifact_id) == b"hello"
    assert done.new_revision is None and bench.revision == 0
    assert list((bench.service.root / "jobs" / str(job.job_id)).iterdir()) == []


def test_duplicate_submission_makes_one_job_and_one_revision(bench):
    request = bench.request(checkpoint_label="From job")
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = list(pool.map(lambda _: bench.jobs.submit(request), range(4)))
    assert len({j.job_id for j in jobs}) == 1 and sum(not j.replayed for j in jobs) == 1
    bench.runner.run_until_idle()
    replay = bench.jobs.submit(request)  # Its base revision is stale now, but it is a retry.
    assert replay.replayed and replay.status == "succeeded" and replay.new_revision == 1
    bench.runner.run_until_idle()
    assert bench.revision == 1 and len(bench.jobs.list(bench.id)) == 1
    with pytest.raises(DomainError) as reused:
        bench.submit(text="other input")
    assert reused.value.code == "idempotency_conflict"


def test_stale_submission_is_rejected(bench):
    bench.checkpoint()
    with pytest.raises(DomainError) as stale:
        bench.submit()
    assert (stale.value.code, stale.value.status) == ("stale_revision", 409)
    assert bench.jobs.list(bench.id) == []


def test_commit_on_a_moved_project_fails_without_a_revision(bench):
    job = bench.submit(checkpoint_label="Too late")
    bench.checkpoint()
    bench.runner.run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert (done.status, done.error.code, done.attempts) == ("failed", "stale_revision", 1)
    assert bench.revision == 1 and done.new_revision is None


def test_reported_failure_is_final_and_keeps_its_log(bench):
    job = bench.submit(fail=True, checkpoint_label="Never")
    bench.runner.run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert (done.status, done.error.code, done.attempts) == ("failed", "mock_failure", 1)
    assert done.artifacts == [] and bench.revision == 0
    (attempt,) = (bench.service.root / "jobs" / str(job.job_id)).iterdir()
    assert (attempt / "worker.log").is_file() and (attempt / "request.json").is_file()


def test_crash_is_retried_up_to_the_limit(bench):
    recovers = bench.submit("a", crash_attempts=2, checkpoint_label="Third time")
    exhausted = bench.submit("b", crash_attempts=5, limits={"max_attempts": 2})
    bench.runner.run_until_idle()
    good, bad = bench.jobs.get(recovers.job_id), bench.jobs.get(exhausted.job_id)
    assert (good.status, good.attempts, good.new_revision) == ("succeeded", 3, 1)
    assert (bad.status, bad.attempts, bad.error.code) == ("failed", 2, "worker_crashed")
    assert bench.revision == 1


def test_timeout_stops_the_worker(bench):
    job = bench.submit(seconds=60, checkpoint_label="Never", limits={"timeout_s": 1})
    started = time.monotonic()
    bench.runner.run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert (done.status, done.error.code, done.attempts) == ("failed", "timeout", 1)
    assert time.monotonic() - started < 15 and bench.revision == 0


def test_cancel_queued_and_finished_jobs(bench):
    job = bench.submit(checkpoint_label="Never")
    assert bench.jobs.cancel(job.job_id).status == "cancelled"
    done = bench.submit("second")
    bench.runner.run_until_idle()
    assert bench.jobs.get(job.job_id).attempts == 0 and bench.revision == 0
    assert bench.jobs.cancel(done.job_id).status == "succeeded"
    with pytest.raises(DomainError) as missing:
        bench.jobs.cancel(uuid4())
    assert missing.value.status == 404


def worker_pids(job_id):
    """Linux only: processes whose command line names this job's work directory."""
    found = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if str(job_id).encode() in entry.read_bytes():
                found.append(int(entry.parent.name))
        except OSError:
            pass
    return found


def test_cancel_during_a_run_kills_the_worker(live):
    job = live.submit(seconds=60, checkpoint_label="Never")
    live.wait(job.job_id, "running")
    if sys.platform == "linux":
        deadline = time.monotonic() + 10
        while not worker_pids(job.job_id):  # A job is running just before its worker starts.
            assert time.monotonic() < deadline
            time.sleep(0.01)
    assert live.jobs.cancel(job.job_id).cancel_requested
    done = live.wait(job.job_id, "cancelled", seconds=10)
    assert done.artifacts == [] and done.new_revision is None and live.revision == 0
    assert worker_pids(job.job_id) == []
    # The runner is free again.
    assert live.wait(live.submit("next").job_id, "succeeded")


def test_cancel_wins_over_a_finished_worker(bench, monkeypatch):
    job = bench.submit(checkpoint_label="Never")
    collect = bench.runner._collect

    def cancel_first(output, limit):
        bench.jobs.cancel(job.job_id)
        return collect(output, limit)

    monkeypatch.setattr(bench.runner, "_collect", cancel_first)
    bench.runner.run_until_idle()
    assert bench.jobs.get(job.job_id).status == "cancelled" and bench.revision == 0


def files(bench):
    return [path for path in bench.runner.work.rglob("*") if path.is_file()]


def hold(monkeypatch):
    """Until the returned event is set no folder can be deleted, as with an open file on Windows."""
    free, rmtree = threading.Event(), shutil.rmtree

    def refuse(path, onexc):
        if free.is_set():
            return rmtree(path, onexc=onexc)
        onexc(os.unlink, path, PermissionError(13, "The file is used by another process"))

    monkeypatch.setattr(shutil, "rmtree", refuse)
    return free


def test_a_folder_that_is_free_a_little_later_is_deleted(bench, monkeypatch):
    free = hold(monkeypatch)
    timer = threading.Timer(0.3, free.set)
    job = bench.submit()
    timer.start()
    bench.runner.run_until_idle()
    timer.join()
    assert bench.jobs.get(job.job_id).status == "succeeded" and files(bench) == []


def test_a_folder_that_cannot_go_is_named_and_deleted_at_the_next_start(bench, monkeypatch, capsys):
    free = hold(monkeypatch)
    remove = bench.runner._remove
    monkeypatch.setattr(bench.runner, "_remove", lambda path, pauses=(): remove(path, pauses=()))
    kept = bench.submit("failed", fail=True)
    job = bench.submit(seconds=60)
    bench.runner.start()
    bench.wait(job.job_id, "running")
    while not list(bench.runner.work.glob(f"{job.job_id}/*/output/partial.txt")):
        time.sleep(0.01)
    bench.jobs.cancel(job.job_id)
    bench.wait(job.job_id, "cancelled")
    bench.runner.stop()
    said = capsys.readouterr().err
    assert str(job.job_id) in said and "used by another process" in said
    assert len(list(bench.runner.work.glob("*/*.remove"))) == 1
    free.set()
    restarted = JobRunner(ProjectService(bench.service.root))
    restarted.start()
    restarted.stop()
    # A failed attempt still keeps its files.
    assert {path.relative_to(bench.runner.work).parts[0] for path in files(bench)} == {
        str(kept.job_id)
    }


def test_a_cancelled_job_keeps_nothing_when_its_worker_fails_first(bench, monkeypatch):
    job = bench.submit(fail=True)
    read = bench.runner._read_result

    def cancel_first(directory, returncode):
        bench.jobs.cancel(job.job_id)
        return read(directory, returncode)

    monkeypatch.setattr(bench.runner, "_read_result", cancel_first)
    bench.runner.run_until_idle()
    assert bench.jobs.get(job.job_id).status == "cancelled" and files(bench) == []


def test_a_cancelled_job_of_a_dead_service_keeps_nothing(bench):
    job = bench.submit()
    claimed = bench.runner._claim_next()
    folder = bench.runner.work / claimed.job_id / claimed.lease
    folder.mkdir(parents=True)
    (folder / "request.json").write_text("{}")
    bench.jobs.cancel(job.job_id)
    with bench.service._connect() as db:
        db.execute("UPDATE jobs SET lease_expires=0")
    bench.runner.run_until_idle()
    assert bench.jobs.get(job.job_id).status == "cancelled" and files(bench) == []


def test_a_cancelled_job_keeps_nothing_of_an_earlier_attempt(bench, monkeypatch):
    """Cancelled in the queue after a crash, or in the attempt that follows the crash."""
    queued = bench.submit("queued", crash_attempts=5)
    bench.runner.backoff_s = 60
    assert bench.runner.step() and files(bench)
    bench.jobs.cancel(queued.job_id)
    assert bench.jobs.get(queued.job_id).status == "cancelled" and files(bench) == []

    running = bench.submit("running", crash_attempts=1, seconds=1)
    bench.runner.backoff_s = 0
    assert bench.runner.step() and files(bench)
    watch = bench.runner._watch

    def cancel_first(job, worker):
        bench.jobs.cancel(running.job_id)
        return watch(job, worker)

    monkeypatch.setattr(bench.runner, "_watch", cancel_first)
    assert bench.runner.step()
    done = bench.jobs.get(running.job_id)
    assert (done.status, done.attempts) == ("cancelled", 2) and files(bench) == []


def test_a_start_deletes_what_a_dead_service_left_without_a_note(bench):
    """It ended between the commit and the delete. Failed attempts and unknown folders stay."""
    done = bench.submit("done", crash_attempts=1)
    failed = bench.submit("failed", fail=True)
    cancelled = bench.submit("cancelled")
    bench.jobs.cancel(cancelled.job_id)
    bench.runner.run_until_idle()
    foreign = bench.runner.work / str(uuid4())
    (foreign / "folder").mkdir(parents=True)
    (foreign / "folder" / "result.json").write_text('{"report": {}}')
    (foreign / "folder.remove").touch()
    kept = files(bench)
    assert {path.relative_to(bench.runner.work).parts[0] for path in kept} == {
        str(done.job_id),
        str(failed.job_id),
        foreign.name,
    }
    for job in (done, cancelled):
        folder = bench.runner.work / str(job.job_id) / "left"
        folder.mkdir(parents=True)
        (folder / "request.json").write_text("{}")
        if job is done:
            (folder / "result.json").write_text('{"report": {}}')
    bench.runner.start()
    bench.runner.stop()
    assert files(bench) == kept


def test_kept_files_are_listed_and_deleted_by_job(bench, monkeypatch):
    failed = bench.submit("failed", fail=True)
    crashed = bench.submit("crashed", crash_attempts=2)
    bench.runner.run_until_idle()
    running = bench.submit("running", seconds=60)
    claimed = bench.runner._claim_next()
    active = bench.runner.work / claimed.job_id / claimed.lease
    active.mkdir(parents=True)
    (active / "request.json").write_text("{}")

    listed = bench.jobs.kept_files()
    assert [(j.job_id, j.attempts, j.status) for j in listed.jobs] == [
        (crashed.job_id, 2, "succeeded"),
        (failed.job_id, 1, "failed"),
    ]
    entry = listed.jobs[1]
    assert (entry.project_name, entry.base_revision, entry.delete_pending) == ("Jobs", 0, False)
    assert entry.error.code == "mock_failure" and listed.jobs[0].error is None
    sizes = [p.stat().st_size for p in files(bench) if p.parent != active]
    assert (listed.total_jobs, listed.total_bytes) == (2, sum(sizes))
    first = bench.jobs.kept_files(limit=1)
    assert len(first.jobs) == 1 and first.total_jobs == 2 and first.total_bytes == sum(sizes)
    with bench.service._connect() as db:
        db.execute("UPDATE projects SET create_request='damaged'")
    assert bench.jobs.kept_files().jobs[0].project_name is None

    before = bench.jobs.get(failed.job_id)
    for _ in range(2):
        gone = bench.jobs.delete_kept_files(failed.job_id)
        assert (gone.left_bytes, gone.delete_pending) == (0, False)
    assert bench.jobs.get(failed.job_id) == before
    assert [j.job_id for j in bench.jobs.kept_files().jobs] == [crashed.job_id]
    with pytest.raises(DomainError) as error:
        bench.jobs.delete_kept_files(running.job_id)
    assert error.value.code == "job_active" and (active / "request.json").exists()
    with pytest.raises(DomainError) as error:
        bench.jobs.delete_kept_files(uuid4())
    assert error.value.code == "not_found"


def test_only_old_files_of_failed_and_cancelled_jobs_are_cleared(bench, monkeypatch):
    old, recent, undated = (bench.submit(key, fail=True) for key in ("old", "recent", "undated"))
    crashed = bench.submit("crashed", crash_attempts=1)  # Succeeds at the second attempt.
    bench.runner.run_until_idle()
    with bench.service._connect() as db:
        db.execute(
            "UPDATE jobs SET finished_at='2020-01-01T00:00:00+00:00' WHERE id IN (?,?)",
            (str(old.job_id), str(crashed.job_id)),
        )
        db.execute("UPDATE jobs SET finished_at=NULL WHERE id=?", (str(undated.job_id),))
    size = {job.job_id: job.size_bytes for job in bench.jobs.kept_files().jobs}
    done = bench.jobs.clear_old_kept_files("ai")
    (entry,) = bench.service.activity().entries
    assert (entry.action, entry.by) == ("job_files_deleted", "ai")
    assert (entry.subject, entry.size_bytes) == (str(old.job_id), size[old.job_id])
    assert [job.job_id for job in done.jobs] == [old.job_id]
    assert (done.freed_bytes, done.failed_jobs) == (size[old.job_id], [])
    left = {job.job_id for job in bench.jobs.kept_files().jobs}
    assert left == {recent.job_id, undated.job_id, crashed.job_id}
    assert bench.jobs.get(old.job_id).status == "failed"


def test_no_job_files_are_deleted_without_a_record(bench, monkeypatch):
    job = bench.submit(fail=True)
    bench.runner.run_until_idle()
    before = bench.jobs.kept_files()

    def full(*_):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(ves.jobs, "record_activity", full)
    with pytest.raises((sqlite3.Error, DomainError)):
        bench.jobs.delete_kept_files(job.job_id)
    assert bench.jobs.kept_files() == before and before.total_bytes > 0


def test_kept_files_that_are_held_open_stay_listed_until_a_start(bench, monkeypatch):
    job = bench.submit(fail=True)
    bench.runner.run_until_idle()
    size = bench.jobs.kept_files().total_bytes
    free = hold(monkeypatch)
    gone = bench.jobs.delete_kept_files(job.job_id)
    assert gone.delete_pending and gone.left_bytes == size > 0
    bench.jobs.delete_kept_files(job.job_id)
    (entry,) = bench.service.activity().entries  # Once, though asked twice.
    assert entry.size_bytes == size
    (entry,) = bench.jobs.kept_files().jobs
    assert entry.delete_pending and entry.size_bytes == size
    free.set()
    bench.runner.start()
    bench.runner.stop()
    assert bench.jobs.kept_files().jobs == [] and files(bench) == []


@pytest.mark.parametrize(
    ("column", "value", "field"),
    [
        ("error", "damaged", "error"),
        ("error", "{}", "error"),
        ("error", b"\xff", "error"),
        ("finished_at", b"\xff", "finished_at"),
        ("finished_at", "damaged", "finished_at"),
        ("job_type", "Not a slug", "job_type"),
        ("status", "damaged", "status"),
        ("status", b"\xff", "status"),
        ("project_id", "damaged", "project_id"),
        ("base_revision", "damaged", "base_revision"),
        ("params", "damaged", None),
        ("request", "damaged", None),
    ],
)
def test_a_damaged_job_hides_no_kept_files_and_can_be_deleted(bench, column, value, field):
    good, bad = bench.submit("good", fail=True), bench.submit("bad", fail=True)
    bench.runner.run_until_idle()
    raw = sqlite3.connect(bench.service.root / "projects.sqlite")
    with raw:  # Text that is not UTF-8 is what a damaged file gives.
        new = "CAST(? AS TEXT)" if isinstance(value, bytes) else "?"
        raw.execute("PRAGMA ignore_check_constraints=1")
        raw.execute(f"UPDATE jobs SET {column}={new} WHERE id=?", (value, str(bad.job_id)))
    raw.close()
    listed = {job.job_id: job for job in bench.jobs.kept_files().jobs}
    assert set(listed) == {good.job_id, bad.job_id}
    assert listed[good.job_id].error.code == "mock_failure"
    if field:
        assert getattr(listed[bad.job_id], field) is None
    bench.runner._remove_left()
    assert bench.jobs.kept_files().total_jobs == 2
    for job in (bad, good):
        assert bench.jobs.delete_kept_files(job.job_id).left_bytes == 0
    assert files(bench) == []


def test_two_deletes_at_the_same_time_are_no_error(bench, monkeypatch):
    job = bench.submit(fail=True)
    bench.runner.run_until_idle()
    look = JobService.delete_kept_files.__globals__["attempt_folders"]
    (folder,) = look(bench.runner.work, str(job.job_id))
    # The other request deletes the folder just after this one has looked for what is left.
    monkeypatch.setattr("ves.jobs.attempt_folders", lambda *_: [folder])
    gone = bench.jobs.delete_kept_files(job.job_id)
    assert (gone.left_bytes, gone.delete_pending, folder.exists()) == (0, False, False)


def test_files_that_cannot_be_noted_for_deletion_are_an_error(bench, monkeypatch):
    job = bench.submit(fail=True)
    bench.runner.run_until_idle()
    free, touch = hold(monkeypatch), Path.touch

    def full(path, *args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "touch", full)
    with pytest.raises(DomainError) as error:
        bench.jobs.delete_kept_files(job.job_id)
    assert error.value.code == "files_in_use"
    assert not bench.jobs.kept_files().jobs[0].delete_pending
    assert bench.service.activity().entries == []
    result = delete_all_kept_files(bench.jobs, True)
    assert result["deleted_jobs"] == 0 and result["failed"][0]["code"] == "files_in_use"

    with bench.service._connect() as db:
        db.execute("UPDATE jobs SET status='cancelled'")
    assert bench.jobs.delete_kept_files(job.job_id).delete_pending
    assert bench.jobs.kept_files().jobs[0].delete_pending
    monkeypatch.setattr(Path, "touch", touch)
    free.set()
    bench.runner.start()
    bench.runner.stop()
    assert files(bench) == []


def link(path, target):
    """A link to a folder. Windows allows junctions without extra rights."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("place", ["inside", "attempt", "job", "work"])
@pytest.mark.parametrize("way", ["delete", "cancel", "start"])
def test_a_link_never_leads_the_delete_to_another_place(bench, tmp_path, place, way):
    job = bench.submit(fail=True)
    bench.runner.run_until_idle()
    work = bench.runner.work
    (attempt,) = (work / str(job.job_id)).iterdir()
    elsewhere = tmp_path / "elsewhere"
    spot = {"attempt": attempt, "job": attempt.parent, "work": work}.get(place)
    if spot:
        spot.rename(elsewhere)
        link(spot, elsewhere)
    else:
        elsewhere.mkdir()
        link(attempt / "link", elsewhere)
    (elsewhere / "private.txt").write_text("not of this job")
    before = sorted(p.relative_to(elsewhere) for p in elsewhere.rglob("*"))
    if way == "delete":
        assert bench.jobs.kept_files().total_jobs == (place == "inside")
        bench.jobs.delete_kept_files(job.job_id)
    else:
        with bench.service._connect() as db:
            db.execute("UPDATE jobs SET status='cancelled'")
        if way == "cancel":
            bench.jobs.cancel(job.job_id)
        else:
            bench.runner.start()
            bench.runner.stop()
    assert sorted(p.relative_to(elsewhere) for p in elsewhere.rglob("*")) == before
    assert attempt.exists() == (place != "inside")


def test_a_damaged_job_id_names_no_other_folder(bench):
    bench.submit(fail=True)
    bench.runner.run_until_idle()
    with bench.service._connect() as db:
        db.execute("UPDATE jobs SET id='..',status='cancelled'")
    before = sorted(bench.service.root.rglob("*"))
    assert bench.jobs.kept_files().jobs == []
    bench.runner._remove_left()
    assert [p for p in before if not p.exists() and "sqlite" not in p.name] == []


def test_cancel_wins_over_the_time_limit(bench, monkeypatch):
    job = bench.submit(seconds=60)

    def cancelled_at_the_limit(*_):
        bench.jobs.cancel(job.job_id)
        return "timeout"

    monkeypatch.setattr(bench.runner, "_watch", cancelled_at_the_limit)
    assert bench.runner.step()
    assert bench.jobs.get(job.job_id).status == "cancelled" and files(bench) == []


def test_a_late_worker_whose_folder_is_gone_does_not_stop_the_runner(bench, monkeypatch):
    job = bench.submit()

    def taken_over(late, worker):
        worker.wait(20)
        bench.jobs.cancel(job.job_id)
        with bench.service._connect() as db:
            db.execute("UPDATE jobs SET lease_expires=0")
        assert not JobRunner(bench.service).step()
        assert not (bench.runner.work / late.job_id / late.lease).exists()
        return "exited"

    monkeypatch.setattr(bench.runner, "_watch", taken_over)
    bench.runner.run_until_idle()
    assert bench.jobs.get(job.job_id).status == "cancelled" and files(bench) == []


def test_clean_stop_requeues_without_using_an_attempt(bench):
    job = bench.submit(seconds=60, limits={"max_attempts": 1})
    bench.runner.start()
    bench.wait(job.job_id, "running")
    bench.runner.stop()
    stopped = bench.jobs.get(job.job_id)
    assert (stopped.status, stopped.attempts) == ("queued", 0)


def test_killed_service_resumes_after_restart(bench):
    job = bench.submit(seconds=2, checkpoint_label="Exactly once")
    script = (
        "import sys; from pathlib import Path; from ves.jobs import JobRunner; "
        "from ves.service import ProjectService; "
        "JobRunner(ProjectService(Path(sys.argv[1])), lease_s=1).run_until_idle()"
    )
    service = subprocess.Popen([sys.executable, "-c", script, str(bench.service.root)])
    try:
        bench.wait(job.job_id, "running")
        time.sleep(0.5)
        orphans = worker_pids(job.job_id) if sys.platform == "linux" else []
    finally:
        service.kill()
        service.wait()
    assert bench.jobs.get(job.job_id).status == "running" and bench.revision == 0
    if sys.platform == "linux":
        assert orphans
    # Restart: a fresh service on the same store, with no memory of the first.
    restarted = Bench.__new__(Bench)
    restarted.service = ProjectService(bench.service.root)
    JobRunner(restarted.service, poll_s=0.02, backoff_s=0.01).run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert (done.status, done.attempts, done.new_revision) == ("succeeded", 2, 1)
    snapshot = bench.service.get_project(bench.id)
    assert [c.label for c in snapshot.checkpoints] == ["Exactly once"]
    assert not set(orphans) & set(worker_pids(job.job_id))


RUNNER = (
    "import os, sys; from pathlib import Path; import ves.jobs as jobs; "
    "from ves.service import ProjectService\n"
    "def end(*_args, **_kwargs): os._exit(9)\n"
    "real = ProjectService._apply\n"
    "def apply_then_end(*args): real(*args); end()\n"
    "point = sys.argv[2]\n"
    "if point == 'before-commit': jobs.JobRunner._succeed = end\n"
    "if point == 'inside-commit': ProjectService._apply = apply_then_end\n"
    "if point == 'after-commit': jobs.shutil.rmtree = end\n"
    "jobs.JobRunner(ProjectService(Path(sys.argv[1])), lease_s=1, poll_s=0.02, backoff_s=0.01)"
    ".run_until_idle()"
)


@pytest.mark.parametrize(
    ("point", "attempts"), [("before-commit", 2), ("inside-commit", 2), ("after-commit", 1)]
)
def test_runner_ends_at_an_exact_point_around_the_commit(bench, point, attempts):
    job = bench.submit(checkpoint_label="Exactly once")
    root = str(bench.service.root)
    done = subprocess.run([sys.executable, "-c", RUNNER, root, point], timeout=60)
    assert done.returncode == 9
    committed = point == "after-commit"
    assert bench.jobs.get(job.job_id).status == ("succeeded" if committed else "running")
    assert bench.revision == int(committed)
    bench.runner.run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert (done.status, done.attempts, done.new_revision) == ("succeeded", attempts, 1)
    assert bench.revision == 1


def test_repeated_runner_kills_commit_each_job_exactly_once(bench):
    """Kill the runner process at different moments. One project per job, so no job goes stale."""
    jobs = []
    for i in range(8):
        pid = bench.service.create_project(CreateProject(name="Kill", creation_key=f"k{i}"))
        request = bench.request(checkpoint_label="Once", limits={"max_attempts": 5})
        request = request.model_copy(update={"project_id": pid.project_id})
        jobs.append(bench.jobs.submit(request))
    seen = set()

    def new_lease():
        with bench.service._connect() as db:
            leases = {r[0] for r in db.execute("SELECT lease FROM jobs WHERE status='running'")}
        return leases - seen

    kills = 0
    for i in range(8):
        runner = subprocess.Popen(
            [sys.executable, "-c", RUNNER, str(bench.service.root), "external"]
        )
        try:
            deadline = time.monotonic() + 30
            while not (found := new_lease()) and runner.poll() is None:
                assert time.monotonic() < deadline
                time.sleep(0.005)
            seen |= found
            time.sleep(i * 0.1)
            kills += runner.poll() is None
        finally:
            runner.kill()
            runner.wait()
    assert kills >= 4
    bench.runner.run_until_idle()
    for job in jobs:
        done = bench.jobs.get(job.job_id)
        assert (done.status, done.new_revision) == ("succeeded", 1), done.error
        snapshot = bench.service.get_project(job.project_id)
        assert (snapshot.revision, len(snapshot.checkpoints)) == (1, 1)


def test_lost_lease_cannot_publish(bench):
    """A paused runner wakes after another runner has already finished the job."""
    job = bench.submit(checkpoint_label="Exactly once")
    late = bench.runner._claim_next()
    with bench.service._connect() as db:
        db.execute("UPDATE jobs SET lease_expires=0")
    bench.runner.run_until_idle()
    assert bench.jobs.get(job.job_id).attempts == 2 and bench.revision == 1
    bench.runner._succeed(late, {}, [])
    done = bench.jobs.get(job.job_id)
    assert done.status == "succeeded" and done.new_revision == 1 and bench.revision == 1


def test_lost_worker_uses_up_attempts_and_respects_cancel(bench):
    lost = bench.submit("a", limits={"max_attempts": 1})
    bench.runner._claim_next()
    cancelled = bench.submit("b")
    bench.runner._claim_next()
    bench.jobs.cancel(cancelled.job_id)
    with bench.service._connect() as db:
        db.execute("UPDATE jobs SET lease_expires=0")
    bench.runner.run_until_idle()
    assert bench.jobs.get(lost.job_id).error.code == "worker_lost"
    assert bench.jobs.get(cancelled.job_id).status == "cancelled"


def test_two_runners_never_share_a_job(bench):
    jobs = [bench.submit(f"k{i}", seconds=0.05) for i in range(6)]
    other = JobRunner(ProjectService(bench.service.root), poll_s=0.02)
    threads = [threading.Thread(target=r.run_until_idle) for r in (bench.runner, other)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [bench.jobs.get(j.job_id).attempts for j in jobs] == [1] * 6


def test_only_allowlisted_jobs_and_typed_params(bench):
    for changes, code in (
        ({"job_type": "run-python"}, "unsupported_job"),
        ({"params": {"command": "rm"}}, "invalid_params"),
        ({"params": {"seconds": -1}}, "invalid_params"),
    ):
        data = {**bench.request().model_dump(), **changes}
        with pytest.raises(DomainError) as error:
            bench.jobs.submit(JobRequest.model_validate(data))
        assert error.value.code == code
    with pytest.raises(ValueError, match="already registered"):
        register(JOB_TYPES["mock"])


def test_worker_environment_is_an_allowlist(monkeypatch):
    for name in ("VES_API_TOKEN", "AWS_ACCESS_KEY_ID", "GH_PAT", "DATABASE_URL"):
        monkeypatch.setenv(name, "secret")
    environment = worker_environment()
    assert "secret" not in environment.values()
    assert "PATH" in {name.upper() for name in environment}


def test_job_never_runs_at_another_version(bench, monkeypatch):
    jobs = [bench.submit(key, checkpoint_label="Never") for key in ("a", "b")]
    monkeypatch.setitem(JOB_TYPES, "mock", replace(JOB_TYPES["mock"], version="2"))
    bench.runner.step()
    monkeypatch.delitem(JOB_TYPES, "mock")
    bench.runner.step()
    for job in jobs:
        done = bench.jobs.get(job.job_id)
        assert (done.status, done.error.code) == ("failed", "generator_version")
    assert bench.revision == 0


def test_worker_refuses_a_job_from_another_version(bench, tmp_path):
    """The worker is a new process, so it can load newer code than the service that starts it."""
    request = {"job_type": "mock", "job_version": "0", "params": {}, "attempt": 1}
    (tmp_path / "request.json").write_text(
        json.dumps({**request, "artifact_root": str(tmp_path)}), encoding="utf-8"
    )
    assert work(tmp_path)["error"][0] == "generator_version"
    assert not (tmp_path / "output").exists()


def test_job_type_file_limit(bench, monkeypatch):
    monkeypatch.setitem(JOB_TYPES, "mock", replace(JOB_TYPES["mock"], artifact_bytes=5))
    fits = bench.submit("fits", text="12345")
    large = bench.submit("large", text="123456", limits={"max_attempts": 1})
    bench.runner.run_until_idle()
    assert bench.jobs.get(fits.job_id).status == "succeeded"
    done = bench.jobs.get(large.job_id)
    assert (done.status, done.error.code, done.artifacts) == ("failed", "artifact_limit", [])


def test_capabilities_say_why_a_job_type_is_unavailable(monkeypatch):
    kind = replace(JOB_TYPES["mock"], check_ready=lambda: "Install it")
    monkeypatch.setitem(JOB_TYPES, "mock", kind)
    listed = {k["name"]: (k["available"], k["missing"]) for k in capabilities()["job_types"]}
    assert listed["mock"] == (False, "Install it") and listed["cad-smoke"][1] is None


def test_job_type_time_limit_applies_when_none_is_named(bench, monkeypatch):
    monkeypatch.setitem(JOB_TYPES, "mock", replace(JOB_TYPES["mock"], timeout_s=900))
    assert bench.submit("default").timeout_s == 900
    assert bench.submit("named", limits={"timeout_s": 120}).timeout_s == 120


def test_the_schema_says_which_time_limit_applies(bench):
    said = JobRequest.model_json_schema()["properties"]["timeout_s"]
    assert "default" not in said and (said["minimum"], said["maximum"]) == (1, 3600)
    assert "timeout_s" not in JobRequest.model_json_schema()["required"]
    long = {name: kind.timeout_s for name, kind in JOB_TYPES.items() if kind.timeout_s != 120}
    assert long == {"vehicle-build": 3600, "build-rules-check": 1800}
    named = ", ".join(f"{long[name]} for {name}" for name in ("vehicle-build", "build-rules-check"))
    assert f"{named} and 120 for the others" in said["description"]
    # An old stored request holds the 120, so a retry that leaves it out is still the same one.
    first = bench.submit("same", limits={"timeout_s": 120})
    assert bench.submit("same").job_id == first.job_id


@pytest.mark.skipif(not MEMORY_LIMITED, reason="No memory limit on this system")
def test_job_type_memory_limit_reaches_the_worker(bench, monkeypatch):
    low = replace(JOB_TYPES["mock"], memory_bytes=8 * 1024**2)  # Too little to start.
    monkeypatch.setitem(JOB_TYPES, "mock", low)
    job = bench.submit(checkpoint_label="Never", limits={"max_attempts": 1})
    bench.runner.run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert (done.status, done.error.code) == ("failed", "worker_crashed")
    assert bench.revision == 0


def test_memory_error_in_a_worker_is_final(tmp_path, monkeypatch):
    def exhaust(_context):
        raise MemoryError

    monkeypatch.setattr("ves.jobs.mock_worker", exhaust)
    request = {"job_type": "mock", "job_version": "1", "params": {}, "attempt": 1}
    (tmp_path / "request.json").write_text(
        json.dumps({**request, "artifact_root": str(tmp_path)}), encoding="utf-8"
    )
    code, _message, retryable = work(tmp_path)["error"]
    assert (code, retryable) == ("memory_limit", False)


def test_worker_that_cannot_start_fails_the_job_at_once(bench, monkeypatch):
    def refuse(*_args, **_options):
        raise OSError("No memory limit could be set")

    monkeypatch.setattr("ves.jobs.Worker", refuse)
    job = bench.submit(checkpoint_label="Never")
    bench.runner.run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert (done.status, done.attempts, done.error.code) == ("failed", 1, "worker_start_failed")
    assert "No memory limit could be set" in done.error.message
    assert bench.revision == 0


def test_unsafe_output_is_rejected(bench, tmp_path):
    output = tmp_path / "output"
    (output / "nested").mkdir(parents=True)
    with pytest.raises(JobFailure, match="not a regular file"):
        bench.runner._collect(output, 100)
    if os.name != "nt":
        (output / "nested").rmdir()
        (output / "link").symlink_to("/etc/hostname")
        with pytest.raises(JobFailure, match="not a regular file"):
            bench.runner._collect(output, 100)


@pytest.mark.cad
@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
)
def test_cad_smoke_job(bench):
    data = {**bench.request().model_dump(), "job_type": "cad-smoke"}
    job = bench.jobs.submit(JobRequest.model_validate(data))
    bench.runner.run_until_idle()
    done = bench.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    assert done.report["status"] == "pass"
    stored = {a.name: a.artifact_id for a in done.artifacts}
    assert set(stored) == {"box.step", "box.brep", "report.json"}
    assert bench.service.artifacts.get(stored["box.step"]).startswith(b"ISO-10303-21")
    assert json.loads(bench.service.artifacts.get(stored["report.json"])) == done.report
