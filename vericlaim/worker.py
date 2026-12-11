import json
import math
import multiprocessing
import os
import signal
import sys
import time
from dataclasses import asdict, dataclass
from multiprocessing.connection import wait


@dataclass(frozen=True)
class WorkerLimits:
    wall_seconds: float = 25.0
    cpu_seconds: int = 15
    memory_bytes: int = 768 * 1024 * 1024
    output_bytes: int = 256 * 1024
    file_bytes: int = 16 * 1024 * 1024


class WorkerError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def apply_linux_limits(limits: WorkerLimits, session_ready) -> None:
    import resource

    os.setsid()
    session_ready.value = 1
    resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (limits.file_bytes, limits.file_bytes))


def worker_main(target, arguments, limits, admitted, session_ready, output, size) -> None:
    if not admitted.wait(limits.wall_seconds):
        return
    try:
        if sys.platform == "linux":
            apply_linux_limits(limits, session_ready)
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
    except (OSError, ValueError):
        size.value = -1
        return
    try:
        result = target(*arguments)
        encoder = json.JSONEncoder(default=asdict, allow_nan=False, separators=(",", ":"))
        used = 0
        for fragment in encoder.iterencode(result):
            if len(fragment) > len(output) - used:
                size.value = -2
                return
            encoded = fragment.encode("utf-8")
            output[used:used + len(encoded)] = encoded
            used += len(encoded)
        size.value = used
    except MemoryError:
        size.value = -3
    except Exception:
        size.value = -4


def run_worker(target, *arguments, limits: WorkerLimits = WorkerLimits()):
    if sys.platform not in {"win32", "linux"}:
        raise WorkerError("worker_unavailable", "Enforceable worker limits are unavailable on this platform.")
    if (
        not math.isfinite(limits.wall_seconds) or limits.wall_seconds <= 0
        or limits.cpu_seconds <= 0 or limits.memory_bytes <= 0
        or not 1 <= limits.output_bytes <= 1024 * 1024
        or not 1 <= limits.file_bytes <= 512 * 1024 * 1024
    ):
        raise WorkerError("worker_unavailable", "Invalid worker limits.")
    context = multiprocessing.get_context("spawn")
    admitted = context.Event()
    session_ready = context.RawValue("b", 0)
    output = context.RawArray("B", limits.output_bytes)
    size = context.RawValue("i", 0)
    process = context.Process(
        target=worker_main, args=(target, arguments, limits, admitted, session_ready, output, size)
    )
    deadline = time.monotonic() + limits.wall_seconds
    close_job = None
    try:
        try:
            process.start()
            if sys.platform == "win32":
                from .windows_job import attach_job

                close_job = attach_job(process.sentinel, limits.cpu_seconds, limits.memory_bytes)
        except Exception as error:
            raise WorkerError("worker_unavailable", "Worker could not start with enforced limits.") from error

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WorkerError("worker_timeout", "Worker exceeded the processing deadline.")
        admitted.set()
        if not wait([process.sentinel], timeout=remaining):
            raise WorkerError("worker_timeout", "Worker exceeded the processing deadline.")
        process.join()
        if process.exitcode != 0 or size.value == -3:
            raise WorkerError("worker_resource_or_crash", "Worker exited under resource limits or crashed.")
        if size.value == -1:
            raise WorkerError("worker_unavailable", "Worker resource limits could not be enforced.")
        if size.value == -2:
            raise WorkerError("worker_output_limit", "Worker response exceeded the output limit.")
        if not 1 <= size.value <= len(output):
            raise WorkerError("worker_failed", "Worker returned no valid response.")
        try:
            return json.loads(bytes(output[:size.value]))
        except ValueError as error:
            raise WorkerError("worker_failed", "Worker response was not valid JSON.") from error
    finally:
        if close_job is not None:
            close_job()
        if process.pid is not None:
            if session_ready.value:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if process.is_alive():
                process.kill()
            process.join(timeout=0.5)
            if not process.is_alive():
                process.close()
