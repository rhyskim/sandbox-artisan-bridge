"""Unit tests for core.ble_controller -- the parts testable without a real
Bluetooth adapter or physical roaster.

Most tests here run against RoasterController directly with `self.client`
left as None (never connected) or replaced with plain sentinels -- no
BleakClient/BleakScanner instance is ever created. Real BLE connect/scan
behavior against a physical roaster is verified separately per plan.md's
Verification section.

The connect()-success-path tests below are the one exception: they
monkeypatch ble_controller_module.BleakClient with a fake class so the
REAL connect() method runs end-to-end (including its event emission),
rather than being skipped entirely -- this gap was found via an M6
end-to-end smoke test that had mocked connect() itself instead of
BleakClient, silently bypassing the very code path it meant to check.
"""

import asyncio
import contextlib
import logging

import sandbox_bridge.core.ble_controller as ble_controller_module
from sandbox_bridge.core.ble_controller import (
    DEFAULT_DEVICE_NAME_HINTS,
    MIN_COMMAND_INTERVAL_S,
    RoasterController,
    _name_matches,
)
from sandbox_bridge.core.models import RoasterState
from sandbox_bridge.core.protocol import CONTROL_UUID, HSTOP_COMMAND


class _FakeBleakClient:
    """Stand-in for bleak.BleakClient -- no real adapter needed, but the
    real RoasterController.connect()/disconnect() code runs against it.
    """

    def __init__(self, address, disconnected_callback=None):
        self.address = address
        self.disconnected_callback = disconnected_callback
        self.is_connected = False
        self.writes = []

    async def connect(self):
        self.is_connected = True

    async def start_notify(self, uuid, callback):
        pass

    async def write_gatt_char(self, uuid, payload, response=False):
        assert uuid == CONTROL_UUID
        self.writes.append(payload)

    async def disconnect(self):
        self.is_connected = False


class _FailingFakeBleakClient(_FakeBleakClient):
    async def connect(self):
        raise RuntimeError("simulated adapter failure")


class _BluetoothOffFakeBleakClient(_FakeBleakClient):
    """Simulates bleak's real behavior when Bluetooth itself is off --
    confirmed by reading bleak 3.0.2's WinRT scanner backend, which
    raises exactly this exception for "radio not powered on".
    """

    async def connect(self):
        from bleak.exc import BleakBluetoothNotAvailableError, BleakBluetoothNotAvailableReason

        raise BleakBluetoothNotAvailableError(
            "Bluetooth radio is not powered on. Turn on Bluetooth and try again.",
            BleakBluetoothNotAvailableReason.POWERED_OFF,
        )


# --- connect() success/failure event emission -------------------------------

def test_connect_success_emits_connected_event(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)
    events = []
    controller = RoasterController(event_sink=events.append)

    connected = asyncio.run(controller.connect("AA:BB:CC:DD:EE:FF"))

    assert connected is True
    assert controller.is_connected is True
    assert events == [ble_controller_module.ControllerEvent(kind="connected", message="AA:BB:CC:DD:EE:FF")]


def test_connect_failure_emits_error_event_and_returns_false(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FailingFakeBleakClient)
    events = []
    controller = RoasterController(event_sink=events.append)

    connected = asyncio.run(controller.connect("AA:BB:CC:DD:EE:FF"))

    assert connected is False
    assert len(events) == 1
    assert events[0].kind == "error"
    assert "simulated adapter failure" in events[0].message


def test_connect_bluetooth_unavailable_emits_specific_error_code(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _BluetoothOffFakeBleakClient)
    events = []
    controller = RoasterController(event_sink=events.append)

    connected = asyncio.run(controller.connect("AA:BB:CC:DD:EE:FF"))

    assert connected is False
    assert len(events) == 1
    assert events[0].kind == "error"
    assert events[0].code == "bluetooth_unavailable"


def test_connected_controller_forwards_commands_to_real_ble_write(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)
    controller = RoasterController()

    async def scenario():
        await controller.connect("AA:BB:CC:DD:EE:FF")
        # M11 (plan.md 3-3): COTIME, not COOLING, is the real wire command.
        await controller.process_command("COTIME")

    asyncio.run(scenario())

    assert controller.client.writes == [b"COTIME"]


# --- scan name filtering ---------------------------------------------------

def test_name_matches_known_hint_case_insensitive():
    assert _name_matches("Sandbox Smart R1", DEFAULT_DEVICE_NAME_HINTS)
    assert _name_matches("sandbox-r1-1234", DEFAULT_DEVICE_NAME_HINTS)


def test_name_matches_rejects_unrelated_device():
    assert not _name_matches("Random Bluetooth Headphones", DEFAULT_DEVICE_NAME_HINTS)


def test_name_matches_rejects_missing_name():
    assert not _name_matches(None, DEFAULT_DEVICE_NAME_HINTS)
    assert not _name_matches("", DEFAULT_DEVICE_NAME_HINTS)


# --- add_command -----------------------------------------------------------

def test_add_command_exit_enqueues_hstop_and_stops_running():
    controller = RoasterController()
    controller.add_command("exit")
    assert controller.running is False
    assert controller.command_queue.get_nowait() == HSTOP_COMMAND


def test_add_command_cotime_resets_bean_temperature_and_enqueues():
    # M11 (plan.md 3-3): COTIME, not COOLING, is the real wire command
    # confirmed to start a cooling cycle (vendor-app BLE capture).
    controller = RoasterController(state=RoasterState(bt=180))
    controller.add_command("COTIME")
    assert controller.state.bt is None
    assert controller.command_queue.get_nowait() == "COTIME"


def test_add_command_preheat_enqueues_parsed_tuple():
    controller = RoasterController()
    controller.add_command("PREHEAT 200 60 5 1200")
    assert controller.command_queue.get_nowait() == ("PREHEAT", 200, 60, 5, 1200)


def test_add_command_generic_string_enqueues_as_is():
    controller = RoasterController()
    controller.add_command("HEAT 80")
    assert controller.command_queue.get_nowait() == "HEAT 80"


# --- process_command --------------------------------------------------------

def test_process_command_drops_silently_when_not_connected():
    controller = RoasterController()
    asyncio.run(controller.process_command("HEAT 80"))  # must not raise


def test_process_command_preheat_stop_clears_target():
    controller = RoasterController()
    controller.preheat_target = 200
    asyncio.run(controller.process_command("PREHEAT_STOP"))
    assert controller.preheat_target is None


def test_process_command_preheat_tuple_spawns_cancellable_task():
    async def scenario():
        controller = RoasterController()
        await controller.process_command(("PREHEAT", 200, None, None, None))
        assert controller._preheat_task is not None
        controller._preheat_task.cancel()
        try:
            await controller._preheat_task
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())


# --- notification handling --------------------------------------------------

def test_notification_handler_updates_state_on_positive_reading():
    async def scenario():
        events = []
        controller = RoasterController(event_sink=events.append)
        data = bytes.fromhex("5054000000c80000")  # PT phase, ET = 200
        await controller._notification_handler(None, bytearray(data))
        assert controller.state.et == 200
        assert any(e.kind == "temperature" for e in events)

    asyncio.run(scenario())


def test_notification_handler_ignores_zero_reading():
    async def scenario():
        controller = RoasterController(state=RoasterState(et=150))
        data = bytes.fromhex("5054000000000000")  # PT phase, value = 0
        await controller._notification_handler(None, bytearray(data))
        assert controller.state.et == 150  # unchanged -- 0 doesn't overwrite

    asyncio.run(scenario())


def test_notification_handler_ignores_unrecognized_frame():
    async def scenario():
        controller = RoasterController(state=RoasterState(et=150))
        await controller._notification_handler(None, bytearray(bytes.fromhex("ffff000000000000")))
        assert controller.state.et == 150

    asyncio.run(scenario())


# --- disconnect detection (review-board requirement 1) ----------------------

def test_unexpected_disconnect_with_no_known_address_gives_up_immediately():
    # M12: this exercises the defensive "should be unreachable in
    # practice" branch -- an unexpected disconnect firing before any
    # connect() ever ran, so there's no address to retry against. It must
    # still resolve to the same final ["error", "disconnected"] pair the
    # real (known-address) give-up path produces -- see
    # test_unexpected_disconnect_retries_then_gives_up_after_reconnect_window
    # below for the realistic, address-known scenario with the
    # reconnecting/retry events in between.
    events = []
    controller = RoasterController(event_sink=events.append)
    controller._disconnect_requested = False
    controller._handle_unexpected_disconnect(client=None)
    kinds = [e.kind for e in events]
    assert kinds == ["error", "disconnected"]
    assert events[0].code == "ble_reconnect_failed"
    assert events[1].message == "unexpected_disconnect"


def test_requested_disconnect_emits_only_clean_disconnected():
    events = []
    controller = RoasterController(event_sink=events.append)
    controller._disconnect_requested = True
    controller._handle_unexpected_disconnect(client=None)
    kinds = [e.kind for e in events]
    assert kinds == ["disconnected"]
    assert events[0].message == "clean_disconnect"


def test_event_sink_exception_does_not_propagate():
    def bad_sink(_event):
        raise RuntimeError("boom")

    controller = RoasterController(event_sink=bad_sink)
    # Must not raise even though the sink is broken.
    controller._handle_unexpected_disconnect(client=None)


# --- M9-1: 150ms minimum interval between consecutive BLE writes ------------

def test_write_enforces_minimum_interval_between_consecutive_writes():
    import time

    class _TimestampingClient(_FakeBleakClient):
        def __init__(self):
            super().__init__("AA:BB:CC:DD:EE:FF")
            self.is_connected = True
            self.timestamps = []

        async def write_gatt_char(self, uuid, payload, response=False):
            self.writes.append(payload)
            self.timestamps.append(time.monotonic())

    async def scenario():
        controller = RoasterController()
        controller.client = _TimestampingClient()
        await controller._write(b"HSTOP")
        await controller._write(b"COTIME")
        return controller.client.timestamps

    timestamps = asyncio.run(scenario())
    assert len(timestamps) == 2
    assert timestamps[1] - timestamps[0] >= MIN_COMMAND_INTERVAL_S - 0.02


def test_write_does_not_delay_the_first_write():
    # Regression guard: a controller that has never written before must
    # not pay the 150ms tax on its very first command.
    import time

    async def scenario():
        controller = RoasterController()
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        start = time.monotonic()
        await controller._write(b"HSTOP")
        return time.monotonic() - start

    elapsed = asyncio.run(scenario())
    assert elapsed < MIN_COMMAND_INTERVAL_S / 2


# --- M9-3: session state tracking --------------------------------------------

def test_note_command_updates_session_for_known_tokens():
    controller = RoasterController()
    controller.state.note_command("HPSTART 1200 200")
    assert controller.state.session == "preheating"
    controller.state.note_command("HSTART")
    assert controller.state.session == "roasting"
    # M11 (plan.md 3-3): COTIME, not COOLING, is the real wire command.
    controller.state.note_command("COTIME")
    assert controller.state.session == "cooling"
    controller.state.note_command("HSTOP")
    assert controller.state.session == "idle"


def test_note_command_ignores_non_session_tokens():
    controller = RoasterController(state=RoasterState(session="roasting"))
    controller.state.note_command("HEAT 80")
    assert controller.state.session == "roasting"  # unchanged


def test_process_command_updates_session_for_hstart():
    async def scenario():
        controller = RoasterController()
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        await controller.process_command("HSTART")
        assert controller.state.session == "roasting"

    asyncio.run(scenario())


def test_preheat_sets_session_to_preheating():
    async def scenario():
        controller = RoasterController()
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        task = asyncio.create_task(controller._run_preheat(200, timeout=5))
        await asyncio.sleep(0.05)
        assert controller.state.session == "preheating"
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())


def test_notification_handler_updates_session_from_phase():
    async def scenario():
        controller = RoasterController()
        await controller._notification_handler(None, bytearray(bytes.fromhex("5054000000c80000")))  # PT
        assert controller.state.session == "preheating"
        await controller._notification_handler(None, bytearray(bytes.fromhex("4354000000c80000")))  # CT
        assert controller.state.session == "roasting"
        await controller._notification_handler(None, bytearray(bytes.fromhex("434c000000c80000")))  # CL
        assert controller.state.session == "cooling"

    asyncio.run(scenario())


def test_notification_handler_ht_frame_does_not_change_session():
    async def scenario():
        controller = RoasterController(state=RoasterState(session="roasting"))
        await controller._notification_handler(None, bytearray(bytes.fromhex("485400c800000000")))  # HT
        assert controller.state.session == "roasting"  # unchanged -- HT is a poll reply, not a session frame

    asyncio.run(scenario())


# --- M9-3: HPTEMP auto-poll task ---------------------------------------------

async def _run_poll_loop_briefly(controller: RoasterController, duration: float) -> None:
    task = asyncio.create_task(controller.temperature_poll_loop())
    await asyncio.sleep(duration)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


def test_temperature_poll_loop_sends_hptemp_when_no_recent_frame():
    async def scenario():
        controller = RoasterController(poll_interval=0.03, poll_stale_threshold=0.05)
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        await _run_poll_loop_briefly(controller, 0.1)
        return controller.command_queue.get_nowait()

    assert asyncio.run(scenario()) == "HPTEMP"


def test_temperature_poll_loop_stays_quiet_while_frames_streaming():
    async def scenario():
        controller = RoasterController(poll_interval=0.03, poll_stale_threshold=0.3)
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        # A frame "just arrived" before the loop's first check -- session
        # is actively streaming, so polling must stay quiet.
        await controller._notification_handler(None, bytearray(bytes.fromhex("4354000000c80000")))
        task = asyncio.create_task(controller.temperature_poll_loop())
        for _ in range(4):
            await asyncio.sleep(0.03)
            await controller._notification_handler(None, bytearray(bytes.fromhex("4354000000c80000")))
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return controller.command_queue.empty()

    assert asyncio.run(scenario()) is True


def test_temperature_poll_loop_does_not_send_when_not_connected():
    async def scenario():
        controller = RoasterController(poll_interval=0.02, poll_stale_threshold=0.02)
        # controller.client stays None -> is_connected is False.
        await _run_poll_loop_briefly(controller, 0.08)
        return controller.command_queue.empty()

    assert asyncio.run(scenario()) is True


# --- M10-1: preheat lifecycle events (target reached / timeout) ------------

def test_preheat_emits_target_reached_event_before_soak_starts():
    async def scenario():
        events = []
        controller = RoasterController(event_sink=events.append)
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        task = asyncio.create_task(controller._run_preheat(200, timeout=5, soak_duration=60))
        await asyncio.sleep(0.05)
        # M-preheat-false-positive (2026-09-01): the "reached" notification
        # is now gated on ET having genuinely been below target at some
        # point this cycle -- a below-target PT frame (ET=150=0x96) first,
        # then the at-target one (ET=200=0xc8), matching a real ramp-up.
        await controller._notification_handler(None, bytearray(bytes.fromhex("5054000000960000")))
        await controller._notification_handler(None, bytearray(bytes.fromhex("5054000000c80000")))
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return events

    events = asyncio.run(scenario())
    reached = [e for e in events if e.kind == "preheat_target_reached"]
    assert len(reached) == 1
    assert reached[0].message == "200"


def test_preheat_timeout_emits_error_event_with_preheat_timeout_code():
    async def scenario():
        events = []
        controller = RoasterController(event_sink=events.append)
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        result = await controller._run_preheat(200, timeout=0.05)
        return result, events

    result, events = asyncio.run(scenario())
    assert result is False
    timeout_events = [e for e in events if e.kind == "error" and e.code == "preheat_timeout"]
    assert len(timeout_events) == 1
    assert timeout_events[0].message == "200"


def test_preheat_target_reached_not_emitted_on_timeout():
    async def scenario():
        events = []
        controller = RoasterController(event_sink=events.append)
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        await controller._run_preheat(200, timeout=0.05)
        return events

    events = asyncio.run(scenario())
    assert not any(e.kind == "preheat_target_reached" for e in events)


def test_preheat_reached_notification_suppressed_when_starting_above_target():
    """M-preheat-false-positive (2026-09-01, claude.md 12.5, plan.md F):
    a new preheat cycle starting from leftover heat that never dips below
    target must still soak/complete normally (this is the exact bug
    Antigravity's plan review caught -- soak-entry must stay unconditional
    on et >= target, only the *notification* is gated) but must NOT emit a
    misleading "target reached!" the instant it starts.
    """

    async def scenario():
        events = []
        controller = RoasterController(event_sink=events.append)
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        # A short, real sleep(1)-driven soak loop (see _run_preheat) would
        # make this test slow -- shrink it via monkeypatched asyncio.sleep
        # is overkill here; soak_duration=0 with the loop's own
        # `time.time() - soak_start >= soak_duration` check makes the very
        # first 1s tick already satisfy the hold, keeping this test fast
        # without needing to fake the clock.
        task = asyncio.create_task(
            controller._run_preheat(200, timeout=5, tolerance=5, soak_duration=0)
        )
        await asyncio.sleep(0.05)
        # Simulate residual heat: ET is already at/above target (but still
        # within the +-5 soak tolerance, so the soak loop's first 1s tick
        # completes it) the very first time a frame arrives this cycle --
        # never below target once.
        await controller._notification_handler(None, bytearray(bytes.fromhex("5054000000ca0000")))  # ET=202
        result = await asyncio.wait_for(task, timeout=3)  # must not hang for the full 5s timeout
        return result, events

    result, events = asyncio.run(scenario())
    assert result is True  # soak still completed normally
    assert not any(e.kind == "preheat_target_reached" for e in events)


# --- M10-1/C-2: soak-retry write guard when disconnected -------------------

def test_preheat_soak_retry_aborts_without_writing_when_disconnected():
    async def scenario():
        controller = RoasterController()
        client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        client.is_connected = True
        controller.client = client
        task = asyncio.create_task(
            controller._run_preheat(200, timeout=5, tolerance=5, soak_duration=60)
        )
        await asyncio.sleep(0.05)
        # ET reaches target -- preheat_done is set, soak loop begins.
        await controller._notification_handler(None, bytearray(bytes.fromhex("5054000000c80000")))
        # Corrupt state before the soak loop's first 1s check wakes up:
        # ET drops far below target (forces the "too low, retry" branch)
        # and the BLE link is gone.
        controller.state.et = 100
        client.is_connected = False
        result = await asyncio.wait_for(task, timeout=3)
        return result, client.writes

    result, writes = asyncio.run(scenario())
    assert result is False
    # Only the initial HPSTART write happened -- no retry write was
    # attempted against the dead connection.
    assert len(writes) == 1


# --- M10-1/C-2: preheat task exception logging -----------------------------

def test_process_command_logs_preheat_task_exception(monkeypatch, caplog):
    async def scenario():
        controller = RoasterController()

        async def failing_run_preheat(target_temp, **kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(controller, "_run_preheat", failing_run_preheat)
        await controller.process_command(("PREHEAT", 200, None, None, None))
        await asyncio.sleep(0.05)  # let the done-callback fire

    with caplog.at_level(logging.ERROR):
        asyncio.run(scenario())

    assert any("Preheat task raised an unhandled exception" in r.message for r in caplog.records)


def test_process_command_preheat_cancellation_is_not_logged_as_an_error(caplog):
    async def scenario():
        controller = RoasterController()
        await controller.process_command(("PREHEAT", 200, None, None, None))
        controller._preheat_task.cancel()
        try:
            await controller._preheat_task
        except asyncio.CancelledError:
            pass
        await asyncio.sleep(0.02)

    with caplog.at_level(logging.ERROR):
        asyncio.run(scenario())

    assert not any("Preheat task raised an unhandled exception" in r.message for r in caplog.records)


# --- M10-4: diagnostic logging -----------------------------------------------

def test_process_command_logs_hptemp_at_debug_not_info():
    async def scenario():
        controller = RoasterController()
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        await controller.process_command("HPTEMP")

    logger = logging.getLogger("sandbox_bridge.core.ble_controller")
    with capture_records(logger, logging.DEBUG) as records:
        asyncio.run(scenario())

    assert any(r.levelno == logging.DEBUG and "HPTEMP" in r.getMessage() for r in records)
    assert not any(r.levelno == logging.INFO and "BLE command" in r.getMessage() for r in records)


def test_process_command_logs_generic_command_at_info():
    async def scenario():
        controller = RoasterController()
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        await controller.process_command("HEAT 80")

    logger = logging.getLogger("sandbox_bridge.core.ble_controller")
    with capture_records(logger, logging.DEBUG) as records:
        asyncio.run(scenario())

    assert any(
        r.levelno == logging.INFO and "BLE command" in r.getMessage() and "HEAT 80" in r.getMessage()
        for r in records
    )


def test_temperature_poll_loop_logs_periodic_status_summary():
    async def scenario():
        controller = RoasterController(poll_interval=0.005, poll_stale_threshold=1.0)
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        task = asyncio.create_task(controller.temperature_poll_loop())
        # 15 iterations at 0.005s apiece is ~0.075s of pure sleep time --
        # sleep for comfortably longer to absorb scheduler/CI overhead
        # rather than chase the exact iteration count.
        await asyncio.sleep(1.0)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    logger = logging.getLogger("sandbox_bridge.core.ble_controller")
    with capture_records(logger, logging.INFO) as records:
        asyncio.run(scenario())

    assert any("status: session=" in r.getMessage() for r in records)


@contextlib.contextmanager
def capture_records(logger_obj, level):
    """Minimal handler-based log capture -- used instead of pytest's
    `caplog` fixture for the two logging tests above that need to assert
    on a specific *named* logger's records independent of the module's
    other tests' logging config (caplog is used directly, via
    `caplog.at_level`, everywhere else in this file).
    """
    records = []

    class _ListHandler(logging.Handler):
        def emit(self, record):
            records.append(record)

    handler = _ListHandler()
    handler.setLevel(level)
    previous_level = logger_obj.level
    logger_obj.addHandler(handler)
    logger_obj.setLevel(level)
    try:
        yield records
    finally:
        logger_obj.removeHandler(handler)
        logger_obj.setLevel(previous_level)


# --- M10-3: unexpected disconnect still emits both events (regression) -----

def test_unexpected_disconnect_still_emits_error_then_disconnected_events():
    # Unchanged M9 behavior -- core/bridge.py's cleanup hook is purely
    # additive on the RoasterBridge side. This is the no-known-address
    # defensive branch (see test_unexpected_disconnect_with_no_known_address_
    # gives_up_immediately's docstring) -- its final event pair must still
    # match what a real (address-known) give-up produces.
    events = []
    controller = RoasterController(event_sink=events.append)
    controller._disconnect_requested = False
    controller._handle_unexpected_disconnect(client=None)
    kinds = [e.kind for e in events]
    assert kinds == ["error", "disconnected"]
    assert events[1].message == "unexpected_disconnect"


# --- M12: automatic BLE reconnect (claude.md 8.3, real-hardware incident
# 2026-08-27 -- vendor app: "블루투스 연결이 끊어져도 30초 동안 재접속을
# 시도하며, 연결이 복구되면 로스팅이 정상적으로 이어집니다.") --------------

def test_unexpected_disconnect_with_known_address_announces_retry_and_schedules_loop(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)
    events = []
    controller = RoasterController(event_sink=events.append, reconnect_window=30.0)

    async def scenario():
        await controller.connect("AA:BB:CC:DD:EE:FF")
        events.clear()
        controller._handle_unexpected_disconnect(client=controller.client)
        # Don't let the scheduled retry loop actually run in this test --
        # only the synchronous announcement matters here.
        controller._reconnect_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await controller._reconnect_task

    asyncio.run(scenario())

    kinds = [e.kind for e in events]
    assert kinds == ["error", "disconnected"]
    assert events[0].code == "ble_reconnecting"
    assert events[0].message == "30"
    assert events[1].message == "reconnect_pending"


def test_reconnect_loop_succeeds_after_failures_emits_reconnected(monkeypatch):
    attempts = {"count": 0}

    class _FlakyThenOkClient(_FakeBleakClient):
        async def connect(self):
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise RuntimeError("still down")
            self.is_connected = True

    # The *initial* connect must actually succeed first (an unexpected
    # disconnect can't fire before a real connection ever existed) -- only
    # swap in the flaky client for the retry phase that follows.
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)
    events = []
    controller = RoasterController(
        event_sink=events.append,
        reconnect_window=5.0,
        reconnect_retry_interval=0.01,
    )

    async def scenario():
        await controller.connect("AA:BB:CC:DD:EE:FF")
        monkeypatch.setattr(ble_controller_module, "BleakClient", _FlakyThenOkClient)
        events.clear()
        controller._handle_unexpected_disconnect(client=controller.client)
        await controller._reconnect_task

    asyncio.run(scenario())

    assert attempts["count"] == 3
    kinds = [e.kind for e in events]
    # Only ONE "error" (the initial "reconnecting" announcement) -- the two
    # failed attempts in between must NOT spam a raw-exception error event
    # each (that's exactly what `connect(..., quiet=True)` in the loop
    # prevents), and no "unexpected_disconnect" ever fires since recovery
    # succeeded within the window.
    assert kinds == ["error", "disconnected", "connected", "reconnected"]
    assert kinds.count("error") == 1
    assert "unexpected_disconnect" not in [e.message for e in events]
    assert controller.is_connected is True


def test_reconnect_loop_exhausts_window_and_gives_up(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)
    events = []
    controller = RoasterController(
        event_sink=events.append,
        reconnect_window=0.05,
        reconnect_retry_interval=0.01,
    )

    async def scenario():
        await controller.connect("AA:BB:CC:DD:EE:FF")
        monkeypatch.setattr(ble_controller_module, "BleakClient", _FailingFakeBleakClient)
        events.clear()
        controller._handle_unexpected_disconnect(client=controller.client)
        await controller._reconnect_task

    asyncio.run(scenario())

    kinds = [e.kind for e in events]
    # First "error" is the "reconnecting" announcement; every failed retry
    # attempt in between is silent (quiet=True); the final pair is the
    # genuine give-up this whole feature exists to eventually still reach.
    assert kinds[0] == "error"
    assert events[0].code == "ble_reconnecting"
    assert kinds[-2:] == ["error", "disconnected"]
    assert events[-2].code == "ble_reconnect_failed"
    assert events[-1].message == "unexpected_disconnect"
    assert kinds.count("error") == 2
    assert controller.is_connected is False


def test_disconnect_cancels_in_flight_reconnect_loop(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)
    events = []
    controller = RoasterController(
        event_sink=events.append,
        reconnect_window=10.0,
        reconnect_retry_interval=0.01,
    )

    async def scenario():
        await controller.connect("AA:BB:CC:DD:EE:FF")
        monkeypatch.setattr(ble_controller_module, "BleakClient", _FailingFakeBleakClient)
        events.clear()
        controller._handle_unexpected_disconnect(client=controller.client)
        await asyncio.sleep(0.03)  # let a retry attempt or two happen
        await controller.disconnect()
        # Give any not-yet-cancelled continuation a chance to run so a
        # bug here would show up as a spurious late event.
        await asyncio.sleep(0.05)

    asyncio.run(scenario())

    # A user-requested disconnect mid-retry must abandon the loop quietly
    # -- no belated "gave up" give-up event after the user already asked
    # to stop.
    assert "unexpected_disconnect" not in [e.message for e in events]
    assert controller._reconnect_task.cancelled() or controller._reconnect_task.done()


def test_duplicate_unexpected_disconnect_signal_does_not_start_second_loop(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)
    events = []
    controller = RoasterController(
        event_sink=events.append,
        reconnect_window=10.0,
        reconnect_retry_interval=0.01,
    )

    async def scenario():
        await controller.connect("AA:BB:CC:DD:EE:FF")
        monkeypatch.setattr(ble_controller_module, "BleakClient", _FailingFakeBleakClient)
        controller._handle_unexpected_disconnect(client=controller.client)
        first_task = controller._reconnect_task
        controller._handle_unexpected_disconnect(client=controller.client)
        assert controller._reconnect_task is first_task
        first_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await first_task

    asyncio.run(scenario())


# --- M-ack-detection (2026-09-01, plan.md C): HEAT/DRAW/DRUM ack tracking --

async def _run_ack_watchdog_briefly(controller: RoasterController, duration: float) -> None:
    task = asyncio.create_task(controller.ack_watchdog_loop())
    await asyncio.sleep(duration)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


def test_write_returns_true_on_success_and_false_on_failure():
    async def scenario():
        controller = RoasterController()
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        ok = await controller._write(b"HEAT" + bytes([50]))

        class _RaisingClient(_FakeBleakClient):
            async def write_gatt_char(self, uuid, payload, response=False):
                raise RuntimeError("simulated write failure")

        controller.client = _RaisingClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        not_ok = await controller._write(b"HEAT" + bytes([50]))
        return ok, not_ok

    ok, not_ok = asyncio.run(scenario())
    assert ok is True
    assert not_ok is False


def test_process_command_tracks_pending_ack_only_for_actuator_tokens():
    async def scenario():
        controller = RoasterController()
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        await controller.process_command("HEAT 50")
        after_heat = dict(controller._pending_ack)
        await controller.process_command("HSTART")  # not an actuator command
        await controller.process_command("LIGHT ON")  # not an actuator command
        after_others = dict(controller._pending_ack)
        return after_heat, after_others

    after_heat, after_others = asyncio.run(scenario())
    assert set(after_heat) == {"HEAT"}
    assert set(after_others) == {"HEAT"}  # unchanged -- HSTART/LIGHT never tracked


def test_matching_ack_frame_clears_the_pending_entry():
    async def scenario():
        controller = RoasterController()
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        await controller.process_command("DRAW 40")
        assert "DRAW" in controller._pending_ack
        await controller._notification_handler(None, bytearray(b"XBOK"))  # DRAW's ack
        return controller._pending_ack

    pending = asyncio.run(scenario())
    assert pending == {}


def test_ack_watchdog_does_not_warn_below_debounce_count():
    async def scenario():
        events = []
        controller = RoasterController(event_sink=events.append, ack_timeout=0.02)
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        await controller.process_command("HEAT 50")  # never acked -- 1 miss
        await asyncio.sleep(0.03)  # let it actually go stale before the watchdog's first check
        await _run_ack_watchdog_briefly(controller, 0.02)
        return events, controller._ack_warning_latched, controller._consecutive_ack_misses

    events, latched, misses = asyncio.run(scenario())
    assert misses == 1  # below the default debounce count (3)
    assert latched is False
    assert not any(e.code == "ble_command_unacknowledged" for e in events)


def test_ack_watchdog_warns_exactly_once_after_debounce_count_consecutive_misses():
    async def scenario():
        events = []
        controller = RoasterController(
            event_sink=events.append, ack_timeout=0.02, ack_miss_debounce_count=3
        )
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True
        # Three distinct tokens -- _pending_ack is keyed by token, so
        # sending "HEAT" three times in a row would just overwrite the
        # same entry instead of accumulating three misses.
        for command in ("HEAT 50", "DRAW 40", "DRUM 60"):
            await controller.process_command(command)
        await asyncio.sleep(0.03)  # let all three go stale before the watchdog's first check
        await _run_ack_watchdog_briefly(controller, 0.02)
        return events, controller._ack_warning_latched, controller._consecutive_ack_misses

    events, latched, misses = asyncio.run(scenario())
    assert latched is True
    assert misses == 3
    warnings = [e for e in events if e.kind == "error" and e.code == "ble_command_unacknowledged"]
    assert len(warnings) == 1  # latched -- not one per subsequent watchdog tick


def test_ack_watchdog_miss_streak_resets_on_any_successful_ack():
    async def scenario():
        events = []
        controller = RoasterController(
            event_sink=events.append, ack_timeout=0.02, ack_miss_debounce_count=3
        )
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True

        await controller.process_command("HEAT 50")
        await asyncio.sleep(0.03)
        await _run_ack_watchdog_briefly(controller, 0.02)  # 1st miss counted
        assert controller._consecutive_ack_misses == 1

        await controller.process_command("DRAW 40")
        await controller._notification_handler(None, bytearray(b"XBOK"))  # acked -- resets streak
        assert controller._consecutive_ack_misses == 0

        await controller.process_command("HEAT 60")
        await asyncio.sleep(0.03)
        await _run_ack_watchdog_briefly(controller, 0.02)  # only the 2nd miss since the reset
        return events, controller._consecutive_ack_misses

    events, misses = asyncio.run(scenario())
    assert misses == 1  # not 2 -- the ack in between reset the streak
    assert not any(e.code == "ble_command_unacknowledged" for e in events)


def test_ack_recovered_event_emitted_exactly_once_after_a_latched_warning():
    async def scenario():
        events = []
        controller = RoasterController(
            event_sink=events.append, ack_timeout=0.02, ack_miss_debounce_count=1
        )
        controller.client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
        controller.client.is_connected = True

        await controller.process_command("HEAT 50")
        await asyncio.sleep(0.03)  # let it go stale before the watchdog's first check
        await _run_ack_watchdog_briefly(controller, 0.02)  # 1 miss latches the warning
        assert controller._ack_warning_latched is True

        await controller.process_command("HEAT 60")
        await controller._notification_handler(None, bytearray(b"XAOK"))  # recovers
        await controller._notification_handler(None, bytearray(b"XAOK"))  # a 2nd ack, no 2nd event
        return events, controller._ack_warning_latched

    events, latched = asyncio.run(scenario())
    assert latched is False
    recovered = [e for e in events if e.kind == "ack_recovered"]
    assert len(recovered) == 1


def test_connect_success_resets_ack_tracking_state(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)

    async def scenario():
        controller = RoasterController(ack_timeout=0.02, ack_miss_debounce_count=1)
        await controller.connect("AA:BB:CC:DD:EE:FF")
        await controller.process_command("HEAT 50")
        await asyncio.sleep(0.03)
        await _run_ack_watchdog_briefly(controller, 0.02)
        assert controller._ack_warning_latched is True  # sanity: it did latch

        await controller.connect("AA:BB:CC:DD:EE:FF")  # a fresh connect
        return controller._pending_ack, controller._consecutive_ack_misses, controller._ack_warning_latched

    pending, misses, latched = asyncio.run(scenario())
    assert pending == {}
    assert misses == 0
    assert latched is False


def test_disconnect_resets_ack_tracking_state(monkeypatch):
    monkeypatch.setattr(ble_controller_module, "BleakClient", _FakeBleakClient)

    async def scenario():
        controller = RoasterController(ack_timeout=0.02, ack_miss_debounce_count=1)
        await controller.connect("AA:BB:CC:DD:EE:FF")
        await controller.process_command("HEAT 50")
        await asyncio.sleep(0.03)
        await _run_ack_watchdog_briefly(controller, 0.02)
        assert controller._ack_warning_latched is True

        await controller.disconnect()
        return controller._pending_ack, controller._consecutive_ack_misses, controller._ack_warning_latched

    pending, misses, latched = asyncio.run(scenario())
    assert pending == {}
    assert misses == 0
    assert latched is False


# --- HSTART (CHARGE) must end the preheat soak -------------------------------
# docs/bugs/2026-12-04-charge-during-preheat-hold.md: the soak loop outlived
# HSTART and, seeing the ET frozen at its charge-time value (CT frames only
# carry BT), kept re-sending HPSTART -- pulling the roaster back into preheat.

_HPSTART = b"HPSTART"
_HSTART = b"HSTART"


def _frame(prefix: str, value: int) -> bytearray:
    """A temperature notification: PT (ET) = "5054", CT (BT) = "4354"."""
    return bytearray(bytes.fromhex(f"{prefix}0000{value:04x}0000"))


def _connected_controller(**kwargs):
    events = []
    controller = RoasterController(event_sink=events.append, **kwargs)
    client = _FakeBleakClient("AA:BB:CC:DD:EE:FF")
    client.is_connected = True
    controller.client = client
    return controller, client, events


def _writes_after_hstart(writes):
    return writes[writes.index(_HSTART) + 1 :]


async def _start_soak(controller, reached: int = 206, then: int = 198):
    """Preheat to 205, reach it, then let ET read `then` -- soak still running."""
    await controller.process_command(("PREHEAT", 205, None, None, None))
    await asyncio.sleep(0.05)
    await controller._notification_handler(None, _frame("5054", reached))
    await asyncio.sleep(0.05)
    await controller._notification_handler(None, _frame("5054", then))


def test_hstart_during_soak_with_low_et_does_not_restart_preheat():
    async def scenario():
        controller, client, _ = _connected_controller()
        await _start_soak(controller)
        await controller.process_command("HSTART")
        await controller._notification_handler(None, _frame("4354", 159))
        await asyncio.sleep(2.5)  # two soak-loop ticks
        task_done = controller._preheat_task.done()
        session = controller.state.session
        controller._cancel_preheat()
        return client.writes, task_done, session

    writes, task_done, session = asyncio.run(scenario())
    assert not any(w.startswith(_HPSTART) for w in _writes_after_hstart(writes))
    assert session == "roasting"
    assert task_done


def test_hstart_before_target_reached_cancels_preheat_without_timeout_error():
    async def scenario():
        controller, client, events = _connected_controller()
        await controller.process_command(("PREHEAT", 205, None, None, 1))
        await asyncio.sleep(0.05)
        await controller.process_command("HSTART")
        await asyncio.sleep(1.3)  # past the 1s preheat timeout
        return client.writes, events

    writes, events = asyncio.run(scenario())
    assert _writes_after_hstart(writes) == []
    assert not any(e.code == "preheat_timeout" for e in events)


def test_hstart_ends_preheat_task_even_when_et_is_on_target():
    async def scenario():
        controller, client, _ = _connected_controller()
        await _start_soak(controller, then=205)
        await controller.process_command("HSTART")
        await asyncio.sleep(0.05)
        task_done = controller._preheat_task.done()
        controller._cancel_preheat()
        return client.writes, task_done, controller.preheat_target

    writes, task_done, target = asyncio.run(scenario())
    assert task_done
    assert target is None
    assert _writes_after_hstart(writes) == []


def test_soak_still_restarts_preheat_when_not_charged():
    async def scenario():
        controller, client, _ = _connected_controller()
        await _start_soak(controller)
        await asyncio.sleep(1.2)
        controller._cancel_preheat()
        return client.writes

    writes = asyncio.run(scenario())
    assert sum(w.startswith(_HPSTART) for w in writes) >= 2


def test_next_batch_can_preheat_after_charge_cancelled_the_previous_one():
    async def scenario():
        controller, client, _ = _connected_controller()
        await _start_soak(controller)
        await controller.process_command("HSTART")
        await controller.process_command(("PREHEAT", 205, None, None, None))
        await asyncio.sleep(MIN_COMMAND_INTERVAL_S + 0.25)  # writes are spaced
        running = not controller._preheat_task.done()
        session = controller.state.session
        controller._cancel_preheat()
        return client.writes, running, session

    writes, running, session = asyncio.run(scenario())
    assert running
    assert session == "preheating"
    assert writes[-1].startswith(_HPSTART)


def test_hstart_while_disconnected_still_cancels_preheat():
    async def scenario():
        controller, client, _ = _connected_controller()
        await _start_soak(controller)
        client.is_connected = False
        await controller.process_command("HSTART")
        client.is_connected = True  # link comes back before the next soak tick
        before = len(client.writes)
        await asyncio.sleep(1.3)
        controller._cancel_preheat()
        return client.writes[before:]

    assert asyncio.run(scenario()) == []


def test_queued_preheat_then_charge_stays_in_roasting_session():
    async def scenario():
        controller, client, _ = _connected_controller()
        processor = asyncio.create_task(controller.command_processor())
        controller.add_command("PREHEAT 205")
        await asyncio.sleep(0.3)
        await controller._notification_handler(None, _frame("5054", 206))
        await asyncio.sleep(0.05)
        await controller._notification_handler(None, _frame("5054", 198))
        controller.add_command("HSTART")
        await asyncio.sleep(2.5)
        controller.running = False
        await processor
        controller._cancel_preheat()
        return client.writes, controller.state.session

    writes, session = asyncio.run(scenario())
    assert not any(w.startswith(_HPSTART) for w in _writes_after_hstart(writes))
    assert session == "roasting"


# --- preheat/roast lifecycle events for the UI's preheat notice ---------------
# The "preheat target reached" notice used to stay on screen for the whole
# roast: nothing told the UI that CHARGE (HSTART) had happened, or that a new
# preheat had started. These two events are that signal.


def _kinds(events):
    return [e.kind for e in events]


def test_hstart_emits_roast_started_event():
    async def scenario():
        controller, _client, events = _connected_controller()
        await controller.process_command("HSTART")
        return events

    events = asyncio.run(scenario())
    assert _kinds(events).count("roast_started") == 1


def test_hstart_during_soak_emits_roast_started_after_target_reached():
    async def scenario():
        controller, _client, events = _connected_controller()
        await controller.process_command(("PREHEAT", 205, None, None, None))
        await asyncio.sleep(0.05)
        await controller._notification_handler(None, _frame("5054", 150))
        await controller._notification_handler(None, _frame("5054", 206))
        await asyncio.sleep(0.05)
        await controller.process_command("HSTART")
        controller._cancel_preheat()
        return events

    kinds = _kinds(asyncio.run(scenario()))
    assert "preheat_target_reached" in kinds
    assert kinds.index("roast_started") > kinds.index("preheat_target_reached")


def test_hstart_while_disconnected_still_emits_roast_started():
    # The preheat is cancelled either way (see
    # test_hstart_while_disconnected_still_cancels_preheat), so the UI's
    # preheat notice is stale either way too.
    async def scenario():
        controller, client, events = _connected_controller()
        client.is_connected = False
        await controller.process_command("HSTART")
        return events

    assert _kinds(asyncio.run(scenario())).count("roast_started") == 1


def test_non_hstart_commands_do_not_emit_roast_started():
    async def scenario():
        controller, _client, events = _connected_controller()
        await controller.process_command("HEAT 50")
        await controller.process_command("HSTOP")
        await controller.process_command("HPTEMP")
        return events

    assert "roast_started" not in _kinds(asyncio.run(scenario()))


def test_preheat_stop_emits_preheat_ended_but_a_completed_soak_does_not():
    # A normally completed preheat keeps its "target reached -- press CHARGE"
    # notice (no preheat_ended); stopping the preheat afterwards ends it.
    async def scenario():
        controller, _client, events = _connected_controller()
        await controller.process_command(("PREHEAT", 205, None, None, None))
        await asyncio.sleep(0.05)
        await controller._notification_handler(None, _frame("5054", 150))
        await controller._notification_handler(None, _frame("5054", 206))
        await asyncio.sleep(0.05)
        before_stop = list(_kinds(events))
        await controller.process_command("PREHEAT_STOP")
        return before_stop, _kinds(events)

    before_stop, after_stop = asyncio.run(scenario())
    assert "preheat_target_reached" in before_stop
    assert "preheat_ended" not in before_stop
    assert after_stop.count("preheat_ended") == 1


def test_preheat_timeout_emits_preheat_ended():
    async def scenario():
        controller, _client, events = _connected_controller()
        result = await controller._run_preheat(200, timeout=0.05)
        return result, events

    result, events = asyncio.run(scenario())
    kinds = _kinds(events)
    assert result is False
    assert "preheat_ended" in kinds
    assert any(e.kind == "error" and e.code == "preheat_timeout" for e in events)


def test_preheat_ended_is_notification_only_no_ble_write():
    async def scenario():
        controller, client, events = _connected_controller()
        await controller.process_command(("PREHEAT", 205, None, None, None))
        await asyncio.sleep(0.05)
        writes_before = len(client.writes)
        controller._cancel_preheat()
        await asyncio.sleep(0.05)
        return len(client.writes) - writes_before, _kinds(events)

    new_writes, kinds = asyncio.run(scenario())
    assert new_writes == 0
    assert kinds.count("preheat_ended") == 1


def test_no_preheat_means_no_preheat_ended_event():
    async def scenario():
        controller, _client, events = _connected_controller()
        controller._cancel_preheat()
        await controller.process_command("HSTOP")
        return events

    assert "preheat_ended" not in _kinds(asyncio.run(scenario()))


def test_preheat_emits_preheat_started_with_target_before_anything_else():
    async def scenario():
        controller, client, events = _connected_controller()
        await controller.process_command(("PREHEAT", 205, None, None, None))
        await asyncio.sleep(0.05)
        controller._cancel_preheat()
        return events, client.writes

    events, writes = asyncio.run(scenario())
    started = [e for e in events if e.kind == "preheat_started"]
    assert len(started) == 1
    assert started[0].message == "205"
    assert events[0].kind == "preheat_started"
    assert writes and writes[0].startswith(_HPSTART)


def test_each_new_preheat_emits_its_own_preheat_started():
    async def scenario():
        controller, _client, events = _connected_controller()
        await _start_soak(controller)
        await controller.process_command("HSTART")
        await controller.process_command(("PREHEAT", 210, None, None, None))
        await asyncio.sleep(MIN_COMMAND_INTERVAL_S + 0.1)
        controller._cancel_preheat()
        return events

    started = [e for e in asyncio.run(scenario()) if e.kind == "preheat_started"]
    assert [e.message for e in started] == ["205", "210"]


# --- preheat pre-alert: "N degrees before target" notice ----------------------
# Fires once per preheat when ET first reaches (target - N), and only if ET
# was seen below that threshold earlier in the same preheat -- the same
# leftover-heat guard as the "target reached" notice.


def _pre_alerts(events):
    return [e for e in events if e.kind == "preheat_pre_alert"]


async def _preheat_with_frames(controller, target, et_values, *, settle=0.05):
    await controller.process_command(("PREHEAT", target, None, None, None))
    await asyncio.sleep(settle)
    for value in et_values:
        await controller._notification_handler(None, _frame("5054", value))


def test_pre_alert_defaults_to_enabled_with_10_degrees():
    controller = RoasterController()
    assert controller.preheat_pre_alert_enabled is True
    assert controller.preheat_pre_alert_c == 10


def test_pre_alert_fires_once_at_threshold_before_target_reached():
    async def scenario():
        controller, _client, events = _connected_controller()
        await _preheat_with_frames(controller, 200, [150, 185, 189, 190, 192, 195, 200])
        await asyncio.sleep(0.05)
        controller._cancel_preheat()
        return events

    events = asyncio.run(scenario())
    pre = _pre_alerts(events)
    assert len(pre) == 1
    assert pre[0].message == "190"
    kinds = _kinds(events)
    assert kinds.index("preheat_pre_alert") < kinds.index("preheat_target_reached")


def test_pre_alert_does_not_fire_when_preheat_starts_above_threshold():
    async def scenario():
        controller, _client, events = _connected_controller()
        await _preheat_with_frames(controller, 200, [195, 197, 199, 200])
        await asyncio.sleep(0.05)
        controller._cancel_preheat()
        return events

    events = asyncio.run(scenario())
    assert _pre_alerts(events) == []
    assert "preheat_target_reached" in _kinds(events)  # unaffected


def test_pre_alert_does_not_fire_when_disabled():
    async def scenario():
        controller, _client, events = _connected_controller()
        controller.preheat_pre_alert_enabled = False
        await _preheat_with_frames(controller, 200, [150, 190, 195])
        controller._cancel_preheat()
        return events

    assert _pre_alerts(asyncio.run(scenario())) == []


def test_pre_alert_constructor_arguments_are_applied():
    controller = RoasterController(preheat_pre_alert_enabled=False, preheat_pre_alert_c=25)
    assert controller.preheat_pre_alert_enabled is False
    assert controller.preheat_pre_alert_c == 25


def test_pre_alert_uses_configured_delta():
    async def scenario():
        controller, _client, events = _connected_controller()
        controller.preheat_pre_alert_c = 30
        await _preheat_with_frames(controller, 200, [150, 169, 170])
        controller._cancel_preheat()
        return events

    pre = _pre_alerts(asyncio.run(scenario()))
    assert [e.message for e in pre] == ["170"]


def test_pre_alert_uses_the_running_preheat_target():
    # An explicit Artisan "PREHEAT 230" runs at 230 whatever the GUI's
    # configured target is -- the threshold follows the real target.
    async def scenario():
        controller, _client, events = _connected_controller()
        await _preheat_with_frames(controller, 230, [150, 200, 219, 220])
        controller._cancel_preheat()
        return events

    pre = _pre_alerts(asyncio.run(scenario()))
    assert [e.message for e in pre] == ["220"]


def test_pre_alert_skipped_when_jumping_straight_to_target():
    # One frame crosses both the threshold and the target: the "target
    # reached" notice covers it, no pre-alert right before it.
    async def scenario():
        controller, _client, events = _connected_controller()
        await _preheat_with_frames(controller, 200, [150, 201])
        await asyncio.sleep(0.05)
        controller._cancel_preheat()
        return events

    events = asyncio.run(scenario())
    assert _pre_alerts(events) == []
    assert "preheat_target_reached" in _kinds(events)


def test_pre_alert_does_not_fire_after_target_reached_during_soak():
    async def scenario():
        controller, _client, events = _connected_controller()
        await _preheat_with_frames(controller, 200, [150, 201])
        await asyncio.sleep(0.05)
        # ET dips below the threshold during the hold and climbs back.
        for value in (185, 188, 192, 196):
            await controller._notification_handler(None, _frame("5054", value))
        controller._cancel_preheat()
        return events

    assert _pre_alerts(asyncio.run(scenario())) == []


def test_pre_alert_does_not_fire_after_charge():
    async def scenario():
        controller, _client, events = _connected_controller()
        await _preheat_with_frames(controller, 200, [150, 170])
        await controller.process_command("HSTART")
        for value in (185, 190, 195):
            await controller._notification_handler(None, _frame("5054", value))
        return events

    assert _pre_alerts(asyncio.run(scenario())) == []


def test_pre_alert_resets_for_the_next_preheat():
    async def scenario():
        controller, _client, events = _connected_controller()
        await _preheat_with_frames(controller, 200, [150, 190])
        await controller.process_command("HSTART")
        await _preheat_with_frames(
            controller, 200, [150, 190], settle=MIN_COMMAND_INTERVAL_S + 0.1
        )
        controller._cancel_preheat()
        return events

    pre = _pre_alerts(asyncio.run(scenario()))
    assert [e.message for e in pre] == ["190", "190"]


def test_pre_alert_skipped_silently_when_delta_exceeds_target():
    async def scenario():
        controller, _client, events = _connected_controller()
        controller.preheat_pre_alert_c = 50
        await _preheat_with_frames(controller, 40, [10, 20, 30])
        controller._cancel_preheat()
        return events

    assert _pre_alerts(asyncio.run(scenario())) == []


def test_pre_alert_ignores_frames_outside_a_preheat():
    async def scenario():
        controller, _client, events = _connected_controller()
        for value in (150, 190, 200):
            await controller._notification_handler(None, _frame("5054", value))
        return events

    assert _pre_alerts(asyncio.run(scenario())) == []


def test_pre_alert_writes_nothing_to_the_roaster():
    async def scenario():
        controller, client, _events = _connected_controller()
        await _preheat_with_frames(controller, 200, [150, 190])
        writes = list(client.writes)
        controller._cancel_preheat()
        return writes

    writes = asyncio.run(scenario())
    assert len(writes) == 1 and writes[0].startswith(_HPSTART)  # only the preheat's own HPSTART


def test_pre_alert_failure_never_blocks_soak_entry_or_temperature_events(monkeypatch):
    # The temperature event feeds the 250C overheat guard (core/bridge.py),
    # and preheat_done gates the soak -- a notification bug must not stop
    # either.
    def broken(_et):
        raise RuntimeError("simulated pre-alert bug")

    async def scenario():
        controller, _client, events = _connected_controller()
        monkeypatch.setattr(controller, "_check_preheat_pre_alert", broken)
        await controller.process_command(("PREHEAT", 200, None, None, None))
        await asyncio.sleep(0.05)
        await controller._notification_handler(None, _frame("5054", 150))
        await controller._notification_handler(None, _frame("5054", 201))
        done = controller.preheat_done.is_set()
        controller._cancel_preheat()
        return done, events

    done, events = asyncio.run(scenario())
    assert done
    assert _kinds(events).count("temperature") == 2
