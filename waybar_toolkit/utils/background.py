"""Small helpers for running slow, blocking calls off the GTK main thread.

These helpers are GTK-agnostic: the caller passes a ``schedule`` callable
(``GLib.idle_add`` in the UI) used to hand results back to the main thread.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable
from typing import Any

Schedule = Callable[..., Any]


def run_in_background(
    work: Callable[[], Any],
    on_done: Callable[[Any], Any],
    schedule: Schedule,
) -> threading.Thread:
    """Run ``work()`` in a daemon thread, then ``schedule(on_done, result)``.

    Returns the started thread (useful for joining in tests).
    """

    def _target() -> None:
        schedule(on_done, work())

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    return thread


class LatestRequest:
    """Generation counter used to discard results of superseded requests.

    Call :meth:`begin` when starting a request and keep the returned token;
    when the result arrives, apply it only if :meth:`is_current` is true.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._generation = 0

    def begin(self) -> int:
        """Start a new request, invalidating every earlier token."""
        with self._lock:
            self._generation += 1
            return self._generation

    def invalidate(self) -> None:
        """Invalidate all outstanding tokens without starting a request."""
        self.begin()

    def is_current(self, token: int) -> bool:
        """Return True if ``token`` belongs to the most recent request."""
        with self._lock:
            return token == self._generation


class CoalescingWorker:
    """Apply values per key in background threads, keeping only the latest.

    At most one thread runs per key. Values submitted while a call is in
    flight replace each other, so only the newest pending value is applied
    next and calls for the same key never run concurrently or out of order.
    """

    def __init__(
        self,
        apply: Callable[[Hashable, Any], Any],
        on_done: Callable[[Hashable, Any, Any], Any],
        schedule: Schedule,
    ) -> None:
        self._apply = apply
        self._on_done = on_done
        self._schedule = schedule
        self._lock = threading.Lock()
        self._pending: dict[Hashable, Any] = {}
        self._running: dict[Hashable, threading.Thread] = {}

    def submit(self, key: Hashable, value: Any) -> threading.Thread:
        """Queue ``value`` for ``key``; returns the thread serving that key."""
        with self._lock:
            self._pending[key] = value
            thread = self._running.get(key)
            if thread is None:
                thread = threading.Thread(
                    target=self._drain, args=(key,), daemon=True
                )
                self._running[key] = thread
                thread.start()
            return thread

    def _drain(self, key: Hashable) -> None:
        while True:
            with self._lock:
                if key not in self._pending:
                    self._running.pop(key, None)
                    return
                value = self._pending.pop(key)
            result = self._apply(key, value)
            self._schedule(self._on_done, key, value, result)
