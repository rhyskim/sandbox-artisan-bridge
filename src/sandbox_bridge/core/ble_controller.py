"""BLE I/O for the Sandbox Smart R1 roaster.

Ported and refactored from the reference implementation
(jzarca01/artisan-sandboxsmart, src/artisan_sandboxsmart/controller.py),
splitting bleak I/O (this module) from the pure wire-protocol logic
(core/protocol.py) that it calls into for encoding/parsing.

This module owns its own asyncio.Queue-based command pipeline (mirroring
the reference's command_processor/add_command split) so that Artisan
websocket "pushMessage" commands (routed in via core/ws_server.py, wired
together in core/bridge.py, M3/M4) never block the BLE notification
handler or vice versa.

Everything here runs inside the dedicated background asyncio event loop
owned by async_worker.py (M4) -- never on the customtkinter mainloop
thread.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable, Iterable, Optional

from bleak import BleakClient, BleakScanner
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.exc import BleakBluetoothNotAvailableError

from sandbox_bridge.core.models import ControllerEvent, DeviceInfo, RoasterState
from sandbox_bridge.core.protocol import (
    CONTROL_UUID,
    HSTOP_COMMAND,
    NOTIFY_UUID,
    encode_command_string,
    encode_simple_command,
    parse_ack,
    parse_preheat_request,
    parse_temperature,
)
from sandbox_bridge.i18n.translator import bilingual

logger = logging.getLogger(__name__)

EventSink = Callable[[ControllerEvent], None]

# Best-effort scan filter (review-board requirement: filter to
# Sandbox-Smart-relevant devices before the UI ever sees a scan result).
#
# The reference implementation always connects by a MAC address supplied
# on the CLI (`--mac`), so it never needed a name filter, and the
# device's advertised BLE name isn't documented anywhere we could source.
# Until confirmed against real hardware, this list is a conservative
# best guess -- update it (or extend it via `name_hints=` below) as soon
# as a real R1's advertised name is known.
DEFAULT_DEVICE_NAME_HINTS: tuple[str, ...] = ("SANDBOX", "SMART R1", "R1 ROASTER", "SR1")

# Command sent to cancel/stop a running preheat cycle (see PREHEAT_STOP
# handling in process_command below). Not a device wire command -- purely
# an internal queue sentinel, ported as-is from the reference.
_PREHEAT_STOP = "PREHEAT_STOP"

# M9-1 (claude.md 7.2/1, plan.md M9-1): minimum spacing enforced between
# any two consecutive BLE writes, as a general rule in the command_processor
# consumption layer -- not special-cased per caller. Review-board
# recommended 100-200ms to avoid the roaster dropping a packet when the
# bridge issues back-to-back commands (most notably the DROP/OFF and
# overheat safety nets' HSTOP -> COTIME sequence, M9-1/M9-4; M11
# corrected the wire command from COOLING to COTIME, plan.md 3-3).
MIN_COMMAND_INTERVAL_S = 0.15

# M9-3 (claude.md 7.2/3, plan.md M9-3): HPTEMP auto-poll cadence and
# staleness threshold. Outside of an active HPSTART/HSTART session the
# device never streams temperature frames on its own (claude.md 6.2), so
# without this the GUI/Artisan would show nothing at all before a roast
# starts. Kept as module-level defaults with per-instance override below
# so tests can inject short values instead of waiting on real seconds.
HPTEMP_POLL_INTERVAL_S = 2.0
HPTEMP_STALE_THRESHOLD_S = 3.0

# M12 (claude.md 8.3, plan.md): a BLE link dropping mid-roast must trigger
# an automatic reconnect attempt, not just a warning -- matching the
# vendor app's documented behavior ("블루투스 연결이 끊어져도 30초 동안
# 재접속을 시도하며, 연결이 복구되면 로스팅이 정상적으로 이어집니다").
# 30s total window, retried every 3s -- both module-level defaults with
# per-instance override (same pattern as HPTEMP_POLL_INTERVAL_S above) so
# tests can inject short values instead of waiting on real seconds.
RECONNECT_WINDOW_S = 30.0
RECONNECT_RETRY_INTERVAL_S = 3.0

# M-ack-detection (2026-09-01, plan.md, claude.md 12.4): HEAT/DRAW/DRUM are
# the only commands with a confirmed ACK frame (XAOK/XBOK/XDOK). ACK_TIMEOUT_S
# is generous versus the genuine app's observed 60-310ms round-trip -- a wide
# margin against ordinary BLE jitter. ACK_MISS_DEBOUNCE_COUNT requires several
# consecutive misses (not one) before warning, mirroring the 50C cooling
# auto-stop's debounce rationale (core/bridge.py) -- a single dropped ACK must
# never trigger a "connection issue" popup on its own. Deliberately a single
# counter shared across all three tokens (not one per token) -- the user
# asked for a simple, low-noise signal ("연결이 끊어졌습니다"), not a
# per-actuator diagnosis.
ACK_TIMEOUT_S = 2.0
ACK_MISS_DEBOUNCE_COUNT = 3
# How often ack_watchdog_loop itself wakes up to check for stale entries --
# independent of ACK_TIMEOUT_S (same "poll cadence vs. staleness threshold"
# split as HPTEMP_POLL_INTERVAL_S/HPTEMP_STALE_THRESHOLD_S above). Injectable
# for the same reason every other interval in this module is: tests need to
# observe several watchdog ticks without waiting on real seconds.
ACK_WATCHDOG_INTERVAL_S = 0.5
_ACTUATOR_TOKENS = frozenset({"HEAT", "DRAW", "DRUM"})

# Preheat pre-alert defaults: notify once when ET reaches (target - N)C during
# a preheat. Mirrored in config/settings.py; core/bridge.py clamps N to 1-50
# before it gets here. Purely a UI notification -- it never writes to the
# roaster.
DEFAULT_PREHEAT_PRE_ALERT_ENABLED = True
DEFAULT_PREHEAT_PRE_ALERT_C = 10


def _name_matches(name: Optional[str], name_hints: Iterable[str]) -> bool:
    if not name:
        return False
    upper_name = name.upper()
    return any(hint.upper() in upper_name for hint in name_hints)


async def scan_for_devices(
    timeout: float = 5.0,
    name_hints: Iterable[str] = DEFAULT_DEVICE_NAME_HINTS,
) -> list[DeviceInfo]:
    """Scan for nearby BLE devices and return only ones that look like a
    Sandbox Smart roaster, for display in ui/device_panel.py's list.

    Filtering is by advertised device name substring match (case
    insensitive) against `name_hints`. Devices with no advertised name are
    dropped rather than shown, since we can't tell them apart from any
    other nearby BLE peripheral.
    """
    raw_devices: list[BLEDevice] = await BleakScanner.discover(timeout=timeout)
    matched = [d for d in raw_devices if _name_matches(d.name, name_hints)]
    logger.info(
        "BLE scan found %d device(s), %d matched roaster name hints",
        len(raw_devices),
        len(matched),
    )
    return [DeviceInfo(address=d.address, name=d.name or "") for d in matched]


class RoasterController:
    """Owns the BLE connection, the outgoing command queue, and the
    in-memory RoasterState for one Sandbox Smart R1 roaster.
    """

    def __init__(
        self,
        state: Optional[RoasterState] = None,
        event_sink: Optional[EventSink] = None,
        min_command_interval: float = MIN_COMMAND_INTERVAL_S,
        poll_interval: float = HPTEMP_POLL_INTERVAL_S,
        poll_stale_threshold: float = HPTEMP_STALE_THRESHOLD_S,
        reconnect_window: float = RECONNECT_WINDOW_S,
        reconnect_retry_interval: float = RECONNECT_RETRY_INTERVAL_S,
        ack_timeout: float = ACK_TIMEOUT_S,
        ack_miss_debounce_count: int = ACK_MISS_DEBOUNCE_COUNT,
        ack_watchdog_interval: float = ACK_WATCHDOG_INTERVAL_S,
        preheat_pre_alert_enabled: bool = DEFAULT_PREHEAT_PRE_ALERT_ENABLED,
        preheat_pre_alert_c: int = DEFAULT_PREHEAT_PRE_ALERT_C,
    ) -> None:
        self.client: Optional[BleakClient] = None
        self.state = state if state is not None else RoasterState()
        self._event_sink = event_sink
        self.command_queue: asyncio.Queue = asyncio.Queue()
        self.running = True

        self._disconnect_requested = False

        # M12: auto-reconnect bookkeeping -- see _handle_unexpected_disconnect
        # / _reconnect_loop below. `_last_address` is the only thing a retry
        # needs that connect()'s caller doesn't keep handing back to us.
        self.reconnect_window = reconnect_window
        self.reconnect_retry_interval = reconnect_retry_interval
        self._last_address: Optional[str] = None
        self._reconnect_task: Optional[asyncio.Task] = None

        self.preheat_target: Optional[int] = None
        self.preheat_done = asyncio.Event()
        self._preheat_task: Optional[asyncio.Task] = None

        # M9-1: consecutive-write spacing (see MIN_COMMAND_INTERVAL_S above).
        self.min_command_interval = min_command_interval
        self._last_write_time: Optional[float] = None

        # M9-3: HPTEMP auto-poll bookkeeping (see temperature_poll_loop below).
        self.poll_interval = poll_interval
        self.poll_stale_threshold = poll_stale_threshold
        self._last_temp_frame_time: Optional[float] = None

        # M-ack-detection: HEAT/DRAW/DRUM ack tracking (see ack_watchdog_loop
        # below). Maps token -> the loop time its most recent write was sent;
        # popped on a matching ack, popped (and counted as a miss) once it
        # goes stale past ack_timeout.
        self.ack_timeout = ack_timeout
        self.ack_miss_debounce_count = ack_miss_debounce_count
        self.ack_watchdog_interval = ack_watchdog_interval
        self._pending_ack: dict[str, float] = {}
        self._consecutive_ack_misses = 0
        self._ack_warning_latched = False

        # M-preheat-false-positive (2026-09-01, claude.md 12.5, plan.md):
        # whether ET has been observed below preheat_target at least once
        # since the current preheat cycle's HPSTART was sent -- guards the
        # *notification* (not the soak-entry itself, see
        # _notification_handler/_run_preheat below) against firing
        # instantly off leftover heat from a previous batch.
        self._preheat_below_target_seen = False

        # Preheat pre-alert (see _check_preheat_pre_alert). The two settings
        # are plain attributes, updated live by core/bridge.py's
        # set_preheat_pre_alert; the two flags are per-preheat and reset in
        # _run_preheat.
        self.preheat_pre_alert_enabled = preheat_pre_alert_enabled
        self.preheat_pre_alert_c = preheat_pre_alert_c
        self._preheat_below_pre_alert_seen = False
        self._preheat_pre_alert_done = False
        # True from the start of a preheat until it ends (see
        # _emit_preheat_ended); gates the UI "preheat ended" event.
        self._preheat_notice_pending = False

    @property
    def is_connected(self) -> bool:
        return bool(self.client and self.client.is_connected)

    def _emit(self, event: ControllerEvent) -> None:
        if self._event_sink is None:
            return
        try:
            self._event_sink(event)
        except Exception:
            logger.exception("event_sink raised while handling event kind=%s", event.kind)

    # --- connection lifecycle -------------------------------------------------

    async def connect(self, address: str, *, quiet: bool = False) -> bool:
        """Connect to the device at `address` and subscribe to notifications.

        `quiet` (M12): when True, a failed attempt is still logged but does
        *not* emit an "error" event -- used by `_reconnect_loop` below so a
        30s retry window (up to ~10 attempts) doesn't spam the GUI's error
        label with a fresh raw exception string every few seconds. A
        single, user-initiated connect() call (device_panel's "연결" button,
        app.py's startup try_autoconnect) always leaves this False, so
        their existing immediate-error-feedback behavior is unchanged.

        Takes a plain address string (as produced by scan_for_devices's
        DeviceInfo.address) rather than a bleak BLEDevice -- BleakClient
        accepts either, and a plain string keeps core/bridge.py and the UI
        layer from having to hold onto opaque bleak objects. Windows/Linux
        addresses are MAC strings; a future macOS port would need bleak's
        UUID-based addressing here instead (claude.md's cross-platform
        goal notwithstanding, this is a known gap to close if/when macOS
        support is actually built).

        Registers `_handle_unexpected_disconnect` as bleak's
        disconnected_callback. Note: bleak >=0.19 (we're on 3.0.2) removed
        the old `client.set_disconnected_callback(...)` method in favor of
        passing `disconnected_callback=` to the BleakClient constructor --
        that constructor kwarg is what's used below; it serves the exact
        same purpose (immediate notification on an unexpected BLE drop).

        Review-board requirement (M7): if Bluetooth itself is off/missing/
        unauthorized, bleak raises BleakBluetoothNotAvailableError (a
        BleakError subclass -- confirmed by reading bleak 3.0.2's WinRT
        backend, which raises it for "no adapter", "central role not
        supported", and "radio powered off"). That's caught separately
        from the generic Exception fallback below so we can log a
        specific, friendly bilingual message instead of a raw exception
        dump -- either way, this never raises out of connect(); it always
        returns False and reports an error event instead of crashing.
        """
        try:
            self._disconnect_requested = False
            # Pre-existing gap found while adding M9-3's poll loop: a prior
            # disconnect() sets self.running = False, and nothing ever set
            # it back to True on a later reconnect -- meaning
            # command_processor()/temperature_poll_loop() would exit
            # immediately (both loop on `while self.running`) after any
            # reconnect. Reset it here, symmetric with the
            # `_disconnect_requested = False` reset right above.
            self.running = True
            self.client = BleakClient(address, disconnected_callback=self._handle_unexpected_disconnect)
            await self.client.connect()
            await self.client.start_notify(NOTIFY_UUID, self._notification_handler)
            logger.info("Connected to %s", address)
            self._last_address = address
            self._reset_ack_tracking()
            self._emit(ControllerEvent(kind="connected", message=address))
            return True
        except BleakBluetoothNotAvailableError as exc:
            logger.error(bilingual("error.bluetooth_unavailable"))
            logger.debug("Underlying BleakBluetoothNotAvailableError: %s", exc)
            if not quiet:
                self._emit(ControllerEvent(kind="error", code="bluetooth_unavailable", message=str(exc)))
            return False
        except Exception as exc:
            logger.error("Failed to connect to %s: %s", address, exc)
            if not quiet:
                self._emit(ControllerEvent(kind="error", message=str(exc)))
            return False

    async def disconnect(self) -> None:
        """Cleanly disconnect: send HSTOP, then tear down the BLE link.

        Sets `_disconnect_requested` first so `_handle_unexpected_disconnect`
        (which bleak may still invoke as part of a clean teardown) can tell
        this apart from a roaster dropping off mid-roast.

        M12: also cancels an in-flight auto-reconnect loop, if one is
        running -- a deliberate user-requested disconnect (or app shutdown)
        must not have a background task keep trying to reconnect out from
        under it, and must never let that loop's give-up message fire after
        the user already asked to disconnect.
        """
        self.running = False
        self._disconnect_requested = True
        self._cancel_preheat()
        self._reset_ack_tracking()
        if self._reconnect_task is not None and not self._reconnect_task.done():
            self._reconnect_task.cancel()
        if self.client and self.client.is_connected:
            try:
                await self.client.write_gatt_char(CONTROL_UUID, HSTOP_COMMAND, response=False)
            except Exception as exc:
                logger.warning("HSTOP write during disconnect failed: %s", exc)
            await self.client.disconnect()

    def _handle_unexpected_disconnect(self, client: BleakClient) -> None:
        """bleak's disconnected_callback -- fires on ANY disconnect, clean or not.

        Review-board requirement: a roaster dropping off mid-roast must be
        surfaced immediately. We distinguish "we asked for this" (clean
        disconnect() call above) from "the device just vanished" via
        `_disconnect_requested`, and only emit an error-flavored event for
        the latter -- app.py/bridge.py (M4) will forward this straight
        onto the UI's thread-safe event queue so the GUI can show a
        disconnected/error state without waiting on the next poll.

        M12 (claude.md 8.3, real-hardware incident 2026-08-27): this used
        to immediately emit kind="disconnected"/message="unexpected_disconnect"
        -- the exact signal core/bridge.py's _handle_unexpected_disconnect_cleanup
        listens for to reset RoasterState.session and every safety latch.
        That meant a link blip during a live roast always ended the roast
        in software, even if the radio came back a second later. Now that
        signal is reserved for a *genuine* give-up (the 30s window below
        expires); the immediate, transient signal below (kind="disconnected"
        /message="reconnect_pending") only flips the GUI's connected
        indicator -- bridge.py doesn't key its cleanup off that message, so
        session/latch state survives untouched through the retry window,
        matching the vendor app's documented behavior: "연결이 복구되면
        로스팅이 정상적으로 이어집니다."
        """
        if self._disconnect_requested:
            logger.info("BLE disconnected (clean, requested).")
            self._emit(ControllerEvent(kind="disconnected", message="clean_disconnect"))
            return
        if self._reconnect_task is not None and not self._reconnect_task.done():
            logger.debug("BLE reconnect already in progress; ignoring duplicate disconnect signal.")
            return
        logger.warning("BLE disconnected unexpectedly (address=%s)", getattr(client, "address", "?"))
        self._cancel_preheat()
        address = self._last_address
        if address is None:
            # Defensive only -- an unexpected disconnect can't fire before a
            # successful connect() ever ran, so this should be unreachable
            # in practice. Never fail silently if it somehow does happen,
            # and never announce a retry that isn't actually going to run.
            logger.error("BLE reconnect: no known address to retry -- giving up immediately.")
            self._emit(ControllerEvent(kind="error", code="ble_reconnect_failed", message=""))
            self._emit(ControllerEvent(kind="disconnected", message="unexpected_disconnect"))
            return
        self._emit(
            ControllerEvent(kind="error", code="ble_reconnecting", message=str(int(self.reconnect_window)))
        )
        self._emit(ControllerEvent(kind="disconnected", message="reconnect_pending"))
        self._reconnect_task = asyncio.create_task(self._reconnect_loop(address))

    async def _reconnect_loop(self, address: str) -> None:
        """Retry connect() every `reconnect_retry_interval` seconds for up
        to `reconnect_window` seconds total (M12, claude.md 8.3).

        On success: re-subscribes notifications and emits kind="reconnected"
        so the GUI can show an explicit "다시 연결되었습니다" confirmation
        (claude.md 8.3's "재연결 성공 시 현재 상태를 사용자에게 확인시킨다")
        -- RoasterState.session and every safety latch were never touched,
        so the roast (if any) is exactly where it left off.

        On failure: gives up and emits the *same* kind="disconnected"/
        message="unexpected_disconnect" pair the pre-M12 code always sent
        immediately -- core/bridge.py's existing cleanup listener fires
        here, now correctly deferred until reconnection is truly hopeless.
        Also emits a code="ble_reconnect_failed" error naming this as
        likely the roaster's own Bluetooth problem, not the bridge's, per
        claude.md 8.3.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.reconnect_window
        attempt = 0
        try:
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(self.reconnect_retry_interval, remaining))
                if self._disconnect_requested:
                    logger.info("BLE reconnect abandoned: a clean disconnect was requested meanwhile.")
                    return
                attempt += 1
                logger.info("BLE reconnect attempt %d toward %s ...", attempt, address)
                if await self.connect(address, quiet=True):
                    logger.info("BLE reconnected to %s after %d attempt(s).", address, attempt)
                    self._emit(ControllerEvent(kind="reconnected", message=address))
                    return
        except asyncio.CancelledError:
            return
        logger.error(
            "BLE reconnect window (%ss) expired after %d attempt(s) without success -- "
            "roaster is now uncontrollable via this bridge.",
            self.reconnect_window,
            attempt,
        )
        self._emit(ControllerEvent(kind="error", code="ble_reconnect_failed", message=address))
        self._emit(ControllerEvent(kind="disconnected", message="unexpected_disconnect"))

    def _reset_ack_tracking(self) -> None:
        """Clear all ack-watchdog state (M-ack-detection). Called on both a
        successful (re)connect and a disconnect -- a fresh connection has no
        pending writes from the old one, and stale entries left over from
        before a drop must never be judged against the new connection's
        timing.
        """
        self._pending_ack.clear()
        self._consecutive_ack_misses = 0
        self._ack_warning_latched = False

    # --- notifications ----------------------------------------------------

    async def _notification_handler(self, characteristic: BleakGATTCharacteristic, data: bytearray) -> None:
        reading = parse_temperature(bytes(data))
        if reading is None:
            ack_token = parse_ack(bytes(data))
            if ack_token is not None:
                self._handle_ack(ack_token)
            else:
                logger.debug("Unrecognized notification frame: %s", bytes(data).hex())
            return
        # M11 diagnostic: recognized frames previously logged nothing at
        # all, making it impossible to tell from the log alone whether a
        # given ET update came from a real CL (cooling) frame or just the
        # HPTEMP poll's HT reply -- which matters because the 50C cooling
        # auto-stop watchdog (core/bridge.py's _check_cooling_auto_stop)
        # only acts on phase=="CL" readings.
        logger.debug(
            "Recognized frame: phase=%s channel=%s value=%s",
            reading.phase,
            reading.channel,
            reading.value_celsius,
        )
        # M9-3: any recognized temperature frame (including an HPTEMP "HT"
        # poll reply) counts as "a temperature frame was received just
        # now" for the auto-poll staleness check in temperature_poll_loop
        # below, and updates `session` from the frame's phase prefix --
        # both independent of whether the value itself is a usable
        # reading (the 0-reading policy right below is a separate,
        # display-value concern).
        self._last_temp_frame_time = asyncio.get_running_loop().time()
        self.state.note_phase(reading.phase)
        # Ported policy from the reference controller.py: a 0 reading means
        # "sensor not warmed up / no data yet" and should not overwrite a
        # previously-known good temperature.
        if reading.value_celsius > 0:
            self.state.apply_reading(reading)
            if self.preheat_target is not None and reading.channel == "ET" and self.state.et is not None:
                # M-preheat-false-positive (2026-09-01, claude.md 12.5): track
                # whether ET has genuinely been below target at some point in
                # THIS cycle -- gates the "reached" *notification* below
                # (_run_preheat), not soak-entry (preheat_done.set() stays
                # unconditional on et >= target, exactly as before, or a
                # cycle that starts already above target from leftover heat
                # would hang for the full 1200s timeout instead of soaking).
                if self.state.et < self.preheat_target:
                    self._preheat_below_target_seen = True
                # Checked before preheat_done.set() below, so a frame that
                # reaches the target is seen as "reached", not "almost".
                # Guarded: this is only a notification, and a bug in it must
                # never stop soak entry or the temperature event below (the
                # 250C overheat guard in core/bridge.py runs off that event).
                try:
                    self._check_preheat_pre_alert(self.state.et)
                except Exception:
                    logger.exception("Preheat pre-alert check failed; ignoring.")
                if self.state.et >= self.preheat_target:
                    self.preheat_done.set()
        self._emit(ControllerEvent(kind="temperature", reading=reading))

    def _check_preheat_pre_alert(self, et: int) -> None:
        """Emit "preheat_pre_alert" once per preheat, the first time ET
        reaches (preheat_target - preheat_pre_alert_c).

        Uses `preheat_target` -- the target of the preheat actually running,
        which may be an explicit Artisan "PREHEAT <temp>" value rather than
        the GUI's configured target.

        Same leftover-heat guard as the "target reached" notice: ET must
        have been seen below the threshold earlier in this preheat, so a
        preheat that starts hot doesn't alert instantly. Never fires once
        the target has been reached (soak, or a single frame jumping past
        both) or after CHARGE (_cancel_preheat clears preheat_target). A
        threshold of 0C or less is skipped: 0 readings are discarded as
        "no data", so it could never be crossed meaningfully.

        Notification only -- no BLE write, no effect on the preheat itself.
        """
        target = self.preheat_target
        if target is None or not self.preheat_pre_alert_enabled or self._preheat_pre_alert_done:
            return
        if self.preheat_done.is_set():
            return
        threshold = target - self.preheat_pre_alert_c
        if threshold <= 0:
            return
        if et < threshold:
            self._preheat_below_pre_alert_seen = True
            return
        if et >= target:
            # The "target reached" notice takes it from here.
            self._preheat_pre_alert_done = True
            return
        if not self._preheat_below_pre_alert_seen:
            return
        self._preheat_pre_alert_done = True
        logger.info("Preheat pre-alert: ET=%s reached %s (target %s).", et, threshold, target)
        self._emit(ControllerEvent(kind="preheat_pre_alert", message=str(threshold)))

    def _handle_ack(self, token: str) -> None:
        """Handle a recognized XAOK/XBOK/XDOK ack frame (M-ack-detection).

        Any successful ack resets the consecutive-miss streak to 0 --
        the debounce is about a *run* of misses, not a lifetime count.
        If a warning was already latched, this is the recovery: emit
        "ack_recovered" exactly once and un-latch, so the UI can dismiss
        the still-open warning popup and show a fresh confirmation
        (ui/main_window.py's job, not this module's).
        """
        self._pending_ack.pop(token, None)
        misses_before_reset = self._consecutive_ack_misses
        self._consecutive_ack_misses = 0
        if self._ack_warning_latched:
            self._ack_warning_latched = False
            # Mirrors the "No ACK received..." error above -- that line
            # logs the miss streak, this is the only line that records
            # when/whether it actually recovered instead of staying
            # latched until disconnect.
            logger.info(
                "ACK received for %s after %d consecutive miss(es) -- link responsive again.",
                token,
                misses_before_reset,
            )
            self._emit(ControllerEvent(kind="ack_recovered"))

    # --- outgoing command queue --------------------------------------------

    def add_command(self, command: str) -> None:
        """Enqueue a command string (as received from Artisan's pushMessage).

        Ported from add_command in the reference controller.py.
        """
        upper = command.strip().upper()
        if upper == "EXIT":
            self._cancel_preheat()
            self.running = False
            self.command_queue.put_nowait(HSTOP_COMMAND)
            return

        # M11 (plan.md 3-3, claude.md 10): "COTIME", not "COOLING", is
        # the real wire command confirmed (via vendor-app BLE capture) to
        # start a cooling cycle -- ported from the reference's COOLING
        # reset, but on the corrected token. M11-follow-up: COTIME always
        # carries a duration argument now ("COTIME 3600", never bare), so
        # match on the leading token rather than an exact-string compare.
        if upper.split(None, 1)[0] == "COTIME":
            self.state.bt = None

        preheat_request = parse_preheat_request(command)
        if preheat_request is not None:
            self.command_queue.put_nowait(preheat_request)
            return

        self.command_queue.put_nowait(command)

    async def process_command(self, command) -> None:
        """Route one dequeued command to the right handler."""
        if isinstance(command, tuple) and command[0] == "PREHEAT":
            _, target_temp, soak_duration, tolerance, timeout = command
            kwargs = {}
            if soak_duration is not None:
                kwargs["soak_duration"] = soak_duration
            if tolerance is not None:
                kwargs["tolerance"] = tolerance
            if timeout is not None:
                kwargs["timeout"] = timeout
            self._preheat_task = asyncio.create_task(self._run_preheat(target_temp, **kwargs))
            # M10-1/C-2 (plan.md 3-2): previously this task's result was
            # never inspected -- an exception raised inside _run_preheat
            # (a bug, a bad BLE write, anything) would vanish silently
            # into asyncio's "Task exception was never retrieved" warning
            # at best, or nowhere at all if the task got garbage
            # collected first. A done-callback is the standard fire-and-
            # forget-task pattern for surfacing that without forcing
            # process_command to await the preheat to completion (it must
            # not block -- other commands need to keep flowing through
            # command_processor while a preheat runs in the background).
            self._preheat_task.add_done_callback(self._log_preheat_task_exception)
            return

        if command == _PREHEAT_STOP:
            self._cancel_preheat()
            return

        # CHARGE ends the preheat. A soak loop left running reads the ET
        # frozen at charge time (roasting CT frames only carry BT) and
        # re-sends HPSTART, pulling the roaster back into preheat
        # (docs/bugs/2026-12-04-charge-during-preheat-hold.md). Done before
        # the connectivity check so a reconnect can't resume the soak.
        if isinstance(command, str) and command.strip().upper().split()[:1] == ["HSTART"]:
            self._cancel_preheat()
            # Tells the UI the preheat is over, so its "target reached" /
            # pre-alert notice can go away. Emitted even if the write below
            # gets dropped: the preheat was cancelled either way.
            self._emit(ControllerEvent(kind="roast_started"))

        if not self.is_connected:
            logger.warning("Dropping command %r: not connected", command)
            return

        if isinstance(command, (bytes, bytearray)):
            # The only raw-bytes command in circulation is HSTOP_COMMAND
            # (add_command's "EXIT" branch) -- recognized by value so
            # session tracking (M9-3) sees it too, same as the string form.
            if bytes(command) == HSTOP_COMMAND:
                self.state.note_command("HSTOP")
            await self._write(bytes(command))
            return

        self.state.note_command(command)
        # M10-4 (plan.md 3-2): diagnostic logging for real-hardware
        # troubleshooting -- the field investigation that produced this
        # milestone found almost nothing useful in the logs because
        # nothing below INFO ever recorded which commands actually got
        # sent. HPTEMP fires every `poll_interval` seconds (default 2s)
        # whenever the device isn't already streaming, so it's logged at
        # DEBUG to avoid drowning the log file in spam; every other
        # command (HEAT/DRAW/DRUM/HSTART/HSTOP/COTIME/COOLING_STOP/...)
        # is comparatively rare and logged at INFO. Matched on the exact
        # original token (not the post-encoding bytes) so this reflects
        # what Artisan/the bridge actually asked for.
        upper_token = command.strip().upper().split(None, 1)[0] if command.strip() else ""
        if upper_token == "HPTEMP":
            logger.debug("BLE command: %r", command)
        else:
            logger.info("BLE command: %r", command)
        success = await self._write(encode_command_string(command))
        # M-ack-detection: only HEAT/DRAW/DRUM have a confirmed ack frame
        # (claude.md 12.4) -- start tracking only for those, and only when
        # the write actually went out.
        if success and upper_token in _ACTUATOR_TOKENS:
            self._pending_ack[upper_token] = asyncio.get_running_loop().time()

    def _log_preheat_task_exception(self, task: "asyncio.Task") -> None:
        """Done-callback for `_preheat_task` (M10-1/C-2, plan.md 3-2).

        A cancelled preheat (PREHEAT_STOP, emergency_stop, or a
        disconnect tearing it down) is the normal/expected way for this
        task to end and must not be logged as an error -- `task.cancelled()`
        is checked first, before ever touching `task.exception()`, because
        calling `.exception()` on a cancelled task itself raises
        CancelledError.
        """
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error("Preheat task raised an unhandled exception: %s", exc, exc_info=exc)

    async def _write(self, payload: bytes) -> bool:
        """Write one already-encoded payload to CONTROL_UUID.

        M9-1: enforces `min_command_interval` (default 150ms) between any
        two consecutive writes, as a general rule -- every call to
        process_command's string/bytes branches above funnels through
        here, so this applies uniformly rather than special-casing e.g.
        just the HSTOP -> COTIME safety sequence.

        M-ack-detection: returns whether the write itself succeeded, so a
        caller (process_command's actuator-command branch) can decide
        whether it's meaningful to start waiting for an ack -- a write
        that raised was never sent, so there's nothing to wait for.
        """
        await self._respect_min_command_interval()
        loop = asyncio.get_running_loop()
        success = True
        try:
            await self.client.write_gatt_char(CONTROL_UUID, payload, response=False)
        except Exception as exc:
            success = False
            logger.error("BLE write failed for payload %s: %s", payload.hex(), exc)
            self._emit(ControllerEvent(kind="error", message=str(exc)))
        finally:
            # Recorded whether the write succeeded or not, so a failing
            # write can't be retried in a tight loop that ignores spacing.
            self._last_write_time = loop.time()
        return success

    async def _respect_min_command_interval(self) -> None:
        if self._last_write_time is None:
            return
        elapsed = asyncio.get_running_loop().time() - self._last_write_time
        remaining = self.min_command_interval - elapsed
        if remaining > 0:
            await asyncio.sleep(remaining)

    async def command_processor(self) -> None:
        """Drain command_queue and dispatch commands until stopped."""
        while self.running:
            try:
                command = await asyncio.wait_for(self.command_queue.get(), timeout=0.1)
                await self.process_command(command)
            except asyncio.TimeoutError:
                continue
            except Exception as exc:
                logger.error("Error in command processor: %s", exc)

    async def start(self) -> None:
        await self.command_processor()

    # --- HPTEMP auto-poll (M9-3) ------------------------------------------

    async def temperature_poll_loop(self) -> None:
        """While connected, send HPTEMP on a `poll_interval`-second cadence,
        but only when no temperature frame has arrived in the last
        `poll_stale_threshold` seconds.

        Outside of an active HPSTART/HSTART session the device never
        streams PT/CT/CL frames on its own (claude.md 6.2) -- without
        this, ET/BT would show nothing at all before a roast starts. Once
        a session is streaming frames faster than the stale threshold,
        this naturally goes quiet on its own (every check below sees a
        recent `_last_temp_frame_time` and skips sending) rather than
        needing a separate "session active" flag to suppress it --
        avoiding a second, possibly-stale source of truth about whether
        streaming is happening right now.

        Started by core/bridge.py right after a successful connect() and
        cancelled on disconnect() -- this method itself only stops on its
        own if `self.running` goes False (e.g. via the "EXIT" pushMessage)
        without going through bridge.disconnect().
        """
        poll_count = 0
        while self.running:
            if self.is_connected:
                now = asyncio.get_running_loop().time()
                stale = (
                    self._last_temp_frame_time is None
                    or (now - self._last_temp_frame_time) >= self.poll_stale_threshold
                )
                if stale:
                    self.add_command("HPTEMP")
                # M10-4 (plan.md 3-2): a periodic INFO-level heartbeat so a
                # support log always shows what session/ET/BT the bridge
                # believed it was in, without needing DEBUG-level spam.
                # 15 iterations of the default 2s poll_interval is ~30s;
                # tests that inject a much shorter poll_interval will just
                # log more often, which is harmless.
                poll_count += 1
                if poll_count % 15 == 0:
                    logger.info(
                        "status: session=%s et=%s bt=%s",
                        self.state.session,
                        self.state.et,
                        self.state.bt,
                    )
            await asyncio.sleep(self.poll_interval)

    # --- ack watchdog (M-ack-detection) --------------------------------------

    async def ack_watchdog_loop(self) -> None:
        """Detect a "zombie link" (claude.md 12.3/12.4): a BLE write can
        succeed (and `is_connected` stays True) even when the roaster
        firmware never actually executes the command -- the only
        observable signal for HEAT/DRAW/DRUM is the XAOK/XBOK/XDOK ack
        round-trip (confirmed 45/45 in a healthy genuine-app session).

        Ticks every `ack_watchdog_interval` seconds (default 0.5s),
        independent of `poll_interval`, so a stale entry is caught close to
        `ack_timeout` regardless of how the temperature-poll cadence is
        configured. Each entry past
        `ack_timeout` counts as one miss; `ack_miss_debounce_count`
        consecutive misses (reset by any single ack -- see _handle_ack)
        latches a single `ble_command_unacknowledged` warning, mirroring
        core/bridge.py's 50C cooling auto-stop debounce pattern so a lone
        dropped ack (ordinary BLE jitter) can never fire this on its own.

        Started/cancelled by core/bridge.py alongside `_temp_poll_task`,
        same lifecycle.
        """
        while self.running:
            if self.is_connected:
                now = asyncio.get_running_loop().time()
                for token, sent_at in list(self._pending_ack.items()):
                    if now - sent_at < self.ack_timeout:
                        continue
                    del self._pending_ack[token]
                    self._consecutive_ack_misses += 1
                    if (
                        self._consecutive_ack_misses >= self.ack_miss_debounce_count
                        and not self._ack_warning_latched
                    ):
                        self._ack_warning_latched = True
                        logger.error(
                            "No ACK received for %d consecutive actuator command(s) "
                            "(most recently %s) within %ss -- possible zombie BLE link.",
                            self._consecutive_ack_misses,
                            token,
                            self.ack_timeout,
                        )
                        self._emit(
                            ControllerEvent(kind="error", code="ble_command_unacknowledged")
                        )
            await asyncio.sleep(self.ack_watchdog_interval)

    # --- preheat -------------------------------------------------------------

    def _cancel_preheat(self) -> None:
        if self._preheat_task and not self._preheat_task.done():
            self._preheat_task.cancel()
            logger.info("Preheat cancelled.")
        self.preheat_target = None
        self.preheat_done.clear()
        self._emit_preheat_ended()

    def _emit_preheat_ended(self) -> None:
        """Tell the UI the preheat is over without CHARGE (PREHEAT_STOP,
        emergency stop, disconnect, timeout, aborted soak), so a stale
        "target reached" / pre-alert notice doesn't keep telling the user
        to load beans into a roaster that has stopped. Notification only --
        nothing is written to the roaster. (A normally completed soak does
        not call this: its "target reached -- press CHARGE" notice must stay
        until CHARGE or a new preheat.)

        Emitted at most once per preheat, and only if a preheat was started
        since the last one ended -- a disconnect or stop with no preheat
        around produces no event."""
        if not self._preheat_notice_pending:
            return
        self._preheat_notice_pending = False
        self._emit(ControllerEvent(kind="preheat_ended"))

    async def _run_preheat(
        self,
        target_temp: int,
        timeout: int = 1200,
        tolerance: int = 5,
        soak_duration: int = 60,
    ) -> bool:
        """Start preheating and hold at target_temp (+/- tolerance) for
        soak_duration seconds before returning. Ported from start_preheat
        in the reference controller.py.
        """
        self.preheat_target = target_temp
        self.preheat_done.clear()
        self._preheat_below_target_seen = False
        self._preheat_below_pre_alert_seen = False
        self._preheat_pre_alert_done = False
        self._preheat_notice_pending = True
        self.state.bt = None
        # Lets the UI drop a stale preheat notice left over from the
        # previous batch before this preheat's own alerts arrive.
        self._emit(ControllerEvent(kind="preheat_started", message=str(target_temp)))

        logger.info("Preheat: target=%s timeout=%ss", target_temp, timeout)
        self.state.note_command("HPSTART")
        await self._write(encode_simple_command("HPSTART", str(timeout), str(target_temp)))

        try:
            await asyncio.wait_for(self.preheat_done.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            logger.error("Preheat: target %s not reached within %ss", target_temp, timeout)
            self.preheat_target = None
            self._emit_preheat_ended()
            # M10-1 (plan.md 3-2, claude.md 8.6): a timed-out preheat used
            # to fail completely silently from the GUI's point of view --
            # this is the "예열 타임아웃 가드" requirement's missing UI
            # signal, surfaced the same way every other failure in this
            # class is (via the event sink, not a return value the caller
            # never actually inspects).
            self._emit(
                ControllerEvent(kind="error", code="preheat_timeout", message=str(target_temp))
            )
            return False

        # M10-1: this is the exact moment the vendor app would notify the
        # user it's time to CHARGE -- preheat_done just got set (by
        # _notification_handler, once ET reached target_temp), and we're
        # about to enter the soak/hold loop below. Emitted here rather
        # than at the set() call site itself (_notification_handler) so
        # all of this milestone's preheat lifecycle events live in one
        # place, next to the timeout event above.
        # M-preheat-false-positive: only notify if ET was genuinely observed
        # below target at some point this cycle -- a cycle that started
        # already at/above target from a previous batch's leftover heat
        # soaks/completes normally below, it just doesn't get an instant,
        # misleading "target reached!" the moment it starts.
        if self._preheat_below_target_seen:
            self._emit(
                ControllerEvent(kind="preheat_target_reached", message=str(target_temp))
            )
        logger.info("Preheat: target %s reached, holding for %ss", target_temp, soak_duration)
        loop = asyncio.get_running_loop()
        soak_start = loop.time()
        while True:
            await asyncio.sleep(1)
            if self.state.et is None:
                continue
            diff = self.state.et - target_temp
            if diff > tolerance:
                continue
            if diff < -tolerance:
                logger.warning(
                    "Preheat hold: temperature too low (%s vs target %s -%s), restarting preheat",
                    self.state.et,
                    target_temp,
                    tolerance,
                )
                # M10-1/C-2 (plan.md 3-2): mirrors process_command's
                # "not connected -> warn and drop" guard -- this retry
                # write previously went straight to self._write() with no
                # connectivity check at all, unlike every other write path
                # in this module. A BLE link dropped mid-soak must abort
                # the preheat cleanly instead of raising out of
                # `self.client.write_gatt_char(...)` on a None/dead client.
                if not self.is_connected:
                    logger.warning("Preheat soak retry: not connected, aborting preheat.")
                    self.preheat_target = None
                    self._emit_preheat_ended()
                    return False
                self.state.note_command("HPSTART")
                await self._write(encode_simple_command("HPSTART", str(timeout), str(target_temp)))
                soak_start = loop.time()
            else:
                if loop.time() - soak_start >= soak_duration:
                    break

        logger.info("Preheat complete: held at %s for %ss", target_temp, soak_duration)
        self.preheat_target = None
        return True
