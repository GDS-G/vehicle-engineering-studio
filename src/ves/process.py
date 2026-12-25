"""Start a worker process with a memory limit, and never leave it or its children behind.

    with Worker(command, cwd=folder, env=environment, log=stream, memory_bytes=limit) as worker:
        worker.wait(timeout_s)  # subprocess.TimeoutExpired when it is still running

Leaving the block stops the worker and every process it started, also when the worker has already
crashed. If this process dies, even by a kill, the operating system or a small guard does the same.

Windows uses one job object: the memory limit covers the worker and its children together, and
closing the last handle ends them all. Linux limits the address space of each process separately,
and a process that moves itself to another group or session is not stopped. Other systems have the
clean-up but no memory limit. See ADR-007.

A worker with a memory limit also gets ONE_THREAD_EACH, whatever its env says.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import BinaryIO

MEMORY_LIMITED = sys.platform in ("linux", "win32")
# The maths library of numpy and OpenMP start a thread for every core, and the C library may keep a
# memory pool for each thread. Together they reserve so much address space that on many cores a
# worker failed before its work began: "cannot allocate memory for thread-local data".
ONE_THREAD_EACH = {
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "MALLOC_ARENA_MAX": "2",
}
END_S = 10  # Windows ends a process in the background. Longer than this is not waited for.

# The guard leads the worker's process group, so the group ID stays reserved while it lives. Only
# this process holds the other end of its input, which closes however this process ends.
_GUARD = ["/bin/sh", "-c", "read _; kill -KILL 0"]
# Set before the program starts, so nothing it runs can escape the limit.
_LIMITED = ["/bin/sh", "-c", 'ulimit -v "$0" || exit 126; exec "$@"']


def applied_memory_limit(memory_bytes: int) -> int | None:
    """What a requested limit comes to here. On Linux a lower limit set outside stays in force.

    A lower limit that Windows applies from outside, for example to a container, is not seen.
    """
    if not MEMORY_LIMITED:
        return None
    if os.name != "nt":
        import resource

        hard = resource.getrlimit(resource.RLIMIT_AS)[1]
        if hard != resource.RLIM_INFINITY:
            memory_bytes = min(memory_bytes, hard)
    return memory_bytes


class Worker:
    """command[0] must be the path of an existing program. Output and errors go to log."""

    def __init__(
        self,
        command: Sequence[str],
        *,
        cwd: Path,
        env: dict[str, str],
        log: BinaryIO,
        memory_bytes: int | None = None,
    ):
        if memory_bytes:
            # Windows ignores the case of these names, so no other spelling may stay beside them.
            kept = {k: v for k, v in env.items() if k.upper() not in ONE_THREAD_EACH}
            env = kept | ONE_THREAD_EACH
        options = {
            "cwd": cwd,
            "env": env,
            "stdin": subprocess.DEVNULL,
            "stdout": log,
            "stderr": subprocess.STDOUT,
        }
        start = _start_windows if os.name == "nt" else _start_posix
        self._process, self._owner = start([str(part) for part in command], options, memory_bytes)
        self._stopped = False

    @property
    def pid(self) -> int:
        return self._process.pid

    @property
    def returncode(self) -> int | None:
        return self._process.poll()

    def wait(self, timeout: float | None = None) -> int:
        return self._process.wait(timeout)

    def stop(self):
        """End the worker and everything it started. The exit code of a finished worker is kept."""
        if self._stopped:
            return
        self._stopped = True
        self._owner.stop()
        self._process.wait()

    def __enter__(self) -> Worker:
        return self

    def __exit__(self, *_error):
        self.stop()


# --- Linux and macOS -----------------------------------------------------------------------------


class _Group:
    def __init__(self):
        self.guard = subprocess.Popen(
            _GUARD,
            cwd="/",
            env={},
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            process_group=0,
        )

    def stop(self):
        # The guard is not reaped yet, so its group ID cannot belong to anything else.
        os.killpg(self.guard.pid, signal.SIGKILL)
        self.guard.wait()
        self.guard.stdin.close()


def _start_posix(command: list[str], options: dict, memory_bytes: int | None):
    limit = applied_memory_limit(memory_bytes) if memory_bytes else None
    if limit:
        command = [*_LIMITED, str(limit // 1024), *command]
    group = _Group()
    try:
        return subprocess.Popen(command, process_group=group.guard.pid, **options), group
    except BaseException:
        group.stop()
        raise


# --- Windows -------------------------------------------------------------------------------------


class _JobObject:
    def __init__(self, memory_bytes: int | None):
        import ctypes
        from ctypes import c_int, c_int64, c_size_t, c_uint32, c_uint64, c_void_p

        class Basic(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", c_int64),
                ("PerJobUserTimeLimit", c_int64),
                ("LimitFlags", c_uint32),
                ("MinimumWorkingSetSize", c_size_t),
                ("MaximumWorkingSetSize", c_size_t),
                ("ActiveProcessLimit", c_uint32),
                ("Affinity", c_size_t),
                ("PriorityClass", c_uint32),
                ("SchedulingClass", c_uint32),
            ]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", Basic),
                ("IoInfo", c_uint64 * 6),
                ("ProcessMemoryLimit", c_size_t),
                ("JobMemoryLimit", c_size_t),
                ("PeakProcessMemoryUsed", c_size_t),
                ("PeakJobMemoryUsed", c_size_t),
            ]

        self.kernel = kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = (c_void_p, c_void_p)
        kernel.CreateJobObjectW.restype = c_void_p
        kernel.SetInformationJobObject.argtypes = (c_void_p, c_int, c_void_p, c_uint32)
        kernel.AssignProcessToJobObject.argtypes = (c_void_p, c_void_p)
        kernel.TerminateJobObject.argtypes = (c_void_p, c_uint32)
        kernel.CloseHandle.argtypes = (c_void_p,)
        kernel.QueryInformationJobObject.argtypes = (c_void_p, c_int, c_void_p, c_uint32, c_void_p)
        kernel.OpenProcess.argtypes = (c_uint32, c_int, c_uint32)
        kernel.OpenProcess.restype = c_void_p
        kernel.IsProcessInJob.argtypes = (c_void_p, c_void_p, c_void_p)
        kernel.WaitForSingleObject.argtypes = (c_void_p, c_uint32)
        self.system = ctypes.WinDLL("ntdll")
        self.system.NtResumeProcess.argtypes = (c_void_p,)

        limits = Extended()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if memory_bytes:
            limits.BasicLimitInformation.LimitFlags |= 0x200  # JOB_MEMORY
            limits.JobMemoryLimit = memory_bytes
        # The handle is not inheritable, so no other process can keep the job open.
        self.handle = kernel.CreateJobObjectW(None, None)
        self.check(self.handle)
        try:
            size = ctypes.sizeof(limits)
            self.check(kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), size))
        except OSError:
            kernel.CloseHandle(self.handle)
            raise

    @staticmethod
    def check(result):
        if not result:
            import ctypes

            raise ctypes.WinError(ctypes.get_last_error())

    def adopt(self, process: subprocess.Popen):
        """The process is still suspended, so it cannot start a child outside the job."""
        handle = int(process._handle)
        self.check(self.kernel.AssignProcessToJobObject(self.handle, handle))
        status = self.system.NtResumeProcess(handle)
        if status:
            raise OSError(f"The worker could not be resumed: status {status & 0xFFFFFFFF:#x}")

    def members(self) -> list[int]:
        """Open handles of the processes in the job, for waiting until they have ended."""
        import ctypes

        class Listed(ctypes.Structure):
            _fields_ = [
                ("assigned", ctypes.c_uint32),
                ("count", ctypes.c_uint32),
                ("ids", ctypes.c_size_t * 1024),
            ]

        listed, inside, found = Listed(), ctypes.c_int(), []
        size = ctypes.sizeof(listed)
        self.kernel.QueryInformationJobObject(self.handle, 3, ctypes.byref(listed), size, None)
        for number in listed.ids[: listed.count]:
            # SYNCHRONIZE and PROCESS_QUERY_LIMITED_INFORMATION
            if not (handle := self.kernel.OpenProcess(0x100000 | 0x1000, False, number)):
                continue
            # The process may have ended just now and its number may belong to another one.
            inside.value = 0
            self.kernel.IsProcessInJob(handle, self.handle, ctypes.byref(inside))
            if inside.value:
                found.append(handle)
            else:
                self.kernel.CloseHandle(handle)
        return found

    def stop(self):
        """End every process and wait for it. Until then its files are open and cannot be deleted.

        The count of the job is not enough: it may reach zero before the files are closed.
        """
        waiting = self.members()
        self.kernel.TerminateJobObject(self.handle, 1)
        waiting += self.members()  # What started in between.
        deadline = time.monotonic() + END_S
        for handle in waiting:
            left = max(deadline - time.monotonic(), 0)
            self.kernel.WaitForSingleObject(handle, int(left * 1000))
            self.kernel.CloseHandle(handle)
        self.kernel.CloseHandle(self.handle)


def _start_windows(command: list[str], options: dict, memory_bytes: int | None):
    job = _JobObject(memory_bytes)
    process = None
    try:
        create_suspended = 0x4
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | create_suspended
        process = subprocess.Popen(command, creationflags=flags, **options)
        job.adopt(process)
        return process, job
    except BaseException:
        if process:
            process.kill()
            process.wait()
        job.stop()
        raise
