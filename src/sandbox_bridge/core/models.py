"""Shared data models used across core.protocol, core.ble_controller,
core.ws_server, and core.bridge.

Plain dataclasses only -- no asyncio, no bleak, no websockets imports here,
so this module stays trivially importable and testable from anywhere,
including the GUI layer (read-only) and unit tests (no hardware needed).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class TemperatureReading:
    """A single parsed temperature sample from one BLE notification frame.

    channel: "ET" (environment) or "BT" (bean) -- matches Artisan's schema.
    phase: the raw 2-letter device phase prefix ("PT", "CT", "CL", "HT").
    value_celsius: parsed integer Celsius value. May legitimately be 0
        (e.g. before a sensor has produced its first real reading) --
        whether to treat 0 as "not yet valid" is a stateful policy decision
        for the caller (core/ble_controller.py), not this data class.
    """

    channel: str
    phase: str
    value_celsius: int


@dataclass
class DeviceInfo:
    """A BLE device discovered by a scan (used by ui/device_panel.py, M2/M5)."""

    address: str
    name: str = ""


@dataclass
class ControllerEvent:
    """A lifecycle/data event flowing from the Core layer to the UI layer.

    Raised by RoasterController (core/ble_controller.py) for BLE-level
    events, and by RoasterBridge (core/bridge.py, M4) for bridge-level
    events (scan results, websocket server start/stop). core/bridge.py's
    `_emit` is the single place these get pushed onto the thread-safe
    queue.Queue that ui/main_window.py drains via root.after() (see
    claude.md's mandated queue + after() thread-safety pattern).

    kind: one of "connected", "disconnected", "error", "temperature",
        "preheat_target_reached" (M10-1), "preheat_started" (a new preheat
        cycle just began -- the UI clears any preheat notice left over
        from the previous batch), "preheat_pre_alert" (ET reached the
        user's "N degrees before target" threshold during a preheat, at
        most once per preheat), "roast_started" (an HSTART/CHARGE command
        was processed and the preheat is over -- the UI clears its
        preheat notices; emitted even if the HSTART write itself is
        dropped because the link is down), "preheat_ended" (the preheat
        ended without CHARGE -- PREHEAT_STOP, emergency stop, disconnect,
        timeout or an aborted soak; the UI clears its preheat notices so a
        stale "load the beans" message doesn't outlive the preheat),
        "reconnected" (M12),
        "ack_recovered" (M-ack-detection, 2026-09-01: a HEAT/DRAW/DRUM ack
        arrived after a "ble_command_unacknowledged" warning had latched --
        the mirror-image recovery signal to "reconnected", but for a
        connection that never actually dropped) (from RoasterController),
        or "scan_result", "server_started", "server_stopped",
        "auto_cooling", "cooling_complete" (M10-2), "cooling_started_advisory"
        (M-notice-popup, 2026-09-01: emitted from the single shared
        `_send_hstop_sequence(also_cool=True)` entry point every time a
        cooling cycle is started -- covers DROP/OFF/overheat/Artisan-lost/
        emergency-stop uniformly; the UI shows a pop-up telling the user to
        listen for the fan, since the software cannot itself confirm the
        roaster executed COTIME -- claude.md 12.3) (from RoasterBridge).
    message: human-readable detail. For most events this is raw text
        (exception message, device address, "host:port"). For kind ==
        "error" with a recognized `code`, this instead holds whatever
        raw parameter that error's translation needs to format itself
        (e.g. code="ws_port_in_use" -> message is the port number as a
        string) -- see ui/main_window.py's _handle_event for the mapping.
        For kind == "preheat_target_reached" and kind == "preheat_started",
        message is the running preheat's target temperature (as a string).
        For kind == "preheat_pre_alert", message is the threshold
        temperature (target minus the configured N, as a string). For
        kind == "roast_started", message is empty. For kind ==
        "reconnected", message is the reconnected device's address.
        For kind == "disconnected", message distinguishes *why*:
        "clean_disconnect" (user/app requested it -- no reaction needed),
        "reconnect_pending" (M12: the link just dropped unexpectedly and
        an automatic reconnect attempt is in progress -- only the GUI's
        connected indicator should react; core/bridge.py's session/latch
        cleanup deliberately does NOT key off this one, so a roast in
        progress survives a successful reconnect untouched), or
        "unexpected_disconnect" (M12: the reconnect window in
        core/ble_controller.py's _reconnect_loop expired without success
        -- this is the one core/bridge.py's _handle_unexpected_disconnect_cleanup
        listens for, since control is now genuinely, not just
        transiently, lost).
    code: set on kind == "error" for a small set of recognized,
        translatable failure reasons (review-board requirement, M7):
        "bluetooth_unavailable", "ws_port_in_use", and (M9, claude.md
        section 8's hardware safety covenant) "overheat_emergency"
        (ET/BT >= 250C forced an HSTOP -> COTIME) and
        "artisan_lost_safety_cooling" (Artisan's websocket client was
        gone for too long mid-roast, same forced sequence),
        "emergency_stop_activated" (M9-6, claude.md 8.5: the user pressed
        the GUI's emergency stop button), "preheat_timeout" (M10-1:
        the preheat target was not reached within the configured
        timeout), "ble_reconnecting" (M12: the link just dropped and an
        automatic reconnect attempt has started -- message is the retry
        window length in seconds), "ble_reconnect_failed" (M12: the
        retry window expired -- message is the address that couldn't be
        reconnected to; this is the real-hardware-verified case where the
        roaster's own Bluetooth stack, not the bridge, is the likely
        culprit -- claude.md 8.3), and "ble_command_unacknowledged"
        (M-ack-detection, 2026-09-01: `ack_miss_debounce_count` consecutive
        HEAT/DRAW/DRUM commands in a row got no XAOK/XBOK/XDOK ack within
        `ack_timeout` -- `is_connected` is still True here, so this is
        deliberately a distinct code from the ble_reconnect* family; see
        "ack_recovered" above for the matching recovery signal). None for
        an unclassified/unexpected error, in which case the UI falls back
        to showing `message` as-is.
    reading: populated only for kind == "temperature".
    devices: populated only for kind == "scan_result".
    """

    kind: str
    message: str = ""
    code: Optional[str] = None
    reading: Optional[TemperatureReading] = None
    devices: Optional[List[DeviceInfo]] = None


# M9-3: session state inferred from two independent signals -- which wire
# command the bridge last sent, and which phase prefix the device is
# actually streaming back (claude.md 6.2's device-side session state
# machine). Either signal is allowed to move the state forward on its
# own (a command_sent update reflects intent immediately; a phase update
# reflects the device's own confirmation once frames start/stop
# streaming) -- whichever happens most recently wins, since both are
# just different vantage points on the same underlying session.
#
# "HT" (HPTEMP's poll reply, see protocol.py's _PHASE_ASCII) is
# deliberately absent from _PHASE_SESSION: polling for a temperature
# outside of a session must not be mistaken for entering one.
#
# M11 (plan.md 3-3, claude.md 10): "COTIME", not "COOLING", is the real
# wire command that starts a cooling cycle -- confirmed via vendor-app
# BLE capture ("COOLING" never appears in the genuine app's traffic and
# produced no CL frames on real hardware). The optimistic session-update
# design (M9-3) is unchanged: this dict still maps the outgoing command
# token, sent, to the session it puts the device into.
_COMMAND_SESSION = {
    "HPSTART": "preheating",
    "HSTART": "roasting",
    "HSTOP": "idle",
    "COTIME": "cooling",
}
_PHASE_SESSION = {
    "PT": "preheating",
    "CT": "roasting",
    "CL": "cooling",
}


@dataclass
class RoasterState:
    """Aggregated live roaster state, serialized into the Artisan websocket
    response's `data` object.

    Review-board feedback item 1: et_ror / bt_ror are schema-compatibility
    placeholders only. This project deliberately does NOT compute
    Rate-of-Rise -- Artisan already applies its own RoR filtering
    internally, and showing a second, differently-smoothed RoR number in
    this app's GUI would just confuse the user. These two fields exist
    purely so the JSON shape sent to Artisan matches what the reference
    implementation produces; nothing in this codebase ever computes a
    non-zero value for them, and the GUI never reads them.

    session (M9-3, claude.md 6.2): one of "idle" / "preheating" /
    "roasting" / "cooling" -- the R1 firmware only reacts to HEAT/DRAW/
    DRUM actuator commands while inside an active HPSTART/HSTART session,
    so the bridge needs to know which session it's in for its own safety
    logic (e.g. M9-5's "roasting session lost its Artisan client" watchdog
    only arms during "roasting"). Updated via note_command()/note_phase()
    below -- never touched directly by callers.
    """

    et: Optional[int] = None
    bt: Optional[int] = None
    et_ror: float = 0.0  # placeholder only -- see class docstring, never computed
    bt_ror: float = 0.0  # placeholder only -- see class docstring, never computed
    status: str = ""
    session: str = "idle"

    def apply_reading(self, reading: TemperatureReading) -> None:
        """Update ET or BT from a parsed reading. Does not touch RoR fields."""
        if reading.channel == "ET":
            self.et = reading.value_celsius
        elif reading.channel == "BT":
            self.bt = reading.value_celsius

    def note_command(self, command: str) -> None:
        """Update `session` from the leading token of an outgoing wire command.

        Called by core/ble_controller.py right before a command actually
        gets encoded/written -- commands with no session meaning (HEAT,
        DRAW, DRUM, LIGHT, HPTEMP, ...) are simply not in
        `_COMMAND_SESSION` and leave `session` untouched.
        """
        token = command.strip().split(None, 1)[0].upper() if command.strip() else ""
        new_session = _COMMAND_SESSION.get(token)
        if new_session is not None:
            self.session = new_session

    def note_phase(self, phase: str) -> None:
        """Update `session` from an incoming notification frame's phase prefix.

        Called by core/ble_controller.py's notification handler for every
        recognized frame (see core/protocol.py's parse_temperature) --
        "HT" (HPTEMP's own poll reply) is intentionally not in
        `_PHASE_SESSION`, so polling never looks like starting a session.
        """
        new_session = _PHASE_SESSION.get(phase)
        if new_session is not None:
            self.session = new_session

    def reset_session(self) -> None:
        """Force `session` back to "idle" (M10-3, plan.md C-1): called by
        core/bridge.py when the BLE link drops unexpectedly. Whatever
        session was active no longer reflects reality once the link is
        gone, so this is a deliberate direct write rather than routing
        through note_command()/note_phase() (which infer session from a
        command/frame that did not happen here)."""
        self.session = "idle"

    def to_artisan_data(self) -> dict:
        """Serialize to the `data` sub-object of the Artisan websocket response.

        Matches the reference server's response schema exactly (ET, BT,
        ET_ror, BT_ror, status) so Artisan's websocket device driver needs
        no changes on its end.
        """
        return {
            "ET": self.et,
            "BT": self.bt,
            "ET_ror": self.et_ror,
            "BT_ror": self.bt_ror,
            "status": self.status,
        }
