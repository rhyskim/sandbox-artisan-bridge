"""Unit tests for app.py -- the top-level bootstrap/wiring layer.

`main()` is tested with MainWindow replaced by a lightweight stub (no
real Tk interpreter, no mainloop) so this stays a fast, deterministic
test of *construction order and wiring* -- the real GUI wiring is
covered separately by tests/test_ui_main_window.py. Since nothing here
ever constructs a customtkinter widget, this file needs none of that
suite's Tk-interpreter isolation.
"""

import asyncio
import queue as queue_module

import sandbox_bridge.app as app_module
from sandbox_bridge.config.settings import LastDevice, Settings
from sandbox_bridge.core.bridge import RoasterBridge
from sandbox_bridge.core.models import DeviceInfo


def _clean_shutdown(worker, bridge) -> None:
    """Mirror MainWindow._on_close()'s real shutdown sequence: explicitly
    disconnect BLE and close the websocket server (bridge.shutdown())
    *before* stopping the loop, instead of abruptly closing the loop out
    from under a still-open server socket (which otherwise logs a
    spurious "Task was destroyed but it is pending!" / "never awaited"
    warning).
    """
    try:
        worker.submit(bridge.shutdown()).result(timeout=2)
    except Exception:
        pass
    worker.stop()


class _FakeWorker:
    """Stand-in for AsyncWorker.submit that just records the coroutine
    (and closes it, to avoid an "unawaited coroutine" warning) instead of
    actually running it -- used where a test only cares *whether* work
    was submitted, not its result.
    """

    def __init__(self):
        self.submitted = []

    def submit(self, coro):
        self.submitted.append(coro)
        return coro


# --- try_autoconnect (review-board requirement 2) ---------------------------

def test_try_autoconnect_connects_when_device_found(monkeypatch):
    async def fake_scan(timeout=5.0):
        return [DeviceInfo(address="AA:BB:CC:DD:EE:FF", name="Sandbox R1")]

    connected_addresses = []

    async def fake_connect(address):
        connected_addresses.append(address)
        return True

    bridge = RoasterBridge(ui_events=queue_module.Queue())
    monkeypatch.setattr(bridge, "scan", fake_scan)
    monkeypatch.setattr(bridge, "connect", fake_connect)

    result = asyncio.run(app_module.try_autoconnect(bridge, "AA:BB:CC:DD:EE:FF"))

    assert result is True
    assert connected_addresses == ["AA:BB:CC:DD:EE:FF"]


def test_try_autoconnect_falls_back_silently_when_device_not_found(monkeypatch):
    async def fake_scan(timeout=5.0):
        return []  # last-known device isn't nearby right now

    connect_attempts = []

    async def fake_connect(address):
        connect_attempts.append(address)
        return True

    bridge = RoasterBridge(ui_events=queue_module.Queue())
    monkeypatch.setattr(bridge, "scan", fake_scan)
    monkeypatch.setattr(bridge, "connect", fake_connect)

    result = asyncio.run(app_module.try_autoconnect(bridge, "AA:BB:CC:DD:EE:FF"))

    assert result is False
    assert connect_attempts == []  # never even attempted to connect


def test_try_autoconnect_returns_false_when_connect_fails(monkeypatch):
    async def fake_scan(timeout=5.0):
        return [DeviceInfo(address="AA:BB:CC:DD:EE:FF", name="Sandbox R1")]

    async def fake_connect(address):
        return False

    bridge = RoasterBridge(ui_events=queue_module.Queue())
    monkeypatch.setattr(bridge, "scan", fake_scan)
    monkeypatch.setattr(bridge, "connect", fake_connect)

    result = asyncio.run(app_module.try_autoconnect(bridge, "AA:BB:CC:DD:EE:FF"))

    assert result is False


# --- _maybe_start_autoconnect ------------------------------------------------

def test_maybe_start_autoconnect_skips_when_disabled():
    worker = _FakeWorker()
    bridge = RoasterBridge(ui_events=queue_module.Queue())
    settings = Settings(
        autoconnect_enabled=False, last_device=LastDevice(address="AA:BB:CC:DD:EE:FF")
    )

    app_module._maybe_start_autoconnect(worker, bridge, settings)

    assert worker.submitted == []


def test_maybe_start_autoconnect_skips_when_no_last_device():
    worker = _FakeWorker()
    bridge = RoasterBridge(ui_events=queue_module.Queue())
    settings = Settings(autoconnect_enabled=True, last_device=None)

    app_module._maybe_start_autoconnect(worker, bridge, settings)

    assert worker.submitted == []


def test_maybe_start_autoconnect_submits_when_enabled_and_device_known():
    worker = _FakeWorker()
    bridge = RoasterBridge(ui_events=queue_module.Queue())
    settings = Settings(
        autoconnect_enabled=True, last_device=LastDevice(address="AA:BB:CC:DD:EE:FF")
    )

    app_module._maybe_start_autoconnect(worker, bridge, settings)

    assert len(worker.submitted) == 1
    worker.submitted[0].close()  # never actually run -- avoid a warning


# --- main() wiring (MainWindow stubbed out; no Tk interpreter involved) -----

def test_main_wires_bridge_and_launches_window(monkeypatch):
    captured = {}

    class FakeMainWindow:
        def __init__(self, settings, worker, bridge, ui_events):
            captured["settings"] = settings
            captured["worker"] = worker
            captured["bridge"] = bridge
            captured["ui_events"] = ui_events

        def mainloop(self):
            captured["mainloop_called"] = True

    monkeypatch.setattr(app_module, "MainWindow", FakeMainWindow)
    monkeypatch.setattr(app_module, "configure_logging", lambda: None)
    monkeypatch.setattr(
        app_module,
        "load_settings",
        lambda: Settings(
            ws_port=8231,
            autoconnect_enabled=False,
            preheat_target_c=195,
            cooling_auto_stop_c=42,
            preheat_pre_alert_enabled=False,
            preheat_pre_alert_c=22,
        ),
    )

    try:
        app_module.main()
        # In real usage, MainWindow.mainloop() blocks for the whole GUI
        # session (minutes/hours), so worker.submit(bridge.start_server())
        # always finishes long before shutdown. FakeMainWindow.mainloop()
        # returns instantly instead, so give the background loop a brief
        # moment to actually finish binding before _clean_shutdown races
        # it (otherwise stop_server() sees is_running=False -- since the
        # bind hasn't completed yet -- and the still-in-flight start()
        # task gets abruptly destroyed when the loop closes).
        import time

        time.sleep(0.15)

        assert captured["mainloop_called"] is True
        assert isinstance(captured["bridge"], RoasterBridge)
        assert captured["settings"].ws_port == 8231
        assert captured["ui_events"] is captured["bridge"].ui_events
        # M10-1 (plan.md 3-2): the saved preheat_target_c/cooling_auto_stop_c
        # settings must actually reach the constructed RoasterBridge --
        # this is the exact "app.py builds bridge.py but forgets to wire
        # the new constructor kwargs" gap this milestone's task explicitly
        # calls out as something to verify, not assume.
        assert captured["bridge"].preheat_target_c == 195
        assert captured["bridge"].cooling_auto_stop_c == 42
        # Same for the preheat pre-alert setting -- it has to reach the
        # controller, which is what actually checks the threshold.
        assert captured["bridge"].controller.preheat_pre_alert_enabled is False
        assert captured["bridge"].controller.preheat_pre_alert_c == 22
    finally:
        _clean_shutdown(captured["worker"], captured["bridge"])


def test_main_attempts_autoconnect_when_enabled_with_last_device(monkeypatch):
    captured = {}

    class FakeMainWindow:
        def __init__(self, settings, worker, bridge, ui_events):
            captured["worker"] = worker
            captured["bridge"] = bridge

        def mainloop(self):
            pass

    autoconnect_calls = []

    async def fake_try_autoconnect(bridge, address):
        autoconnect_calls.append(address)
        return True

    monkeypatch.setattr(app_module, "MainWindow", FakeMainWindow)
    monkeypatch.setattr(app_module, "configure_logging", lambda: None)
    monkeypatch.setattr(app_module, "try_autoconnect", fake_try_autoconnect)
    monkeypatch.setattr(
        app_module,
        "load_settings",
        lambda: Settings(
            ws_port=8232,
            autoconnect_enabled=True,
            last_device=LastDevice(address="AA:BB:CC:DD:EE:FF"),
        ),
    )

    try:
        app_module.main()
        # Autoconnect runs on the background loop; give it a moment.
        import time

        time.sleep(0.3)
        assert autoconnect_calls == ["AA:BB:CC:DD:EE:FF"]
    finally:
        _clean_shutdown(captured["worker"], captured["bridge"])
