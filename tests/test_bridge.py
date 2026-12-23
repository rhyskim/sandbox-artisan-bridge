"""Unit tests for core.bridge.RoasterBridge -- the BLE <-> Artisan wiring.

RoasterController.connect/disconnect are monkeypatched where a test only
needs to verify RoasterBridge's own task-lifecycle bookkeeping (since
those methods require a real Bluetooth adapter, already covered
separately by tests/test_ble_controller.py). The Artisan websocket server
lifecycle is exercised for real (real socket bind/close on a scratch
port), matching the manual integration smoke test already run for
core/ws_server.py.
"""

import asyncio
import contextlib
import logging
import queue as queue_module

import pytest

import sandbox_bridge.core.bridge as bridge_module
from sandbox_bridge.core.bridge import RoasterBridge
from sandbox_bridge.core.models import ControllerEvent, DeviceInfo, TemperatureReading


def _drain(q: queue_module.Queue):
    items = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue_module.Empty:
            break
    return items


# --- event forwarding --------------------------------------------------------

def test_emit_forwards_events_to_ui_queue():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._emit(ControllerEvent(kind="error", message="boom"))
    events = _drain(q)
    assert len(events) == 1
    assert events[0].kind == "error"
    assert events[0].message == "boom"


def test_emit_drops_event_when_queue_full_without_raising():
    q = queue_module.Queue(maxsize=1)
    q.put_nowait(ControllerEvent(kind="placeholder"))
    bridge = RoasterBridge(ui_events=q)
    bridge._emit(ControllerEvent(kind="error", message="dropped"))  # must not raise
    events = _drain(q)
    assert len(events) == 1
    assert events[0].kind == "placeholder"


# --- M9-1: DROP/OFF -> HSTOP -> COTIME safety sequence ---------------------
# (supersedes the M6 "COOLING alone" behavior -- claude.md 7.2/1: a bare
# cooling-start command skips the "stop roasting" step and can leave the
# heater on with beans already dropped. M11, plan.md 3-3: the real
# cooling-start wire command is COTIME, not COOLING -- vendor-app BLE
# capture confirmed COOLING never appears in the genuine app's traffic.)

def test_handle_artisan_command_drop_forces_hstop_then_cooling():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.handle_artisan_command("DROP")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    assert bridge.controller.command_queue.empty()
    kinds = [e.kind for e in _drain(q)]
    assert "auto_cooling" in kinds
    assert "cooling_started_advisory" in kinds


def test_handle_artisan_command_off_forces_hstop_then_cooling_case_insensitive():
    # M10-2: OFF is now session-aware (superseded from M9's "always
    # HSTOP -> COTIME" version) -- during preheating/roasting it still
    # forces the full stop-then-cool sequence.
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.state.session = "roasting"
    bridge.handle_artisan_command("  off ")  # whitespace + lowercase
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"


def test_handle_artisan_command_does_not_forward_literal_drop_or_off():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.handle_artisan_command("DROP")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    assert bridge.controller.command_queue.empty()  # nothing else was queued


def test_drop_ble_write_order_and_min_interval_enforced(monkeypatch):
    # End-to-end through the real command_processor/_write path (not just
    # the queue) -- verifies the *actual BLE write order* is exactly
    # HSTOP then COTIME, and that the two writes are spaced by at least
    # the 150ms minimum interval (core/ble_controller.py's
    # MIN_COMMAND_INTERVAL_S), which is enforced as a general rule in
    # RoasterController._write, not special-cased for this sequence.
    import time

    import sandbox_bridge.core.ble_controller as ble_controller_module

    class _FakeClient:
        def __init__(self):
            self.is_connected = True
            self.writes = []

        async def write_gatt_char(self, uuid, payload, response=False):
            self.writes.append((payload, time.monotonic()))

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    fake_client = _FakeClient()
    bridge.controller.client = fake_client

    async def scenario():
        processor = asyncio.create_task(bridge.controller.command_processor())
        bridge.handle_artisan_command("DROP")
        await asyncio.sleep(0.5)
        processor.cancel()
        try:
            await processor
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())

    assert [payload for payload, _ in fake_client.writes] == [b"HSTOP", b"COTIME" + (3600).to_bytes(2, "big")]
    (_, t_hstop), (_, t_cooling) = fake_client.writes
    assert t_cooling - t_hstop >= ble_controller_module.MIN_COMMAND_INTERVAL_S - 0.02


def test_handle_artisan_command_does_not_false_positive_on_similar_words():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.handle_artisan_command("OFFSET 5")  # must NOT match "OFF"
    queued = bridge.controller.command_queue.get_nowait()
    assert queued == "OFFSET 5"


# --- M9-2: FAN -> DRAW alias, applied at handle_artisan_command --------------

def test_handle_artisan_command_rewrites_fan_to_draw():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.handle_artisan_command("FAN 40")
    assert bridge.controller.command_queue.get_nowait() == "DRAW 40"


def test_handle_artisan_command_does_not_mistake_fancy_for_fan():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.handle_artisan_command("FANCY 40")
    assert bridge.controller.command_queue.get_nowait() == "FANCY 40"


def test_handle_artisan_command_passes_through_normal_commands_unchanged():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.handle_artisan_command("HEAT 80")
    assert bridge.controller.command_queue.get_nowait() == "HEAT 80"


def test_handle_artisan_command_literal_cooling_joins_off_safety_branch_when_idle():
    # M11 (plan.md 3-3): literal "COOLING" no longer passes straight
    # through to the wire unchanged -- vendor-app BLE capture confirmed
    # it was never a real wire command in the first place (claude.md 10),
    # so it now joins OFF's session-aware safety branch instead of its
    # own direct-passthrough branch. Session defaults to "idle", so this
    # is HSTOP-only (defensive -- nothing to cool down from).
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.handle_artisan_command("COOLING")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.empty()  # no COTIME queued
    kinds = [e.kind for e in _drain(q)]
    assert "auto_cooling" in kinds


def test_ws_server_push_message_routes_through_safety_net(monkeypatch):
    # End-to-end through the actual wiring: ws_server's command_sink is
    # bridge.handle_artisan_command, not controller.add_command directly.
    import json

    async def scenario():
        q = queue_module.Queue()
        bridge = RoasterBridge(ui_events=q)

        class FakeWebSocket:
            def __init__(self):
                self.sent = []

            async def send(self, message):
                self.sent.append(message)

        ws = FakeWebSocket()
        await bridge.ws_server._handle_message(ws, json.dumps({"id": 1, "pushMessage": "DROP"}))
        assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
        assert bridge.controller.command_queue.get_nowait() == "HSTOP"
        assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
        assert json.loads(ws.sent[0]) == {"success": True}

    asyncio.run(scenario())


# --- scan ----------------------------------------------------------------

def test_scan_emits_scan_result_event(monkeypatch):
    async def fake_scan_for_devices(timeout=5.0):
        return [DeviceInfo(address="AA:BB:CC:DD:EE:FF", name="Sandbox R1")]

    monkeypatch.setattr(bridge_module, "scan_for_devices", fake_scan_for_devices)

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    devices = asyncio.run(bridge.scan())

    assert devices == [DeviceInfo(address="AA:BB:CC:DD:EE:FF", name="Sandbox R1")]
    events = _drain(q)
    assert len(events) == 1
    assert events[0].kind == "scan_result"
    assert events[0].devices == devices


def test_scan_failure_emits_error_then_empty_scan_result(monkeypatch):
    async def failing_scan_for_devices(timeout=5.0):
        raise RuntimeError("no Bluetooth adapter")

    monkeypatch.setattr(bridge_module, "scan_for_devices", failing_scan_for_devices)

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    devices = asyncio.run(bridge.scan())

    assert devices == []
    kinds = [e.kind for e in _drain(q)]
    assert kinds == ["error", "scan_result"]


# --- BLE connect/disconnect task bookkeeping --------------------------------

def test_connect_starts_command_processor_task(monkeypatch):
    async def fake_connect(address):
        return True

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    monkeypatch.setattr(bridge.controller, "connect", fake_connect)

    async def scenario():
        connected = await bridge.connect("AA:BB:CC:DD:EE:FF")
        assert connected is True
        assert bridge._command_processor_task is not None
        await bridge._cancel_task("_command_processor_task")

    asyncio.run(scenario())


def test_connect_failure_does_not_start_task(monkeypatch):
    async def fake_connect(address):
        return False

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    monkeypatch.setattr(bridge.controller, "connect", fake_connect)

    async def scenario():
        connected = await bridge.connect("AA:BB:CC:DD:EE:FF")
        assert connected is False
        assert bridge._command_processor_task is None

    asyncio.run(scenario())


def test_disconnect_cancels_command_processor_task(monkeypatch):
    async def fake_connect(address):
        return True

    async def fake_disconnect():
        return None

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    monkeypatch.setattr(bridge.controller, "connect", fake_connect)
    monkeypatch.setattr(bridge.controller, "disconnect", fake_disconnect)

    async def scenario():
        await bridge.connect("AA:BB:CC:DD:EE:FF")
        assert bridge._command_processor_task is not None
        await bridge.disconnect()
        assert bridge._command_processor_task is None

    asyncio.run(scenario())


def test_connect_starts_ack_watchdog_task_and_disconnect_cancels_it(monkeypatch):
    # M-ack-detection (2026-09-01, plan.md C): ack_watchdog_task follows the
    # exact same start/cancel lifecycle as _temp_poll_task above.
    async def fake_connect(address):
        return True

    async def fake_disconnect():
        return None

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    monkeypatch.setattr(bridge.controller, "connect", fake_connect)
    monkeypatch.setattr(bridge.controller, "disconnect", fake_disconnect)

    async def scenario():
        await bridge.connect("AA:BB:CC:DD:EE:FF")
        assert bridge._ack_watchdog_task is not None
        assert not bridge._ack_watchdog_task.done()
        await bridge.disconnect()
        assert bridge._ack_watchdog_task is None

    asyncio.run(scenario())


# --- Artisan websocket server lifecycle (real socket, scratch port) ---------

def test_server_lifecycle_emits_events_and_is_idempotent():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, ws_port=8123)

    async def scenario():
        await bridge.start_server()
        await bridge.start_server()  # idempotent: no duplicate task/event
        await asyncio.sleep(0.1)
        await bridge.stop_server()
        await bridge.stop_server()  # idempotent

    asyncio.run(scenario())

    kinds = [e.kind for e in _drain(q)]
    assert kinds == ["server_started", "server_stopped"]


def test_shutdown_tears_down_connection_and_server(monkeypatch):
    async def fake_connect(address):
        return True

    async def fake_disconnect():
        return None

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, ws_port=8124)
    monkeypatch.setattr(bridge.controller, "connect", fake_connect)
    monkeypatch.setattr(bridge.controller, "disconnect", fake_disconnect)

    async def scenario():
        await bridge.connect("AA:BB:CC:DD:EE:FF")
        await bridge.start_server()
        await asyncio.sleep(0.1)
        await bridge.shutdown()
        assert bridge._command_processor_task is None
        assert bridge.ws_server.is_running is False

    asyncio.run(scenario())


# --- M7: exception handling / resilience ------------------------------------

def test_scan_bluetooth_unavailable_emits_specific_error_code(monkeypatch):
    from bleak.exc import BleakBluetoothNotAvailableError, BleakBluetoothNotAvailableReason

    async def bt_off_scan(timeout=5.0):
        raise BleakBluetoothNotAvailableError(
            "Bluetooth radio is not powered on.", BleakBluetoothNotAvailableReason.POWERED_OFF
        )

    monkeypatch.setattr(bridge_module, "scan_for_devices", bt_off_scan)

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    devices = asyncio.run(bridge.scan())

    assert devices == []
    events = _drain(q)
    assert [e.kind for e in events] == ["error", "scan_result"]
    assert events[0].code == "bluetooth_unavailable"


def test_start_server_port_conflict_does_not_crash_and_emits_error():
    # A REAL OSError: bind two bridges to the exact same port for real.
    q1 = queue_module.Queue()
    q2 = queue_module.Queue()
    bridge1 = RoasterBridge(ui_events=q1, ws_port=8155)
    bridge2 = RoasterBridge(ui_events=q2, ws_port=8155)

    async def scenario():
        await bridge1.start_server()
        assert bridge1.ws_server.is_running is True

        await bridge2.start_server()  # must not raise -- port is taken
        assert bridge2.ws_server.is_running is False

        await bridge1.stop_server()

    asyncio.run(scenario())

    events2 = [e for e in _drain(q2)]
    assert len(events2) == 1
    assert events2[0].kind == "error"
    assert events2[0].code == "ws_port_in_use"
    assert events2[0].message == "8155"

    events1_kinds = [e.kind for e in _drain(q1)]
    assert events1_kinds == ["server_started", "server_stopped"]


def test_start_server_after_port_conflict_can_retry_once_freed():
    q1 = queue_module.Queue()
    q2 = queue_module.Queue()
    bridge1 = RoasterBridge(ui_events=q1, ws_port=8156)
    bridge2 = RoasterBridge(ui_events=q2, ws_port=8156)

    async def scenario():
        await bridge1.start_server()
        await bridge2.start_server()  # fails: port taken
        assert bridge2.ws_server.is_running is False

        await bridge1.stop_server()  # free the port
        await bridge2.start_server()  # now succeeds
        assert bridge2.ws_server.is_running is True
        await bridge2.stop_server()

    asyncio.run(scenario())


# --- M9-4: overheat guardrail (claude.md 8.4) -------------------------------

def test_overheat_not_triggered_just_below_threshold():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    reading = TemperatureReading(channel="ET", phase="CT", value_celsius=249)
    bridge._emit(ControllerEvent(kind="temperature", reading=reading))
    assert bridge.controller.command_queue.empty()
    assert not any(e.kind == "error" for e in _drain(q))


def test_overheat_triggers_hstop_then_cooling_exactly_once_at_threshold():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    hot = TemperatureReading(channel="BT", phase="CT", value_celsius=250)
    bridge._emit(ControllerEvent(kind="temperature", reading=hot))
    bridge._emit(ControllerEvent(kind="temperature", reading=hot))  # sustained overheat
    bridge._emit(ControllerEvent(kind="temperature", reading=hot))
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    assert bridge.controller.command_queue.empty()  # the 2nd/3rd hot frame did not re-trigger

    error_events = [e for e in _drain(q) if e.kind == "error" and e.code == "overheat_emergency"]
    assert len(error_events) == 1
    assert error_events[0].message == "BT=250"


def test_overheat_rearms_after_temperature_drops_back_under_threshold():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    hot = TemperatureReading(channel="ET", phase="CT", value_celsius=260)
    normal = TemperatureReading(channel="ET", phase="CT", value_celsius=200)

    bridge._emit(ControllerEvent(kind="temperature", reading=hot))
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    _drain(q)

    bridge._emit(ControllerEvent(kind="temperature", reading=normal))  # rearms the latch
    bridge._emit(ControllerEvent(kind="temperature", reading=hot))  # fires again

    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"


def test_overheat_ignores_events_without_a_reading():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._emit(ControllerEvent(kind="temperature"))  # reading=None, must not crash
    assert bridge.controller.command_queue.empty()


# --- M9-6: emergency stop (claude.md 8.5) -----------------------------------

def test_emergency_stop_queues_preheat_stop_then_hstop_then_cooling():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)

    asyncio.run(bridge.emergency_stop())

    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    assert bridge.controller.command_queue.empty()


def test_emergency_stop_emits_translatable_error_event():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)

    asyncio.run(bridge.emergency_stop())

    events = [e for e in _drain(q) if e.kind == "error"]
    assert len(events) == 1
    assert events[0].code == "emergency_stop_activated"


def test_emergency_stop_ble_write_order_and_min_interval_enforced():
    # Same real command_processor/_write path used by the DROP/OFF test
    # above -- confirms the *actual BLE write order* is PREHEAT_STOP does
    # not reach the wire (it's a queue-only sentinel handled by
    # process_command, see core/ble_controller.py), followed by HSTOP then
    # COTIME with the usual 150ms minimum spacing between real writes.
    import time

    import sandbox_bridge.core.ble_controller as ble_controller_module

    class _FakeClient:
        def __init__(self):
            self.is_connected = True
            self.writes = []

        async def write_gatt_char(self, uuid, payload, response=False):
            self.writes.append((payload, time.monotonic()))

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    fake_client = _FakeClient()
    bridge.controller.client = fake_client

    async def scenario():
        processor = asyncio.create_task(bridge.controller.command_processor())
        await bridge.emergency_stop()
        await asyncio.sleep(0.5)
        processor.cancel()
        try:
            await processor
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())

    assert [payload for payload, _ in fake_client.writes] == [b"HSTOP", b"COTIME" + (3600).to_bytes(2, "big")]
    (_, t_hstop), (_, t_cooling) = fake_client.writes
    assert t_cooling - t_hstop >= ble_controller_module.MIN_COMMAND_INTERVAL_S - 0.02


def test_emergency_stop_cancels_an_in_progress_preheat():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.controller.preheat_target = 200  # simulate an active preheat

    async def scenario():
        processor = asyncio.create_task(bridge.controller.command_processor())
        await bridge.emergency_stop()
        await asyncio.sleep(0.1)
        processor.cancel()
        try:
            await processor
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())

    assert bridge.controller.preheat_target is None


# --- M9-5: Artisan-lost-mid-roast safety cooling (claude.md 8.2) -----------

def test_artisan_lost_during_roasting_triggers_safety_cooling_after_timeout():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, artisan_lost_timeout=0.05)
    bridge.state.session = "roasting"

    async def scenario():
        bridge._on_artisan_client_change(0)
        await asyncio.sleep(0.2)

    asyncio.run(scenario())

    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    codes = [e.code for e in _drain(q) if e.kind == "error"]
    assert "artisan_lost_safety_cooling" in codes


def test_artisan_reconnect_within_grace_period_cancels_the_timer():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, artisan_lost_timeout=0.05)
    bridge.state.session = "roasting"

    async def scenario():
        bridge._on_artisan_client_change(0)
        await asyncio.sleep(0.02)  # well inside the 0.05s grace period
        bridge._on_artisan_client_change(1)  # reconnected
        await asyncio.sleep(0.2)  # well past the original timeout

    asyncio.run(scenario())

    assert bridge.controller.command_queue.empty()
    assert not any(e.kind == "error" for e in _drain(q))


def test_artisan_lost_watchdog_does_not_arm_outside_roasting_session():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, artisan_lost_timeout=0.05)
    bridge.state.session = "idle"  # not roasting

    async def scenario():
        bridge._on_artisan_client_change(0)
        await asyncio.sleep(0.2)

    asyncio.run(scenario())

    assert bridge.controller.command_queue.empty()


def test_ws_server_client_disconnect_during_roast_triggers_bridge_safety_cooling():
    # End-to-end through the real ws_server registration wiring (not just
    # calling bridge._on_artisan_client_change directly) -- confirms
    # ws_server's on_client_change callback is actually connected.
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, artisan_lost_timeout=0.05)
    bridge.state.session = "roasting"

    class FakeWebSocket:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration  # closes immediately after registering

    async def scenario():
        await bridge.ws_server.handle_client(FakeWebSocket())
        await asyncio.sleep(0.2)

    asyncio.run(scenario())

    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"


# --- M10-2: session-aware DROP/OFF/COOLING_STOP table (plan.md 3-2) --------
# The real-hardware bug this milestone fixes: OFF used to always force a
# fresh HSTOP -> COTIME, and re-sending COTIME while already cooling
# *restarts* the cycle (observed as the fan ramping back up instead of
# stopping). DROP stays unconditional; OFF and the new COOLING_STOP token
# are now session-aware. (M11, plan.md 3-3: the wire command was
# corrected from COOLING to COTIME after vendor-app BLE capture showed
# COOLING was never a real command in the first place.)

@pytest.mark.parametrize("session", ["idle", "preheating", "roasting", "cooling"])
def test_drop_always_forces_hstop_then_cooling_regardless_of_session(session):
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.state.session = session
    bridge.handle_artisan_command("DROP")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    assert bridge.controller.command_queue.empty()


@pytest.mark.parametrize("session", ["preheating", "roasting"])
def test_off_during_active_session_forces_hstop_then_cooling(session):
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.state.session = session
    bridge.handle_artisan_command("OFF")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    assert bridge.controller.command_queue.empty()


@pytest.mark.parametrize("session", ["cooling", "idle"])
def test_off_during_cooling_or_idle_sends_hstop_only(session):
    # This is the exact bug plan.md's real-hardware test uncovered: OFF
    # while already cooling must NOT re-send COTIME (that restarts the
    # cycle instead of stopping it).
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.state.session = session
    bridge.handle_artisan_command("OFF")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.empty()  # no COTIME queued
    kinds = [e.kind for e in _drain(q)]
    assert "auto_cooling" in kinds


@pytest.mark.parametrize("session", ["idle", "preheating", "roasting", "cooling"])
def test_cooling_stop_token_always_sends_hstop_only_regardless_of_session(session):
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.state.session = session
    bridge.handle_artisan_command("COOLING_STOP")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.empty()  # no COTIME queued
    kinds = [e.kind for e in _drain(q)]
    assert "auto_cooling" in kinds


def test_cooling_stop_token_case_insensitive_and_trimmed():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.handle_artisan_command("  cooling_stop  ")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.empty()


def test_stop_cooling_public_method_sends_hstop_only():
    # The GUI's new "stop cooling" button (worker.submit(bridge.stop_cooling())).
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.state.session = "cooling"
    asyncio.run(bridge.stop_cooling())
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.empty()


def test_handle_artisan_command_literal_cooling_forces_full_sequence_during_active_session():
    # M11 (plan.md 3-3): the pre-M11 version of this test asserted that
    # literal "COOLING" bypassed the safety net entirely and reached the
    # wire unchanged -- that premise no longer holds. "COOLING" now joins
    # OFF's session-aware branch, so during an active session it forces
    # the same full HSTOP -> COTIME sequence, complete with the
    # "auto_cooling" advisory event.
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge.state.session = "roasting"
    bridge.handle_artisan_command("COOLING")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"
    assert bridge.controller.command_queue.empty()
    kinds = [e.kind for e in _drain(q)]
    assert "auto_cooling" in kinds


# --- M10-2: 50C cooling auto-stop (grace period + 3x debounce) -------------

def _cl_reading(value_celsius: int, channel: str = "ET") -> TemperatureReading:
    return TemperatureReading(channel=channel, phase="CL", value_celsius=value_celsius)


def test_cooling_auto_stop_does_not_fire_within_grace_period():
    # Uses the real (10s) default grace period -- readings sent back to
    # back in a test take far less than 10 real seconds, so even 3
    # qualifying consecutive readings must not fire yet.
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    low = _cl_reading(10)
    for _ in range(3):
        bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.empty()


def test_cooling_auto_stop_debounce_does_not_fire_on_two_low_readings():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._COOLING_AUTO_STOP_GRACE_S = 0.0  # bypass timing, test debounce in isolation
    low = _cl_reading(10)
    bridge._emit(ControllerEvent(kind="temperature", reading=low))
    bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.empty()


def test_cooling_auto_stop_resets_consecutive_count_on_a_high_reading():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._COOLING_AUTO_STOP_GRACE_S = 0.0
    low = _cl_reading(10)
    high = _cl_reading(90)
    bridge._emit(ControllerEvent(kind="temperature", reading=low))
    bridge._emit(ControllerEvent(kind="temperature", reading=low))
    bridge._emit(ControllerEvent(kind="temperature", reading=high))  # resets streak to 0
    bridge._emit(ControllerEvent(kind="temperature", reading=low))
    bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.empty()  # never 3 *consecutive* low readings


def test_cooling_auto_stop_fires_on_exactly_three_consecutive_low_readings():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._COOLING_AUTO_STOP_GRACE_S = 0.0
    low = _cl_reading(45)
    for _ in range(3):
        bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.empty()  # never a re-sent COTIME
    events = [e for e in _drain(q) if e.kind == "cooling_complete"]
    assert len(events) == 1


def test_cooling_auto_stop_is_latched_and_does_not_refire():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._COOLING_AUTO_STOP_GRACE_S = 0.0
    low = _cl_reading(45)
    for _ in range(5):  # well past the 3-reading debounce threshold
        bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.empty()  # exactly one HSTOP, not five


def test_cooling_auto_stop_rearms_after_a_fresh_cooling_cycle():
    # M11 (plan.md 3-3): literal "COOLING" no longer has its own
    # direct-passthrough rearm point -- it now joins OFF's session-aware
    # branch (see test_handle_artisan_command_literal_cooling_forces_full_
    # sequence_during_active_session). Simulating an active session here
    # (session="roasting") makes "COOLING" force the full HSTOP -> COTIME
    # sequence, which is one of the two remaining rearm points.
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._COOLING_AUTO_STOP_GRACE_S = 0.0
    low = _cl_reading(45)

    for _ in range(3):
        bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"  # first cycle fires
    _drain(q)

    bridge.state.session = "roasting"
    bridge.handle_artisan_command("COOLING")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"

    for _ in range(3):
        bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"  # fires again
    assert bridge.controller.command_queue.empty()


def test_cooling_auto_stop_rearms_via_safety_net_cooling_too():
    # The other rearm point: COTIME queued by _send_hstop_sequence
    # (also_cool=True), e.g. via DROP.
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._COOLING_AUTO_STOP_GRACE_S = 0.0
    low = _cl_reading(45)

    for _ in range(3):
        bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    _drain(q)

    bridge.handle_artisan_command("DROP")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"
    assert bridge.controller.command_queue.get_nowait() == "COTIME 3600"

    for _ in range(3):
        bridge._emit(ControllerEvent(kind="temperature", reading=low))
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"
    assert bridge.controller.command_queue.get_nowait() == "HSTOP"


def test_cooling_auto_stop_ignores_non_cl_phase_readings():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._COOLING_AUTO_STOP_GRACE_S = 0.0
    roasting_low = TemperatureReading(channel="BT", phase="CT", value_celsius=10)
    for _ in range(5):
        bridge._emit(ControllerEvent(kind="temperature", reading=roasting_low))
    assert bridge.controller.command_queue.empty()


def test_cooling_auto_stop_ignores_events_without_a_reading():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    bridge._emit(ControllerEvent(kind="temperature"))  # reading=None, must not crash
    assert bridge.controller.command_queue.empty()


# --- M10-1: outward "PREHEAT" rewrite + target-temperature setting ---------

def test_handle_artisan_command_rewrites_bare_preheat_to_configured_target():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, preheat_target_c=185)
    bridge.handle_artisan_command("PREHEAT")
    assert bridge.controller.command_queue.get_nowait() == ("PREHEAT", 185, None, None, None)


def test_handle_artisan_command_bare_preheat_case_insensitive_and_trimmed():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, preheat_target_c=170)
    bridge.handle_artisan_command("  preheat  ")
    assert bridge.controller.command_queue.get_nowait() == ("PREHEAT", 170, None, None, None)


def test_handle_artisan_command_preheat_stop_is_not_mistaken_for_bare_preheat():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, preheat_target_c=170)
    bridge.handle_artisan_command("PREHEAT_STOP")
    assert bridge.controller.command_queue.get_nowait() == "PREHEAT_STOP"


def test_handle_artisan_command_explicit_preheat_with_args_passes_through_unchanged():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, preheat_target_c=170)
    bridge.handle_artisan_command("PREHEAT 200 60 5 1200")
    assert bridge.controller.command_queue.get_nowait() == ("PREHEAT", 200, 60, 5, 1200)


def test_set_preheat_target_updates_live_value():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    asyncio.run(bridge.set_preheat_target(190))
    assert bridge.preheat_target_c == 190
    bridge.handle_artisan_command("PREHEAT")
    assert bridge.controller.command_queue.get_nowait() == ("PREHEAT", 190, None, None, None)


def test_set_preheat_target_clamps_to_safe_range():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    asyncio.run(bridge.set_preheat_target(500))
    assert bridge.preheat_target_c == 230
    asyncio.run(bridge.set_preheat_target(1))
    assert bridge.preheat_target_c == 60


# --- M10-1 (this milestone's UI task): set_cooling_auto_stop -----------------
# The settings panel's second numeric entry -- added in this pass since the
# prior core milestone only wired a constructor parameter, not a live
# setter (see this method's own docstring in core/bridge.py).


def test_set_cooling_auto_stop_updates_live_value():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, cooling_auto_stop_c=50)
    asyncio.run(bridge.set_cooling_auto_stop(45))
    assert bridge.cooling_auto_stop_c == 45


def test_set_cooling_auto_stop_clamps_to_safe_range():
    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q)
    asyncio.run(bridge.set_cooling_auto_stop(500))
    assert bridge.cooling_auto_stop_c == 80
    asyncio.run(bridge.set_cooling_auto_stop(1))
    assert bridge.cooling_auto_stop_c == 30


# --- preheat pre-alert setting ------------------------------------------------


def test_pre_alert_defaults_reach_the_controller():
    bridge = RoasterBridge(ui_events=queue_module.Queue())
    assert bridge.preheat_pre_alert_enabled is True
    assert bridge.preheat_pre_alert_c == 10
    assert bridge.controller.preheat_pre_alert_enabled is True
    assert bridge.controller.preheat_pre_alert_c == 10


def test_pre_alert_constructor_arguments_reach_the_controller():
    bridge = RoasterBridge(
        ui_events=queue_module.Queue(), preheat_pre_alert_enabled=False, preheat_pre_alert_c=20
    )
    assert bridge.controller.preheat_pre_alert_enabled is False
    assert bridge.controller.preheat_pre_alert_c == 20


def test_pre_alert_constructor_clamps_delta():
    bridge = RoasterBridge(ui_events=queue_module.Queue(), preheat_pre_alert_c=500)
    assert bridge.controller.preheat_pre_alert_c == 50


def test_set_preheat_pre_alert_updates_controller_live():
    bridge = RoasterBridge(ui_events=queue_module.Queue())
    asyncio.run(bridge.set_preheat_pre_alert(False, 25))
    assert bridge.controller.preheat_pre_alert_enabled is False
    assert bridge.controller.preheat_pre_alert_c == 25
    assert (bridge.preheat_pre_alert_enabled, bridge.preheat_pre_alert_c) == (False, 25)
    asyncio.run(bridge.set_preheat_pre_alert(True, 15))
    assert bridge.controller.preheat_pre_alert_enabled is True
    assert bridge.controller.preheat_pre_alert_c == 15


def test_set_preheat_pre_alert_clamps_delta_to_safe_range():
    bridge = RoasterBridge(ui_events=queue_module.Queue())
    asyncio.run(bridge.set_preheat_pre_alert(True, 500))
    assert bridge.controller.preheat_pre_alert_c == 50
    asyncio.run(bridge.set_preheat_pre_alert(True, 0))
    assert bridge.controller.preheat_pre_alert_c == 1
    asyncio.run(bridge.set_preheat_pre_alert(True, -20))
    assert bridge.controller.preheat_pre_alert_c == 1


def test_set_preheat_pre_alert_queues_no_roaster_commands():
    bridge = RoasterBridge(ui_events=queue_module.Queue())
    asyncio.run(bridge.set_preheat_pre_alert(False, 30))
    assert bridge.controller.command_queue.empty()


def test_pre_alert_threshold_follows_explicit_artisan_preheat_value():
    # The GUI target is 170, but Artisan sends an explicit "PREHEAT 200":
    # the pre-alert must fire at 200 - 10 = 190, not at 170 - 10 = 160.
    class _FakeClient:
        is_connected = True

        def __init__(self):
            self.writes = []

        async def write_gatt_char(self, uuid, payload, response=False):
            self.writes.append(payload)

    q = queue_module.Queue()
    bridge = RoasterBridge(ui_events=q, preheat_target_c=170)
    bridge.controller.client = _FakeClient()

    def frame(value):
        return bytearray(bytes.fromhex(f"50540000{value:04x}0000"))

    async def scenario():
        bridge.handle_artisan_command("PREHEAT 200")
        await bridge.controller.process_command(bridge.controller.command_queue.get_nowait())
        await asyncio.sleep(0.05)
        for value in (150, 160, 165, 189, 190):
            await bridge.controller._notification_handler(None, frame(value))
        bridge.controller._cancel_preheat()

    asyncio.run(scenario())
    pre = [e for e in _drain(q) if e.kind == "preheat_pre_alert"]
    assert [e.message for e in pre] == ["190"]


# --- M10-3: unexpected-disconnect cleanup (plan.md C-1) --------------------

def test_unexpected_disconnect_resets_session_and_safety_latches_and_cancels_tasks():
    async def scenario():
        q = queue_module.Queue()
        bridge = RoasterBridge(ui_events=q)
        bridge.state.session = "roasting"
        bridge._overheat_latched = True
        bridge._cooling_since = 123.0
        bridge._cooling_below_threshold_count = 2
        bridge._cooling_stop_latched = True

        async def _never_ending():
            await asyncio.sleep(10)

        bridge._temp_poll_task = asyncio.create_task(_never_ending())
        bridge._ack_watchdog_task = asyncio.create_task(_never_ending())
        bridge._artisan_lost_task = asyncio.create_task(_never_ending())

        bridge._emit(ControllerEvent(kind="disconnected", message="unexpected_disconnect"))
        await asyncio.sleep(0.05)  # let the scheduled _cancel_task coroutines run

        assert bridge.state.session == "idle"
        assert bridge._overheat_latched is False
        assert bridge._cooling_since is None
        assert bridge._cooling_below_threshold_count == 0
        assert bridge._cooling_stop_latched is False
        assert bridge._temp_poll_task is None
        assert bridge._ack_watchdog_task is None
        assert bridge._artisan_lost_task is None

    asyncio.run(scenario())


def test_clean_disconnect_event_does_not_trigger_unexpected_cleanup():
    # message == "clean_disconnect" must NOT reset session/latches -- only
    # the exact ("disconnected", "unexpected_disconnect") pair does.
    async def scenario():
        q = queue_module.Queue()
        bridge = RoasterBridge(ui_events=q)
        bridge.state.session = "roasting"
        bridge._emit(ControllerEvent(kind="disconnected", message="clean_disconnect"))
        await asyncio.sleep(0.02)
        assert bridge.state.session == "roasting"

    asyncio.run(scenario())


def test_reconnect_pending_event_does_not_trigger_cleanup_mid_retry():
    # M12 (claude.md 8.3, real-hardware incident 2026-08-27): the whole
    # point of the auto-reconnect window is that a roast in progress
    # survives a link blip -- message == "reconnect_pending" (the
    # immediate signal core/ble_controller.py's _handle_unexpected_disconnect
    # now emits while a 30s retry is in flight) must NOT reset
    # session/latches, unlike the old immediate "unexpected_disconnect".
    # Cleanup is only supposed to fire later, if/when the retry loop truly
    # gives up and emits the real "unexpected_disconnect" pair (covered by
    # test_unexpected_disconnect_resets_session_and_safety_latches_and_cancels_tasks
    # above).
    async def scenario():
        q = queue_module.Queue()
        bridge = RoasterBridge(ui_events=q)
        bridge.state.session = "roasting"
        bridge._overheat_latched = True

        async def _never_ending():
            await asyncio.sleep(10)

        bridge._temp_poll_task = asyncio.create_task(_never_ending())
        try:
            bridge._emit(ControllerEvent(kind="disconnected", message="reconnect_pending"))
            await asyncio.sleep(0.02)
            assert bridge.state.session == "roasting"
            assert bridge._overheat_latched is True
            assert bridge._temp_poll_task is not None
            assert not bridge._temp_poll_task.done()
        finally:
            bridge._temp_poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await bridge._temp_poll_task

    asyncio.run(scenario())


def test_reconnected_event_does_not_trigger_cleanup():
    # A successful reconnect (kind="reconnected") must be a pure no-op as
    # far as bridge.py's cleanup listener is concerned -- session/latches
    # were never touched during the outage, so there's nothing to restore.
    async def scenario():
        q = queue_module.Queue()
        bridge = RoasterBridge(ui_events=q)
        bridge.state.session = "roasting"
        bridge._overheat_latched = True
        bridge._emit(ControllerEvent(kind="reconnected", message="AA:BB:CC:DD:EE:FF"))
        await asyncio.sleep(0.02)
        assert bridge.state.session == "roasting"
        assert bridge._overheat_latched is True

    asyncio.run(scenario())
