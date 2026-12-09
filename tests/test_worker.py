import os
import sys
import time

import pytest

from vericlaim.worker import WorkerError, WorkerLimits, run_worker


pytestmark = pytest.mark.skipif(sys.platform not in {"win32", "linux"}, reason="Platform has no bounded worker.")


def worker_summary():
    os.write(1, b"worker stdout must not leak")
    os.write(2, b"worker stderr must not leak")
    return {"pid": os.getpid()}


def allocate_memory():
    return len(bytearray(256 * 1024 * 1024))


def spin_cpu():
    while True:
        pass


def test_worker_is_separate_and_reserves_parent_output(capfd):
    result = run_worker(worker_summary)

    assert result["pid"] != os.getpid()
    assert capfd.readouterr() == ("", "")


def test_worker_stops_a_stalled_operation_at_deadline():
    limits = WorkerLimits(wall_seconds=2.0)
    started = time.monotonic()

    with pytest.raises(WorkerError) as failure:
        run_worker(time.sleep, 20, limits=limits)

    assert failure.value.code == "worker_timeout"
    assert time.monotonic() - started < 6.0


def test_worker_os_memory_limit_is_enforced():
    limits = WorkerLimits(memory_bytes=192 * 1024 * 1024)

    with pytest.raises(WorkerError) as failure:
        run_worker(allocate_memory, limits=limits)

    assert failure.value.code == "worker_resource_or_crash"


def test_worker_os_cpu_limit_is_enforced_before_wall_timeout():
    limits = WorkerLimits(wall_seconds=12.0, cpu_seconds=1)

    with pytest.raises(WorkerError) as failure:
        run_worker(spin_cpu, limits=limits)

    assert failure.value.code == "worker_resource_or_crash"


def test_worker_rejects_oversized_responses():
    limits = WorkerLimits(output_bytes=80)

    with pytest.raises(WorkerError) as failure:
        run_worker(str, "a" * 8192, limits=limits)

    assert failure.value.code == "worker_output_limit"


def test_platform_without_resource_enforcement_fails_closed(monkeypatch):
    monkeypatch.setattr("vericlaim.worker.sys.platform", "unsupported")

    with pytest.raises(WorkerError) as failure:
        run_worker(worker_summary)

    assert failure.value.code == "worker_unavailable"
