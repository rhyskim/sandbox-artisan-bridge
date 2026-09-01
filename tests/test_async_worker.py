"""Unit tests for async_worker.AsyncWorker -- the background thread + loop
primitive that keeps bleak/websockets off the customtkinter main thread.

These tests spin up a real background thread each time (no mocking) since
the whole point of this module is thread/loop lifecycle correctness.
"""

import asyncio
import logging
import time

import pytest

from sandbox_bridge.async_worker import AsyncWorker


async def _add(a, b):
    return a + b


async def _sleep_and_return(value, delay=0.02):
    await asyncio.sleep(delay)
    return value


def test_submit_before_start_raises():
    worker = AsyncWorker()
    coro = _add(1, 2)
    try:
        with pytest.raises(RuntimeError):
            worker.submit(coro)
    finally:
        coro.close()  # avoid a "coroutine was never awaited" warning


def test_start_submit_stop_lifecycle():
    worker = AsyncWorker()
    worker.start()
    try:
        assert worker.is_running
        future = worker.submit(_add(2, 3))
        assert future.result(timeout=2) == 5
    finally:
        worker.stop()
    assert not worker.is_running


def test_stop_is_safe_without_start():
    worker = AsyncWorker()
    worker.stop()  # must not raise


def test_start_is_idempotent():
    worker = AsyncWorker()
    worker.start()
    try:
        first_loop = worker.loop
        worker.start()  # no-op: already running
        assert worker.loop is first_loop
    finally:
        worker.stop()


def test_multiple_concurrent_submits_run_on_the_same_loop():
    worker = AsyncWorker()
    worker.start()
    try:
        futures = [worker.submit(_sleep_and_return(i)) for i in range(5)]
        results = [f.result(timeout=2) for f in futures]
        assert results == [0, 1, 2, 3, 4]
    finally:
        worker.stop()


def test_worker_can_restart_after_stop():
    worker = AsyncWorker()
    worker.start()
    worker.stop()

    worker.start()
    try:
        future = worker.submit(_add(10, 5))
        assert future.result(timeout=2) == 15
    finally:
        worker.stop()


def test_submit_after_stop_raises():
    worker = AsyncWorker()
    worker.start()
    worker.stop()
    coro = _add(1, 1)
    try:
        with pytest.raises(RuntimeError):
            worker.submit(coro)
    finally:
        coro.close()


def test_stop_warns_when_background_thread_does_not_join_in_time(caplog):
    """Review-board requirement (M7, zombie-process prevention): if the
    background loop is genuinely stuck (a submitted coroutine ignoring
    cancellation, blocking the loop with real synchronous work), stop()
    must not pretend everything shut down cleanly -- it should warn.

    Simulated with a coroutine that calls the *blocking* time.sleep (not
    `await asyncio.sleep`) -- this truly occupies the loop's single
    thread for real wall-clock time, so a short stop(timeout=...) call
    genuinely can't join in time, exactly like a real stuck callback would.
    """
    worker = AsyncWorker()
    worker.start()

    async def blocking_coro():
        time.sleep(0.4)

    worker.submit(blocking_coro())
    time.sleep(0.05)  # let the loop actually start executing the blocking call

    with caplog.at_level(logging.WARNING, logger="sandbox_bridge.async_worker"):
        worker.stop(timeout=0.05)

    assert any("did not stop within" in record.message for record in caplog.records)

    # Let the real blocking sleep finish so it doesn't bleed into another test.
    time.sleep(0.5)
