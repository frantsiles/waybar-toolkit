"""Tests for the GTK-agnostic background helpers."""

from __future__ import annotations

import threading

from waybar_toolkit.utils.background import (
    CoalescingWorker,
    LatestRequest,
    run_in_background,
)


def _direct(fn, *args):
    fn(*args)
    return False


def test_run_in_background_delivers_result_off_caller_thread() -> None:
    seen: list[tuple[int, bool]] = []
    caller = threading.get_ident()

    def work() -> int:
        seen.append((0, threading.get_ident() != caller))
        return 42

    thread = run_in_background(work, lambda r: seen.append((r, True)), _direct)
    thread.join(timeout=5)
    assert seen == [(0, True), (42, True)]


def test_latest_request_discards_stale_tokens() -> None:
    req = LatestRequest()
    first = req.begin()
    second = req.begin()
    assert not req.is_current(first)
    assert req.is_current(second)
    req.invalidate()
    assert not req.is_current(second)


def test_coalescing_worker_applies_only_latest_pending_value() -> None:
    started = threading.Event()
    release = threading.Event()
    applied: list[int] = []
    done: list[tuple[str, int, bool]] = []

    def apply(key: str, value: int) -> bool:
        applied.append(value)
        if value == 1:
            started.set()
            release.wait(timeout=5)
        return True

    worker = CoalescingWorker(apply, lambda k, v, r: done.append((k, v, r)), _direct)
    thread = worker.submit("dp1", 1)
    assert started.wait(timeout=5)
    # While value 1 is in flight, 2 and 3 arrive; only 3 must be applied.
    worker.submit("dp1", 2)
    worker.submit("dp1", 3)
    release.set()
    thread.join(timeout=5)
    assert applied == [1, 3]
    assert done == [("dp1", 1, True), ("dp1", 3, True)]
