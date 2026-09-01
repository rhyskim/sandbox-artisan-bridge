"""Pure BLE wire-protocol logic for the Sandbox Smart R1 roaster.

Ported and refactored from the reference implementation
(jzarca01/artisan-sandboxsmart, src/artisan_sandboxsmart/controller.py and
config.py). Every function in this module operates only on
bytes/str/int -- no bleak, no asyncio, no I/O -- so the wire protocol can
be fully unit-tested (see tests/test_protocol.py) without a physical
roaster or a Bluetooth adapter. BLE I/O (scan, connect, write, subscribe)
lives in core/ble_controller.py (milestone M2), which calls into this
module rather than duplicating protocol knowledge.
"""

from __future__ import annotations

from sandbox_bridge.core.models import TemperatureReading

# --- BLE characteristic UUIDs (unchanged from the reference implementation) ---
NOTIFY_UUID = "0000ffa1-0000-1000-8000-00805f9b34fb"
CONTROL_UUID = "0000ffa0-0000-1000-8000-00805f9b34fb"

# Immediate hard-stop command sent on disconnect/EXIT. ASCII "HSTOP".
HSTOP_COMMAND = bytes([0x48, 0x53, 0x54, 0x4F, 0x50])

# Phase prefixes as they appear at the start of a notification frame's hex
# string (data.hex()), mapped to which logical channel they carry (ET/BT)
# and which hex-character slice holds the temperature value. Byte layout
# and prefixes are unchanged from the reference controller.py.
_PHASE_ASCII = {
    "5054": "PT",  # Preheating
    "4354": "CT",  # Roasting (bean temp)
    "434c": "CL",  # Cooling
    "4854": "HT",
}
_PHASE_CHANNEL = {
    "5054": "ET",
    "4354": "BT",
    "434c": "ET",
    "4854": "ET",
}
_PHASE_VALUE_SLICE = {
    "5054": slice(8, 12),
    "4354": slice(8, 12),
    "434c": slice(8, 12),
    "4854": slice(4, 8),
}


def has_numbers(text: str) -> bool:
    """True if `text` contains at least one digit character."""
    return any(char.isdigit() for char in text)


def parse_temperature(data: bytes) -> TemperatureReading | None:
    """Parse a raw BLE notification frame into a TemperatureReading.

    Returns None if the frame doesn't start with a recognized phase prefix
    (e.g. an ack/status frame that carries no temperature, or noise).

    Note: the device can send a 0 reading before a sensor has stabilized;
    this function returns it as-is. Deciding whether a 0 reading is "not
    yet valid" is a stateful policy left to the caller (ble_controller.py),
    not this stateless parser.
    """
    hex_frame = data.hex()
    for prefix, ascii_phase in _PHASE_ASCII.items():
        if hex_frame.startswith(prefix):
            value_slice = _PHASE_VALUE_SLICE[prefix]
            temp_hex = hex_frame[value_slice]
            try:
                value = int(temp_hex, 16)
            except ValueError:
                return None
            return TemperatureReading(
                channel=_PHASE_CHANNEL[prefix],
                phase=ascii_phase,
                value_celsius=value,
            )
    return None


# M11-follow-up (2026-08-26 real-hardware finding): unlike HEAT/DRAW/DRUM/LIGHT
# (percentage-style actuator commands, always a single byte in [0, 100]),
# `COTIME <seconds>` takes a cooling-duration parameter that can exceed 100
# (observed vendor-app response value: 3600). It is the one single-value
# command on this device that needs 2-byte encoding instead of the 1-byte
# clamp. Named explicitly (not inferred from the value) so a genuine
# actuator command can never silently escape the 0-100 safety clamp just
# because a caller passed a value over 100.
# M11-follow-up (2026-08-26 real-hardware finding): unlike HEAT/DRAW/DRUM/LIGHT
# (percentage-style actuator commands, always a single byte in [0, 100]),
# `COTIME <seconds>` takes a cooling-duration parameter that can exceed 100
# (observed vendor-app response value: 3600). It is the one single-value
# command on this device that needs 2-byte encoding instead of the 1-byte
# clamp. Named explicitly (not inferred from the value) so a genuine
# actuator command can never silently escape the 0-100 safety clamp just
# because a caller passed a value over 100.
#
# A same-day 1-byte-encoding experiment (COTIME as a plain [0,100] value)
# was tried and reverted: a controlled door-open/close retest showed CL
# frames did NOT reliably follow either encoding, so the encoding itself
# was not the deciding factor -- reverted to the 2-byte encoding backed by
# the reference repo's GitHub issue #5 example ("COTIME 3600").
_SINGLE_VALUE_TWO_BYTE_COMMANDS = frozenset({"COTIME"})


def encode_simple_command(parameter: str, *values: str) -> bytes:
    """Encode a roaster command as an ASCII parameter plus value bytes.

    Wire format (ported from `send_command` in the reference controller.py):
      - no values                      -> ASCII parameter only,
                                           e.g. encode_simple_command("LIGHT") -> b"LIGHT"
      - one value, integer in [0, 100] -> parameter + 1 raw byte,
                                           e.g. encode_simple_command("HEAT", "80") -> b"HEAT" + bytes([80])
      - one value, `COTIME` only       -> parameter + 1 value as a 2-byte
                                           big-endian integer (see
                                           _SINGLE_VALUE_TWO_BYTE_COMMANDS above),
                                           e.g. encode_simple_command("COTIME", "3600")
                                           -> b"COTIME" + (3600).to_bytes(2, "big")
      - two or more values             -> parameter + each value as a 2-byte
                                           big-endian integer,
                                           e.g. encode_simple_command("HPSTART", "1200", "200")
                                           -> b"HPSTART" + (1200).to_bytes(2, "big") + (200).to_bytes(2, "big")

    Deviation from upstream: the reference implementation has a latent bug
    where a single *non-numeric* value falls through to `command += ' '`
    (bytes += str), which raises TypeError under Python 3. That branch is
    unreachable in real use -- every single-value command on this device
    (heat/fan/drum/light) is numeric 0-100 -- so rather than reproduce the
    bug, this port raises a clear ValueError for invalid input instead.
    """
    command = parameter.encode("ascii")
    if not values:
        return command

    if len(values) == 1:
        # Artisan's Slider events always send numeric values as floats
        # (e.g. "92.0"), so parse as float before truncating to int --
        # int() alone raises ValueError on a string with a decimal point.
        value_int = int(float(values[0]))  # ValueError here for non-numeric input, see docstring
        if parameter.upper() in _SINGLE_VALUE_TWO_BYTE_COMMANDS:
            if not (0 <= value_int <= 0xFFFF):
                raise ValueError(
                    f"Single-value command {parameter!r} requires 0-65535, got {value_int}"
                )
            return command + value_int.to_bytes(2, byteorder="big")
        if not (0 <= value_int <= 100):
            raise ValueError(
                f"Single-value command {parameter!r} requires 0-100, got {value_int}"
            )
        return command + bytes([value_int])

    for value in values:
        command += int(float(value)).to_bytes(2, byteorder="big")
    return command


def encode_command_string(command: str) -> bytes:
    """Encode a raw command string as received from Artisan's `pushMessage`.

    Mirrors the string-routing branch of `process_command`: if the command
    contains a digit, the first whitespace-separated token is the
    parameter and the rest are values (e.g. "HEAT 80" ->
    encode_simple_command("HEAT", "80")); otherwise the whole string is an
    ASCII-only command with no values (e.g. "COOLING", "LIGHT").

    Tuple-based PREHEAT commands and raw bytes/bytearray commands are
    stateful (they spawn a monitoring task / bypass encoding entirely) and
    are handled by ble_controller.py (M2) -- see parse_preheat_request for
    the pure parsing half of PREHEAT.
    """
    if has_numbers(command):
        parameter, *values = command.split(" ")
        return encode_simple_command(parameter, *values)
    return encode_simple_command(command)


def apply_fan_alias(command: str) -> str:
    """Rewrite a leading "FAN" token to the roaster's real wire command "DRAW".

    claude.md 6.1 (confirmed against DEBUG.md in the reference repo):
    the R1's actual air-speed wire command is `DRAW` -- `FAN` does not
    exist as a device command at all. The reference implementation's
    Artisan Events config (and earlier drafts of this project's own docs)
    used "FAN {}" for the Air slider, which the device silently ACKs as
    an unrecognized command; it never becomes an ignored "OK" instead of
    a hard error, so this only shows up experientially as "the fan slider
    doesn't do anything." Rather than requiring every user to notice this
    and edit their Artisan slider config, the bridge accepts "FAN" as a
    tolerated alias and rewrites it before encoding.

    Matches only when the *first* whitespace-separated token is exactly
    "FAN" (case-insensitive) -- a substring match would false-positive on
    a hypothetical future command like "FANCY" (mirrors the exact-token
    -match principle already used for the DROP/OFF safety net in
    core/bridge.py). Non-"FAN" commands (including "DRAW ...") pass
    through completely unchanged -- this function never allocates a new
    string unless it actually needs to.

    Examples:
        apply_fan_alias("FAN 40")   -> "DRAW 40"
        apply_fan_alias("FAN 40.0") -> "DRAW 40.0"  (Artisan sends floats)
        apply_fan_alias("FANCY 40") -> "FANCY 40"   (no false positive)
        apply_fan_alias("DRAW 40")  -> "DRAW 40"    (already correct)
    """
    stripped = command.strip()
    if not stripped:
        return command
    parts = stripped.split(None, 1)
    if parts[0].upper() != "FAN":
        return command
    if len(parts) == 1:
        return "DRAW"
    return f"DRAW {parts[1]}"


# M-ack-detection (2026-09-01, plan.md): confirmed via genuine-app BLE
# capture (claude.md 12.4) by matching command -> response pairs 1:1 in a
# real roasting session (45/45 matched, zero misses across a 64-minute
# connection) -- these are the *only* three ACK frames the device is known
# to send, one per actuator command. Pure ASCII, no value bytes, so an
# exact-bytes match (not a prefix, unlike parse_temperature's phase
# prefixes) is both correct and sufficient.
_ACK_TOKEN_FOR_FRAME = {
    b"XAOK": "HEAT",
    b"XBOK": "DRAW",
    b"XDOK": "DRUM",
}


def parse_ack(data: bytes) -> str | None:
    """Return the actuator token ("HEAT"/"DRAW"/"DRUM") a notification
    frame acknowledges, or None if it isn't one of the three known ACK
    frames.

    A frame this returns None for isn't necessarily garbage -- it may
    well be a temperature frame parse_temperature() already handles, or
    one of the other frame types seen in genuine-app captures but not yet
    decoded (CRACK/CROK, the F0-F4/R0-R4/D0 profile-upload chunks, the
    H2OK-H6OK2 handshake -- claude.md 12.4) -- this function only ever
    claims the three frames it actually knows.
    """
    return _ACK_TOKEN_FOR_FRAME.get(bytes(data))


def parse_preheat_request(command: str) -> tuple | None:
    """Parse a "PREHEAT ..." command string into its structured form.

    Mirrors the PREHEAT branch of `add_command`. Returns
    ("PREHEAT", target_temp, soak_duration, tolerance, timeout), with
    trailing fields set to None when omitted, or None if `command` is not
    a PREHEAT request.

    Examples:
        parse_preheat_request("PREHEAT 200")           -> ("PREHEAT", 200, None, None, None)
        parse_preheat_request("PREHEAT 200 60 5 1200") -> ("PREHEAT", 200, 60, 5, 1200)
        parse_preheat_request("COOLING")               -> None
    """
    if not command.upper().startswith("PREHEAT"):
        return None
    parts = command.split()
    if len(parts) < 2:
        return None
    target_temp = int(parts[1])
    soak_duration = int(parts[2]) if len(parts) >= 3 else None
    tolerance = int(parts[3]) if len(parts) >= 4 else None
    timeout = int(parts[4]) if len(parts) >= 5 else None
    return ("PREHEAT", target_temp, soak_duration, tolerance, timeout)
