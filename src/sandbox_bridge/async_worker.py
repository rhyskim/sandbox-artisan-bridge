"""Owns the dedicated background thread + asyncio event loop.

customtkinter's `mainloop()` is a blocking call that must run on the main
thread; bleak and websockets both need a running asyncio event loop.
Running them on the same thread causes UI freezes and dropped BLE
notifications (see claude.md section 4, "Async Loop Decoupling"). This
module is the one place that starts/stops that second thread and its
loop.

Deliberately domain-agnostic: AsyncWorker knows nothing about BLE,
Artisan, or RoasterState -- it is a reusable "run an asyncio loop on a
background thread and let other threads submit coroutines to it"
primitive. Domain wiring (RoasterController + ArtisanWebSocketServer)
lives in core/bridge.py; app.py owns one AsyncWorker instance and submits
RoasterBridge coroutines to it from UI callbacks.

Usage (from the main/UI thread):

    worker = AsyncWorker()
    worker.start()
    future = worker.submit(bridge.scan())        # never blocks the caller
    future.add_done_callback(lambda f: ...)       # or poll f.done() from after()
    ...
    worker.stop()
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from typing import Any, Coroutine, Optional

from sandbox_bridge.utils.logging_setup import get_logger

logger = get_logger(__name__)


class AsyncWorker:
    """A background thread running its own asyncio event loop."""

    def __init__(self, thread_name: str = "sandbox-bridge-async-worker") -> None:
        self._thread_name = thread_name
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            raise RuntimeError("AsyncWorker.start() has not been called yet")
        return self._loop

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the background thread and block until its loop is ready.

        Idempotent -- calling start() while already running is a no-op.
        """
        if self.is_running:
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name=self._thread_name, daemon=True)
        self._thread.start()
        self._ready.wait()
        logger.info("AsyncWorker started (thread=%s)", self._thread_name)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.close()

    def submit(self, coro: Coroutine[Any, Any, Any]) -> concurrent.futures.Future:
        """Schedule `coro` on the background loop from any thread.

        Returns immediately with a concurrent.futures.Future -- never call
        `.result()` on it synchronously from the UI thread (that would
        block customtkinter's mainloop). Instead use
        `future.add_done_callback(...)` or poll `future.done()` from a
        `root.after(...)` tick.
        """
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def stop(self, timeout: float = 5.0) -> None:
        """Stop the event loop and join the background thread.

        Safe to call even if start() was never called, or if stop() was
        already called. After stop(), start() can be called again to spin
        up a fresh thread/loop.

        Review-board requirement (M7, graceful exit / zombie prevention):
        `Thread.join(timeout)` returns silently on timeout whether or not
        the thread actually finished -- if a submitted coroutine is stuck
        ignoring cancellation, the loop might not stop within `timeout`
        and this would previously give no indication of that. We now
        check `is_alive()` after joining and log a warning if it's still
        running. This is not a hang, though: the thread was created with
        `daemon=True`, so Python will terminate it automatically the
        moment the process exits either way -- the warning exists purely
        so a stuck shutdown is visible in the logs instead of silent.
        """
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            if self._thread.is_alive():
                logger.warning(
                    "Background thread %r did not stop within %.1fs; it will be "
                    "terminated automatically (as a daemon thread) when the "
                    "process exits, so this will not hang the app -- but it "
                    "means something on the background loop ignored cancellation.",
                    self._thread_name,
                    timeout,
                )
        self._loop = None
        self._thread = None
        self._ready.clear()
        logger.info("AsyncWorker stopped (thread=%s)", self._thread_name)
