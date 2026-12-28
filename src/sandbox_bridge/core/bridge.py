"""Wires RoasterController (BLE) and ArtisanWebSocketServer (Artisan JSON
protocol) together around one shared RoasterState, and forwards
lifecycle/data events to a thread-safe queue.Queue for the UI thread.

This is the only module that needs to know about both BLE and Artisan
websockets at once -- core/ble_controller.py and core/ws_server.py stay
mutually ignorant of each other, which keeps each one unit-testable in
isolation (see tests/test_ble_controller.py, tests/test_ws_server.py).

Everything in RoasterBridge runs inside the background asyncio loop owned
by async_worker.py (M4's AsyncWorker) -- app.py (M6) is the only caller,
and it always reaches RoasterBridge's coroutines via
`AsyncWorker.submit(...)`, never by calling them directly from the UI
thread.

Why a queue.Queue and not just calling into Tk widgets from here: bleak's
notification callbacks and this bridge's code all run on the background
thread's event loop. customtkinter widgets may only be touched from the
main thread. `queue.Queue` is internally lock-based and safe to `put()`
from the background thread and `get()` from the main thread's
`root.after(...)` poll -- exactly the pattern claude.md mandates.
"""

from __future__ import annotations

import asyncio
import queue
import time
from typing import List, Optional

from bleak.exc import BleakBluetoothNotAvailableError

from sandbox_bridge.core.ble_controller import (
    DEFAULT_PREHEAT_PRE_ALERT_C,
    DEFAULT_PREHEAT_PRE_ALERT_ENABLED,
    RoasterController,
    scan_for_devices,
)
from sandbox_bridge.core.models import ControllerEvent, DeviceInfo, RoasterState, TemperatureReading
from sandbox_bridge.core.protocol import apply_fan_alias
from sandbox_bridge.core.ws_server import ArtisanWebSocketServer
from sandbox_bridge.i18n.translator import bilingual
from sandbox_bridge.utils.logging_setup import get_logger

logger = get_logger(__name__)

# Review-board requirement 3 (safety net): "DROP"/"OFF" are Artisan
# pushMessage values that signal "roast is over / device off" --
# regardless of whether the user remembered to wire up a matching Events
# row to actually trigger cooling on their own. Both are matched as an
# exact, case-insensitive token (not a substring) in handle_artisan_command
# below, so a legitimate future command like "OFFSET" can never
# false-positive against "OFF".
#
# M10-2 (plan.md 3-2): DROP is unconditional (always the full HSTOP ->
# COTIME sequence, unchanged from M9 apart from the M11 COOLING->COTIME
# wire-command fix below). OFF is now session-aware -- handle_artisan_
# command below branches on RoasterState.session for OFF specifically,
# rather than treating it identically to DROP -- see that method's
# docstring. M11 (plan.md 3-3, claude.md 10): vendor-app BLE capture
# confirmed the real cooling-start command is `COTIME`, not `COOLING` --
# `COOLING` never appears in the genuine app's traffic at all, so the
# literal "COOLING" pushMessage token now joins this same OFF branch
# instead of getting its own direct-passthrough treatment.

# M10-2: the new virtual pushMessage token (and GUI "stop cooling" button,
# via RoasterBridge.stop_cooling()) that stops an in-progress cooling
# cycle without restarting it -- HSTOP only, never a re-sent COTIME.
_COOLING_STOP_TOKEN = "COOLING_STOP"

# M11-follow-up (2026-08-26 real-hardware finding): `COTIME` is NOT the
# bare no-arg command earlier real-hardware testing assumed -- it takes a
# cooling-duration parameter in seconds. Sending it bare produced only
# intermittent/unreliable cooling; the vendor app's own BLE traffic (and a
# reference-repo GitHub issue) show it takes an argument, and every
# observed vendor-app COTIME response echoed back the value 3600 (likely
# the vendor's own default/max cooling duration). 3600s is a safe choice
# regardless of the exact semantics: it is only ever a *ceiling* on how
# long the roaster is willing to keep the cooling cycle going on its
# own -- `HSTOP` (confirmed by real-hardware test to stop an in-progress
# cooling cycle) remains the actual, immediate way to end it early, via
# every safety trigger in this file and the GUI/Artisan stop-cooling path.
_COTIME_DURATION_S = 3600

# M9-4 (claude.md 8.4): hardware overheat guardrail threshold in Celsius.
# Either channel (ET or BT) hitting this forces an immediate HSTOP ->
# COTIME sequence.
_OVERHEAT_THRESHOLD_C = 250

# M9-5 (claude.md 8.2): how long a roasting session is allowed to have
# zero connected Artisan websocket clients before the bridge forces a
# safety cooldown on its own. Kept as a constructor default (see
# RoasterBridge.__init__'s `artisan_lost_timeout`) so tests can inject a
# short value instead of waiting on 30 real seconds.
DEFAULT_ARTISAN_LOST_TIMEOUT_S = 30.0

# M10-1 (plan.md 3-2): default preheat target, mirrored from
# config/settings.py's DEFAULT_PREHEAT_TARGET_C so this module doesn't
# need to import config/settings.py just for one int (app.py is what
# actually wires the user's saved setting in via the constructor
# argument below).
DEFAULT_PREHEAT_TARGET_C = 170
_PREHEAT_TARGET_MIN_C = 60
_PREHEAT_TARGET_MAX_C = 230

# M10-1 (plan.md 3-2): safe range for the 50C cooling auto-stop threshold,
# mirrored from config/settings.py's own comment -- well under claude.md
# 8.4's 250C overheat guardrail. Enforced (last-resort clamp, same spirit
# as the preheat-target clamp above) by set_cooling_auto_stop() below; the
# settings panel (UI layer) owns real validation/user feedback.
_COOLING_AUTO_STOP_MIN_C = 30
_COOLING_AUTO_STOP_MAX_C = 80

# M10-2: vendor-app-equivalent "cooling finished" auto-stop threshold in
# Celsius (claude.md's hardware-safety spirit, plan.md 3-2/M10-2).
DEFAULT_COOLING_AUTO_STOP_C = 50

# Preheat pre-alert N (alert at target - N), mirrored from config/settings.py.
# Last-resort clamp like the two above; the settings panel owns validation.
_PREHEAT_PRE_ALERT_MIN_C = 1
_PREHEAT_PRE_ALERT_MAX_C = 50


def _clamp_pre_alert_c(value: int) -> int:
    return max(_PREHEAT_PRE_ALERT_MIN_C, min(_PREHEAT_PRE_ALERT_MAX_C, int(value)))


class RoasterBridge:
    """Owns the shared RoasterState, the BLE controller, and the Artisan
    websocket server, and mediates all events flowing out to the UI.
    """

    # M10-2 (plan.md 3-2): 50C cooling auto-stop timing/debounce. Class
    # attributes rather than constructor parameters -- unlike
    # artisan_lost_timeout (a real per-bridge setting a caller might
    # legitimately want to configure), these are safety-tuning constants
    # that tests override via plain instance-attribute assignment (e.g.
    # `bridge._COOLING_AUTO_STOP_GRACE_S = 0.01`), which shadows the class
    # attribute without needing a dedicated constructor parameter for a
    # value production code never actually varies.
    #
    # Grace period: a brand-new cooling cycle can start with the last
    # stale/leftover low reading from *before* cooling began still sitting
    # in RoasterState -- without a grace period that could look like
    # "already at 50C" and fire the auto-stop instantly. Debounce count:
    # Antigravity review requirement -- a single noisy/glitched low
    # reading must never fire this on its own (thermal mass from a hot
    # drum full of beans means a premature auto-stop is a real safety
    # concern, not just an annoyance), so 3 *consecutive* qualifying
    # readings are required, with any higher reading in between resetting
    # the streak to 0.
    _COOLING_AUTO_STOP_GRACE_S: float = 10.0
    _COOLING_AUTO_STOP_DEBOUNCE_COUNT: int = 3

    def __init__(
        self,
        ui_events: "queue.Queue[ControllerEvent]",
        ws_host: str = "localhost",
        ws_port: int = 8080,
        artisan_lost_timeout: float = DEFAULT_ARTISAN_LOST_TIMEOUT_S,
        preheat_target_c: int = DEFAULT_PREHEAT_TARGET_C,
        cooling_auto_stop_c: int = DEFAULT_COOLING_AUTO_STOP_C,
        preheat_pre_alert_enabled: bool = DEFAULT_PREHEAT_PRE_ALERT_ENABLED,
        preheat_pre_alert_c: int = DEFAULT_PREHEAT_PRE_ALERT_C,
    ) -> None:
        self.ui_events = ui_events
        self.state = RoasterState()
        # The pre-alert setting lives on the controller (it checks every ET
        # frame); app.py passes the saved values in here, set_preheat_pre_alert
        # updates them live.
        self.controller = RoasterController(
            state=self.state,
            event_sink=self._emit,
            preheat_pre_alert_enabled=bool(preheat_pre_alert_enabled),
            preheat_pre_alert_c=_clamp_pre_alert_c(preheat_pre_alert_c),
        )
        self.ws_server = ArtisanWebSocketServer(
            state=self.state,
            command_sink=self.handle_artisan_command,
            host=ws_host,
            port=ws_port,
            on_client_change=self._on_artisan_client_change,
        )
        self._command_processor_task: Optional[asyncio.Task] = None
        self._temp_poll_task: Optional[asyncio.Task] = None
        self._ack_watchdog_task: Optional[asyncio.Task] = None

        # M9-4: overheat latch -- see _check_overheat.
        self._overheat_latched = False

        # M9-5: Artisan-disconnect-mid-roast watchdog -- see
        # _on_artisan_client_change/_artisan_lost_watchdog.
        self.artisan_lost_timeout = artisan_lost_timeout
        self._artisan_lost_task: Optional[asyncio.Task] = None

        # M10-1: user-configurable preheat target used by the outward
        # "PREHEAT" (no args) rewrite in handle_artisan_command below --
        # app.py injects the user's saved config/settings.py value here;
        # set_preheat_target() updates it live if the user changes it
        # while the bridge is already running/connected.
        self.preheat_target_c = preheat_target_c

        # M10-2: 50C cooling auto-stop bookkeeping -- see
        # _check_cooling_auto_stop/_reset_cooling_auto_stop.
        self.cooling_auto_stop_c = cooling_auto_stop_c
        self._cooling_since: Optional[float] = None
        self._cooling_below_threshold_count = 0
        self._cooling_stop_latched = False

    def _emit(self, event: ControllerEvent) -> None:
        """Push one event onto the UI-facing queue.

        Never raises: a full queue (the UI thread stalled/died) drops the
        event with a log line rather than blocking or crashing the
        background loop -- losing one status update is far preferable to
        stalling BLE/websocket processing.

        M9-4: every temperature event is also checked against the
        overheat guardrail here, since this is the single choke point
        every ControllerEvent (from RoasterController *and* RoasterBridge
        itself) already passes through -- no separate subscription needed.

        M10-2: the same choke point is used for the 50C cooling auto-stop
        check (_check_cooling_auto_stop), for the identical reason.

        M10-3 (plan.md C-1): a controller-originated "the BLE link just
        died unexpectedly" event is also handled right here, rather than
        via a separate subscription -- see
        _handle_unexpected_disconnect_cleanup's docstring.
        """
        if event.kind == "temperature":
            self._check_overheat(event)
            self._check_cooling_auto_stop(event.reading)
        if event.kind == "disconnected" and event.message == "unexpected_disconnect":
            self._handle_unexpected_disconnect_cleanup()
        try:
            self.ui_events.put_nowait(event)
        except queue.Full:
            logger.warning("UI event queue full; dropping event kind=%s", event.kind)

    def _send_hstop_sequence(self, also_cool: bool) -> None:
        """Queue HSTOP, and COTIME right behind it when `also_cool` is True.

        The single place that actually enqueues these wire commands for
        every hardware-safety trigger and manual "stop" entry point in
        this class. `_force_safety_cooling` (also_cool=True: DROP,
        OFF-during-preheat/roast, the overheat guardrail, the
        Artisan-lost watchdog, emergency stop) and `_force_hstop_only`
        (also_cool=False: OFF-during-cooling/idle, COOLING_STOP/
        stop_cooling()) both delegate here rather than duplicating the
        "add_command(...)" calls, so there's exactly one path enforcing
        the 150ms MIN_COMMAND_INTERVAL_S spacing (core/ble_controller.py's
        _write, a general rule applied uniformly to any two consecutive
        writes -- not special-cased here).

        M11 (plan.md 3-3, vendor-app BLE capture): the wire command that
        actually starts a cooling cycle is `COTIME`, not `COOLING` --
        `COOLING` never appeared in the vendor app's real BLE traffic at
        all and sending it produced no CL frames on real hardware. See
        claude.md 10 for the capture details.

        Queuing a fresh COTIME here also rearms M10-2's 50C auto-stop
        watchdog (_reset_cooling_auto_stop) -- a newly (re)started
        cooling cycle must get its own grace period and debounce count,
        not inherit whatever was left over from a previous one. HSTOP-only
        callers don't rearm here: COOLING_STOP/stop_cooling() rearm
        explicitly themselves (see their own docstrings) since stopping
        cooling, not (re)starting it, is what should reset the watchdog
        in that case.

        M11-follow-up (2026-08-26): bare `COTIME` (no argument) turned out
        to be unreliable on real hardware -- it takes a duration-in-seconds
        parameter (core/protocol.py's _SINGLE_VALUE_TWO_BYTE_COMMANDS), so
        this always sends `COTIME {_COTIME_DURATION_S}` now, never the bare
        token.

        M-notice-popup (2026-09-01, plan.md G): unlike `emergency_stop()`,
        Artisan's DROP/OFF safety net never sent `PREHEAT_STOP` -- a
        background preheat soak-retry task (core/ble_controller.py's
        `_run_preheat`) could keep resending HPSTART after this method's
        own HSTOP/COTIME, fighting the cooling it just started. Sending
        `PREHEAT_STOP` first, from this single shared entry point, closes
        that gap for every caller (DROP, OFF, overheat guardrail, the
        Artisan-lost watchdog, emergency stop) at once -- emergency_stop()'s
        own explicit PREHEAT_STOP call becomes a harmless, idempotent no-op
        once it already ran here.
        """
        self.controller.add_command("PREHEAT_STOP")
        self.controller.add_command("HSTOP")
        if also_cool:
            self.controller.add_command(f"COTIME {_COTIME_DURATION_S}")
            self._reset_cooling_auto_stop()
            # M-notice-popup (2026-09-01, plan.md B): the one place every
            # cooling-start path (DROP/OFF/overheat/Artisan-lost/emergency
            # stop) funnels through -- the "zombie cooling" advisory covers
            # all of them for free by living here rather than in each
            # individual caller.
            self._emit(ControllerEvent(kind="cooling_started_advisory"))

    def _force_safety_cooling(self, event_kind: str, code: Optional[str], message: str) -> None:
        """Force an HSTOP -> COTIME sequence and notify the UI.

        Shared by every hardware-safety trigger that needs the *full*
        stop-then-cool sequence: the DROP safety net and the
        OFF-during-preheat/roast safety net (M9-1/M10-2), the overheat
        guardrail (M9-4), the Artisan-disconnect-mid-roast watchdog
        (M9-5), and emergency stop (M9-6). See `_force_hstop_only` for the
        HSTOP-only sibling used when cooling is already running and
        must be stopped, not restarted.
        """
        self._send_hstop_sequence(also_cool=True)
        self._emit(ControllerEvent(kind=event_kind, code=code, message=message))

    def _force_hstop_only(self, event_kind: str, code: Optional[str], message: str) -> None:
        """Send HSTOP only (no COTIME) and notify the UI.

        M10-2 (plan.md 3-2): sibling of `_force_safety_cooling` for the
        real-hardware bug this milestone exists to fix. Used for OFF
        received while `state.session` is "cooling" or "idle"
        (defensive), and for the COOLING_STOP pushMessage token / the
        GUI's stop_cooling().

        M11 (plan.md 3-3): the original rationale recorded here --
        "re-sending COOLING while already cooling restarts the cycle" --
        was itself based on a wrong premise. Vendor-app BLE capture later
        confirmed `COOLING` was never a real wire command the genuine app
        sends at all; it simply never started a cooling cycle in the
        first place (no CL frames on real hardware). The actual
        cooling-start command is `COTIME`, and a bare `HSTOP` is what
        stops an in-progress cooling cycle (see claude.md 10) -- this
        method still exists to send exactly that HSTOP-only sequence, but
        for the corrected reason.
        """
        self._send_hstop_sequence(also_cool=False)
        self._emit(ControllerEvent(kind=event_kind, code=code, message=message))

    def _check_overheat(self, event: ControllerEvent) -> None:
        """Hardware safety guardrail (claude.md 8.4 / M9-4): ET or BT
        reaching 250C or above forces an immediate HSTOP -> COTIME plus a
        GUI alert (code="overheat_emergency").

        Latched (`_overheat_latched`) so a sustained overheat -- many
        consecutive frames at or above the threshold -- fires the safety
        sequence exactly once rather than flooding the command queue with
        redundant HSTOP/COTIME pairs. It rearms as soon as a reading
        comes back under the threshold, which is exactly the "냉각 진입/
        온도 정상화 후 재무장" (rearm after entering cooling / temperature
        normalizes) requirement -- COTIME bringing the temperature back
        down under 250C is what naturally rearms it, with no separate
        "are we cooling now" check needed.
        """
        reading = event.reading
        if reading is None:
            return
        if reading.value_celsius >= _OVERHEAT_THRESHOLD_C:
            if self._overheat_latched:
                return
            self._overheat_latched = True
            logger.error(
                "Overheat guardrail: %s reached %sC (>= %sC) -- forcing HSTOP -> COTIME.",
                reading.channel,
                reading.value_celsius,
                _OVERHEAT_THRESHOLD_C,
            )
            self._force_safety_cooling(
                "error", "overheat_emergency", f"{reading.channel}={reading.value_celsius}"
            )
        else:
            self._overheat_latched = False

    def _check_cooling_auto_stop(self, reading: Optional[TemperatureReading]) -> None:
        """50C cooling auto-stop, vendor-app-equivalent behavior (claude.md's
        hardware-safety spirit, plan.md 3-2/M10-2).

        Only "CL"-phase readings (the device's own cooling-cycle frames,
        see core/protocol.py's parse_temperature) are relevant here --
        anything else (None, or a PT/CT/HT reading) is ignored.

        Timing/debounce policy (see the class attributes' docstrings for
        *why*):
          1. `_cooling_since` is recorded (time.monotonic(), not the
             asyncio loop clock -- deliberately usable even if this were
             ever called from outside a running loop) the first time a CL
             frame is seen since the last rearm.
          2. Before `_COOLING_AUTO_STOP_GRACE_S` seconds have elapsed
             since then, no judgement is made at all either way.
          3. After the grace period, a reading at or under
             `cooling_auto_stop_c` increments a consecutive-hit counter;
             a reading above it resets that counter to 0 immediately,
             regardless of how long cooling has been running.
          4. `_COOLING_AUTO_STOP_DEBOUNCE_COUNT` consecutive qualifying
             readings fire the auto-stop exactly once (latched via
             `_cooling_stop_latched` until the next
             `_reset_cooling_auto_stop()` rearm).

        Firing sends HSTOP *only* -- never COTIME -- via
        `_force_hstop_only`; that's the entire point of this milestone's
        bug fix (re-sending COTIME here would restart the cooling cycle
        we're trying to end because it just reached ambient temperature).
        """
        if reading is None or reading.phase != "CL" or self._cooling_stop_latched:
            return

        now = time.monotonic()
        if self._cooling_since is None:
            self._cooling_since = now

        if reading.value_celsius > self.cooling_auto_stop_c:
            self._cooling_below_threshold_count = 0
            return

        if (now - self._cooling_since) < self._COOLING_AUTO_STOP_GRACE_S:
            # Too soon to trust this reading -- could be a stale value
            # left over from just before cooling began.
            return

        self._cooling_below_threshold_count += 1
        if self._cooling_below_threshold_count < self._COOLING_AUTO_STOP_DEBOUNCE_COUNT:
            return

        self._cooling_stop_latched = True
        logger.info(
            "Cooling auto-stop: %s reached %sC (<= %sC) for %s consecutive readings -- "
            "sending HSTOP only (never COTIME -- that would restart cooling).",
            reading.channel,
            reading.value_celsius,
            self.cooling_auto_stop_c,
            self._cooling_below_threshold_count,
        )
        self._force_hstop_only(
            "cooling_complete", None, f"{reading.channel}={reading.value_celsius}"
        )

    def _reset_cooling_auto_stop(self) -> None:
        """Rearm the 50C cooling auto-stop watchdog for the next cycle.

        Called from exactly the two places a fresh cooling cycle can
        begin (`_send_hstop_sequence(also_cool=True)`, covering every
        COTIME queued by a safety trigger -- including the literal
        "COOLING"/"OFF" tokens once they reach that branch below, M11)
        plus wherever cooling is deliberately stopped (COOLING_STOP /
        stop_cooling()) --
        without this, the watchdog would stay latched (or keep counting
        against a stale `_cooling_since`) forever after its first firing,
        which is exactly the "두 번째 쿨링부터 자동정지가 다시는 안
        발동하는 회귀" plan.md explicitly warns against.
        """
        self._cooling_since = None
        self._cooling_below_threshold_count = 0
        self._cooling_stop_latched = False

    async def stop_cooling(self) -> None:
        """Stop an in-progress cooling cycle without restarting it.

        M10-2 (plan.md 3-2): public, async entry point for the GUI's new
        "stop cooling" button -- the same kind of intentional exception
        to "no manual control widgets in the GUI" as emergency_stop
        (claude.md 8.5): a safety control, not a convenience one. Shares
        its actual logic with the "COOLING_STOP" pushMessage token
        (handle_artisan_command below) via `_do_stop_cooling` so Artisan
        and the GUI button always behave identically.

        Public/async so ui/main_window.py's button handler calls it via
        `worker.submit(bridge.stop_cooling())`, exactly like every other
        Artisan-command/safety entry point in this class -- add_command()
        and the rest of RoasterController's queue are only safe to touch
        from the background asyncio loop's own thread.
        """
        logger.info("Cooling-stop requested via GUI button -- forcing HSTOP only.")
        self._do_stop_cooling()

    def _do_stop_cooling(self) -> None:
        """Shared HSTOP-only-plus-rearm logic behind `stop_cooling()` and
        the "COOLING_STOP" pushMessage token. Split out as a plain
        synchronous method (rather than inlined in either caller) because
        handle_artisan_command is itself synchronous (it's ws_server's
        command_sink, called directly, never awaited) and so cannot call
        the async `stop_cooling()` coroutine without its own event-loop
        scheduling -- both callers instead delegate to this one shared,
        ordinary function call.
        """
        self._force_hstop_only("auto_cooling", None, _COOLING_STOP_TOKEN)
        self._reset_cooling_auto_stop()

    async def emergency_stop(self) -> None:
        """Emergency stop (claude.md 8.5 / M9-6): the one deliberate
        exception to "GUI has no manual roaster control widgets" -- a
        safety device is not a convenience control. Cancels any in-flight
        preheat (PREHEAT_STOP) and forces the same HSTOP -> COTIME
        sequence used by every other hardware-safety trigger in this
        class (DROP/OFF, overheat, Artisan-lost), so it's queued and
        BLE-written with the same 150ms-interval guarantee.

        Public and async on purpose: ui/main_window.py's emergency-stop
        button handler submits this coroutine via
        `worker.submit(bridge.emergency_stop())` rather than calling a
        private method (or a plain sync method) directly from the UI
        thread -- add_command()/the command queue are only safe to touch
        from the background asyncio loop's own thread, exactly like every
        other Artisan-command entry point in this class.

        M-notice-popup (2026-09-01, plan.md G): `_send_hstop_sequence`
        (called via `_force_safety_cooling` below) now sends its own
        `PREHEAT_STOP` first, unconditionally, for every safety trigger --
        this used to be the one caller that had to remember to do that
        itself; now it doesn't need to (a second, explicit call here would
        just be a redundant, harmless no-op, so it's been removed rather
        than left as clutter).
        """
        logger.warning("EMERGENCY STOP activated -- forcing PREHEAT_STOP, then HSTOP -> COTIME.")
        self._force_safety_cooling("error", "emergency_stop_activated", "")

    async def set_preheat_target(self, value: int) -> None:
        """Update the preheat target temperature (M10-1, plan.md 3-2).

        `handle_artisan_command` below rewrites a bare "PREHEAT" pushMessage
        into "PREHEAT {self.preheat_target_c}" -- this is how a user
        changing the target in the settings panel while the bridge is
        already running/connected takes effect immediately rather than
        only on the next launch. app.py wires this via
        `worker.submit(bridge.set_preheat_target(value))`.

        Public/async for the same reason as every other command-adjacent
        entry point in this class -- meant to be called from the UI
        thread via AsyncWorker.submit, never directly.

        The settings panel (UI layer) is responsible for real
        validation/user feedback on out-of-range input; this clamp to
        60-230C is only a last-resort defensive guard so a bad value can
        never end up written into a live PREHEAT command.
        """
        self.preheat_target_c = max(_PREHEAT_TARGET_MIN_C, min(_PREHEAT_TARGET_MAX_C, int(value)))

    async def set_cooling_auto_stop(self, value: int) -> None:
        """Update the 50C cooling auto-stop threshold (M10-1, plan.md 3-2).

        Same rationale/pattern as `set_preheat_target` above -- lets a
        user changing this in the settings panel while the bridge is
        already running/connected take effect immediately on
        `_check_cooling_auto_stop`'s next reading, rather than only on the
        next launch. app.py wires the saved config/settings.py value in
        via the constructor; ui/main_window.py wires live changes via
        `worker.submit(bridge.set_cooling_auto_stop(value))`.

        The settings panel is responsible for real validation/user
        feedback on out-of-range input; this clamp to 30-80C is only a
        last-resort defensive guard, identical in spirit to
        set_preheat_target's clamp.
        """
        self.cooling_auto_stop_c = max(
            _COOLING_AUTO_STOP_MIN_C, min(_COOLING_AUTO_STOP_MAX_C, int(value))
        )

    async def set_preheat_pre_alert(self, enabled: bool, delta: int) -> None:
        """Update the preheat pre-alert (alert once when ET reaches
        target - `delta` during a preheat) while the bridge is running.

        Same pattern as `set_cooling_auto_stop` above: ui/main_window.py
        calls it via `worker.submit(...)`, app.py passes the saved values
        through the constructor. Only updates two controller attributes --
        no command is queued and nothing is written to the roaster. `delta`
        is clamped to 1-50C as a last-resort guard.
        """
        self.controller.preheat_pre_alert_enabled = bool(enabled)
        self.controller.preheat_pre_alert_c = _clamp_pre_alert_c(delta)

    @property
    def preheat_pre_alert_enabled(self) -> bool:
        return self.controller.preheat_pre_alert_enabled

    @property
    def preheat_pre_alert_c(self) -> int:
        return self.controller.preheat_pre_alert_c

    def handle_artisan_command(self, command: str) -> None:
        """Route one Artisan `pushMessage` command to the BLE controller.

        This is ws_server's command_sink (wired in __init__ above) --
        every control command Artisan sends passes through here first.
        `command.strip().upper()` (`normalized` below) is used for every
        token comparison in this method, so leading/trailing whitespace
        and case never matter.

        M9-2 (claude.md 7.2/2): the real wire command is "DRAW", not
        "FAN" -- apply_fan_alias rewrites a leading "FAN" token before
        anything else touches the command, so a user's Artisan Air
        slider misconfigured as "FAN {}" still reaches the roaster.

        M10-2 (plan.md 3-2 -- supersedes M9-1's "DROP/OFF always get the
        same treatment" version, which is the real-hardware bug this
        milestone fixes): DROP unconditionally forces the full
        HSTOP -> COTIME sequence, same as before. OFF is now
        session-aware:
          - session in {"preheating", "roasting"}: same as DROP, force
            the full stop-then-cool sequence (claude.md 7.2/1: a bare
            cooling-start command skips the "stop roasting" step and can
            leave the heater on with beans already dropped).
          - session == "cooling": cooling is already running -- send
            HSTOP *only*. Re-sending COTIME here would restart the cycle
            instead of stopping it (claude.md 10) -- COTIME is a "begin
            cooling" command, not an idempotent "ensure cooling" one.
          - session == "idle": defensively HSTOP only (nothing to cool
            down from; COTIME here would just start an unwanted cycle).

        New virtual token "COOLING_STOP" (also reachable from the GUI via
        stop_cooling()): session-independent, always HSTOP only -- shares
        `_do_stop_cooling` with stop_cooling() so both behave identically.

        M11 (plan.md 3-3): the literal token "COOLING" -- which used to
        pass straight through to the wire unchanged, back when it was
        believed to be a real, correct wire command -- now joins OFF's
        session-aware branch above instead of its own passthrough branch.
        Vendor-app BLE capture confirmed "COOLING" is not a real wire
        command at all (it never appears in the genuine app's traffic;
        sending it produced no CL frames on real hardware -- see
        claude.md 10), so there is no longer a legitimate reason for it
        to reach the wire verbatim. Keeping it recognized here (rather
        than just dropping it) is a defensive measure for any leftover
        old-style Artisan config that still has a raw "COOLING" wired
        into an Events button -- it now gets the same safe treatment as
        "OFF" rather than silently doing nothing useful on the wire.
        The log line records which literal token arrived (`command`)
        even though "OFF" and "COOLING" now share one branch below.

        Outward "PREHEAT" rewrite (M10-1): a bare "PREHEAT" (no
        arguments, exact match -- deliberately `==`, not `.startswith`,
        so this can never fire for "PREHEAT_STOP" or an already-complete
        "PREHEAT 200") is rewritten to
        "PREHEAT {self.preheat_target_c}" before being queued. Left
        untouched otherwise: `core/protocol.py`'s parse_preheat_request
        would otherwise choke on an argument-less "PREHEAT" (len(parts) <
        2), which used to mean a bare "PREHEAT" pushMessage silently sent
        literal ASCII b"PREHEAT" to the wire -- not a real command.
        """
        command = apply_fan_alias(command)
        normalized = command.strip().upper()

        if normalized == "DROP":
            logger.info(
                "Artisan sent %r -- forcing HSTOP -> COTIME for roaster safety (drop/off safety net).",
                command,
            )
            self._force_safety_cooling("auto_cooling", None, normalized)
            return

        # M11 (plan.md 3-3): the literal "COOLING" token joins OFF's
        # session-aware branch here -- see this method's docstring for
        # why "COOLING" no longer gets its own direct-passthrough branch.
        # `command` (not `normalized`) is logged so the log line always
        # shows which literal token actually arrived, even though both
        # tokens share this one branch.
        if normalized in ("OFF", "COOLING"):
            if self.state.session in ("preheating", "roasting"):
                logger.info(
                    "Artisan sent %r during session=%s -- forcing HSTOP -> COTIME for roaster "
                    "safety (drop/off safety net).",
                    command,
                    self.state.session,
                )
                self._force_safety_cooling("auto_cooling", None, normalized)
            else:
                logger.info(
                    "Artisan sent %r during session=%s -- forcing HSTOP only (cooling must not "
                    "be restarted; idle is a defensive no-op).",
                    command,
                    self.state.session,
                )
                self._force_hstop_only("auto_cooling", None, normalized)
            return

        if normalized == _COOLING_STOP_TOKEN:
            logger.info("Artisan sent %r -- forcing HSTOP only (cooling-stop, not restart).", command)
            self._do_stop_cooling()
            return

        if normalized == "PREHEAT":
            rewritten = f"PREHEAT {self.preheat_target_c}"
            logger.info("Artisan sent bare %r -- rewriting to %r.", command, rewritten)
            self.controller.add_command(rewritten)
            return

        self.controller.add_command(command)

    # --- M9-5: Artisan-disconnect-mid-roast safety cooling ----------------------

    def _on_artisan_client_change(self, client_count: int) -> None:
        """ws_server's on_client_change callback (subscribed in __init__).

        Called synchronously, from inside the background asyncio loop,
        every time an Artisan websocket client connects or disconnects.
        Only relevant while a roasting session (RoasterState.session ==
        "roasting") is active -- claude.md 8.2's safety net exists
        because a roast left running with nobody driving it via Artisan
        is a fire-safety concern, not because losing Artisan matters at
        any other time.
        """
        if client_count > 0:
            # (Re)connected -- cancel any pending safety-cooling timer.
            # Deliberately keeps the reference in self._artisan_lost_task
            # (rather than clearing it to None right away) until it
            # actually finishes cancelling -- asyncio only guarantees a
            # fire-and-forget task survives to completion while something
            # still holds a reference to it; dropping it immediately here
            # risks a "Task was destroyed but it is pending!" warning.
            if self._artisan_lost_task is not None and not self._artisan_lost_task.done():
                self._artisan_lost_task.cancel()
            return
        if self.state.session != "roasting":
            return
        if self._artisan_lost_task is None or self._artisan_lost_task.done():
            self._artisan_lost_task = asyncio.create_task(self._artisan_lost_watchdog())

    async def _artisan_lost_watchdog(self) -> None:
        """Wait `artisan_lost_timeout` seconds; if not cancelled by a
        reconnect in the meantime, force the HSTOP -> COTIME safety
        sequence and warn the UI (code="artisan_lost_safety_cooling").
        """
        try:
            await asyncio.sleep(self.artisan_lost_timeout)
        except asyncio.CancelledError:
            return
        logger.warning(
            "No Artisan client connected for %ss during an active roast -- "
            "forcing HSTOP -> COTIME for safety.",
            self.artisan_lost_timeout,
        )
        self._force_safety_cooling("error", "artisan_lost_safety_cooling", "")

    # --- scanning ------------------------------------------------------------

    async def scan(self, timeout: float = 5.0) -> List[DeviceInfo]:
        """Scan for roaster-like BLE devices and report the result to the UI.

        scan_for_devices already logs discovery progress to the console/log
        file (core/ble_controller.py). A scan failure here (no Bluetooth
        adapter, adapter powered off, OS permission denial, etc.) is caught
        so a bad environment can never hang or crash the GUI -- it's logged
        and reported to the UI as an empty result plus an error event.

        Review-board requirement (M7): Bluetooth-off/unavailable is common
        enough to deserve its own branch -- BleakBluetoothNotAvailableError
        gets a specific, friendly, bilingual log line and an error event
        with code="bluetooth_unavailable" (which ui/main_window.py
        translates for display); anything else falls back to a generic
        message.
        """
        try:
            devices = await scan_for_devices(timeout=timeout)
        except BleakBluetoothNotAvailableError as exc:
            logger.error(bilingual("error.bluetooth_unavailable"))
            logger.debug("Underlying BleakBluetoothNotAvailableError: %s", exc)
            self._emit(ControllerEvent(kind="error", code="bluetooth_unavailable", message=str(exc)))
            self._emit(ControllerEvent(kind="scan_result", devices=[]))
            return []
        except Exception as exc:
            logger.error("BLE scan failed: %s", exc)
            self._emit(ControllerEvent(kind="error", message=str(exc)))
            self._emit(ControllerEvent(kind="scan_result", devices=[]))
            return []
        self._emit(ControllerEvent(kind="scan_result", devices=devices))
        return devices

    # --- BLE connection lifecycle ----------------------------------------------

    async def connect(self, address: str) -> bool:
        """Connect to the roaster at `address` and start draining its command queue.

        The command_processor task is what turns Artisan `pushMessage`
        commands (queued via RoasterController.add_command, wired as
        ws_server's command_sink) into actual BLE writes -- it must be
        running whenever we're connected, regardless of whether the
        Artisan websocket server has been started yet.

        M9-3: the HPTEMP auto-poll task is started here too ("연결 시
        시작") -- it needs the same connected lifetime as the command
        processor so ET/BT show up in the GUI/Artisan even before any
        session (HPSTART/HSTART) has been opened.
        """
        connected = await self.controller.connect(address)
        if connected:
            if self._command_processor_task is None:
                self._command_processor_task = asyncio.create_task(self.controller.command_processor())
            if self._temp_poll_task is None:
                self._temp_poll_task = asyncio.create_task(self.controller.temperature_poll_loop())
            if self._ack_watchdog_task is None:
                self._ack_watchdog_task = asyncio.create_task(self.controller.ack_watchdog_loop())
        return connected

    async def disconnect(self) -> None:
        """Disconnect from the roaster and stop draining its command queue."""
        await self.controller.disconnect()
        await self._cancel_task("_command_processor_task")
        await self._cancel_task("_temp_poll_task")
        await self._cancel_task("_ack_watchdog_task")
        # M9-5: no BLE link means the Artisan-lost watchdog has nothing
        # left to protect -- drop any pending timer along with everything
        # else that's connection-scoped.
        await self._cancel_task("_artisan_lost_task")

    def _handle_unexpected_disconnect_cleanup(self) -> None:
        """React to the controller's own "unexpected_disconnect" event
        (M10-3, plan.md C-1) -- called from `_emit` above the moment that
        exact (kind="disconnected", message="unexpected_disconnect")
        event is seen, which is the same event
        `core/ble_controller.py::_handle_unexpected_disconnect` already
        raises for a roaster that just vanished mid-roast.

        Mirrors what `disconnect()` above already tears down for a clean,
        requested disconnect -- without this, a BLE link dropping
        unexpectedly used to leave `_temp_poll_task`/`_artisan_lost_task`
        running against a connection that no longer exists (the former
        would just keep calling `add_command("HPTEMP")` into a queue
        nothing drains once command_processor's own is_connected guard
        starts dropping everything; the latter could still fire a
        redundant safety-cooling sequence for a roast that's already
        moot). `RoasterState.session` is also reset to "idle" (via
        `reset_session()`) and every latched/timed safety-state flag this
        class owns is cleared, so a later reconnect starts from a clean
        slate instead of the watchdogs misjudging based on stale state
        left over from before the drop.

        `_emit` is a synchronous method (bleak's disconnected_callback
        calls it directly, not as a coroutine), but `_cancel_task` is
        async -- so cancellation is scheduled via `asyncio.create_task`
        rather than awaited here. Both tasks are independent (one
        exception in one cancellation must not skip the other), which is
        why each gets its own scheduled task rather than one wrapping
        coroutine that awaits both in sequence.
        """
        self.state.reset_session()
        self._overheat_latched = False
        self._reset_cooling_auto_stop()
        asyncio.create_task(self._cancel_task("_temp_poll_task"))
        asyncio.create_task(self._cancel_task("_ack_watchdog_task"))
        asyncio.create_task(self._cancel_task("_artisan_lost_task"))

    # --- Artisan websocket server lifecycle -------------------------------------

    async def start_server(self) -> None:
        """Start the Artisan websocket server, if not already running.

        Review-board requirement (M7): binding a port already taken by
        another process (this app already running, or an unrelated
        program) raises OSError from the underlying socket bind -- caught
        here so it can never crash the process. We used to optimistically
        emit "server_started" right after scheduling the serve task,
        before it had actually bound anything; now we `await` the real
        bind (ws_server.start()) first, so a bind failure is caught
        before any misleading "started" event goes out, and a bilingual
        friendly message is logged plus a translatable error event
        (code="ws_port_in_use") is emitted instead.
        """
        if self.ws_server.is_running:
            return
        try:
            await self.ws_server.start()
        except OSError as exc:
            logger.error(bilingual("error.ws_port_in_use", port=self.ws_server.port))
            logger.debug("Underlying OSError binding port %s: %s", self.ws_server.port, exc)
            self._emit(
                ControllerEvent(kind="error", code="ws_port_in_use", message=str(self.ws_server.port))
            )
            return
        self._emit(
            ControllerEvent(
                kind="server_started",
                message=f"{self.ws_server.host}:{self.ws_server.port}",
            )
        )

    async def stop_server(self) -> None:
        """Stop the Artisan websocket server, if running."""
        if not self.ws_server.is_running:
            return
        await self.ws_server.stop()
        self._emit(ControllerEvent(kind="server_stopped"))

    # --- shutdown --------------------------------------------------------------

    async def shutdown(self) -> None:
        """Tear down both the BLE connection and the websocket server.

        Called once from app.py (M6) when the GUI is closing, before
        AsyncWorker.stop() tears down the event loop itself.
        """
        await self.disconnect()
        await self.stop_server()

    async def _cancel_task(self, attr_name: str) -> None:
        task: Optional[asyncio.Task] = getattr(self, attr_name)
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        setattr(self, attr_name, None)
