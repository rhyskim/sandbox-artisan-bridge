"""Unit tests for core.protocol -- pure BLE wire-protocol logic.

No hardware, no Bluetooth adapter, no asyncio required: these tests run
against known byte/hex fixtures ported from the reference implementation
(jzarca01/artisan-sandboxsmart) to lock in wire-format compatibility.
"""

import pytest

from sandbox_bridge.core.models import TemperatureReading
from sandbox_bridge.core.protocol import (
    CONTROL_UUID,
    HSTOP_COMMAND,
    NOTIFY_UUID,
    apply_fan_alias,
    encode_command_string,
    encode_simple_command,
    has_numbers,
    parse_ack,
    parse_preheat_request,
    parse_temperature,
)


# --- Constants ---------------------------------------------------------

def test_uuids_match_reference_device():
    assert NOTIFY_UUID == "0000ffa1-0000-1000-8000-00805f9b34fb"
    assert CONTROL_UUID == "0000ffa0-0000-1000-8000-00805f9b34fb"


def test_hstop_command_is_ascii_hstop():
    assert HSTOP_COMMAND == b"HSTOP"


# --- has_numbers ---------------------------------------------------------

@pytest.mark.parametrize(
    "text, expected",
    [
        ("PREHEAT 200", True),
        ("HEAT 80", True),
        ("COTIME", False),
        ("LIGHT", False),
        ("", False),
    ],
)
def test_has_numbers(text, expected):
    assert has_numbers(text) is expected


# --- parse_temperature ---------------------------------------------------

def test_parse_temperature_preheating_phase_pt():
    # "5054" = "PT", value slice [8:12] of the hex string -> "00c8" = 200
    data = bytes.fromhex("5054000000c80000")
    reading = parse_temperature(data)
    assert reading == TemperatureReading(channel="ET", phase="PT", value_celsius=200)


def test_parse_temperature_roasting_phase_ct():
    # "4354" = "CT" -- bean temperature channel
    data = bytes.fromhex("4354000000c80000")
    reading = parse_temperature(data)
    assert reading == TemperatureReading(channel="BT", phase="CT", value_celsius=200)


def test_parse_temperature_cooling_phase_cl():
    # "434c" = "CL" -- environment temperature channel during cooling
    data = bytes.fromhex("434c000000c80000")
    reading = parse_temperature(data)
    assert reading == TemperatureReading(channel="ET", phase="CL", value_celsius=200)


def test_parse_temperature_ht_phase_uses_narrower_slice():
    # "4854" = "HT" -- value lives at hex slice [4:8], not [8:12]
    data = bytes.fromhex("485400c800000000")
    reading = parse_temperature(data)
    assert reading == TemperatureReading(channel="ET", phase="HT", value_celsius=200)


def test_parse_temperature_zero_reading_is_still_returned():
    # Parsing is stateless: a 0 reading is returned as-is; filtering
    # "not yet valid" 0s is the caller's job (ble_controller.py), not
    # this function's.
    data = bytes.fromhex("5054000000000000")
    reading = parse_temperature(data)
    assert reading == TemperatureReading(channel="ET", phase="PT", value_celsius=0)


def test_parse_temperature_unknown_prefix_returns_none():
    data = bytes.fromhex("ffff000000000000")
    assert parse_temperature(data) is None


def test_parse_temperature_empty_data_returns_none():
    assert parse_temperature(b"") is None


def test_parse_temperature_cotime_response_frame_returns_none():
    # M11 (plan.md 3-3, Antigravity review recommendation): explicit
    # regression guard for the COTIME response frame observed in the
    # vendor-app BLE capture ("CO" + 2 raw bytes, always 0x0e10 = 3600 in
    # the capture -- claude.md 10). Hex "434f" ("CO") does not match any
    # of PT/CT/CL/HT's prefixes, so this must return None -- the parser
    # already handles this safely by construction (any prefix outside
    # _PHASE_ASCII falls through to the final `return None`), but this
    # pins that behavior explicitly rather than relying on it implicitly.
    data = b"CO\x0e\x10"
    assert parse_temperature(data) is None


# --- parse_ack --------------------------------------------------------------

@pytest.mark.parametrize(
    "frame, expected_token",
    [
        (b"XAOK", "HEAT"),
        (b"XBOK", "DRAW"),
        (b"XDOK", "DRUM"),
    ],
)
def test_parse_ack_recognizes_known_frames(frame, expected_token):
    # M-ack-detection (2026-09-01, claude.md 12.4): confirmed 1:1 against
    # a genuine-app BLE capture (45/45 matched, zero misses).
    assert parse_ack(frame) == expected_token


def test_parse_ack_unrecognized_frame_returns_none():
    assert parse_ack(b"XXXX") is None
    assert parse_ack(b"") is None


def test_parse_ack_frames_are_not_mistaken_for_temperature_frames():
    # Regression guard mirroring the COTIME-response test above: an ACK
    # frame's hex doesn't collide with any PT/CT/CL/HT prefix.
    for frame in (b"XAOK", b"XBOK", b"XDOK"):
        assert parse_temperature(frame) is None


# --- encode_simple_command ------------------------------------------------

def test_encode_simple_command_no_values():
    # M11 (plan.md 3-3): COTIME, not COOLING, is the real no-argument
    # cooling-start wire command (vendor-app BLE capture, claude.md 10).
    assert encode_simple_command("COTIME") == b"COTIME"
    assert encode_simple_command("LIGHT") == b"LIGHT"


def test_encode_simple_command_single_value_in_range():
    assert encode_simple_command("HEAT", "80") == b"HEAT" + bytes([80])
    assert encode_simple_command("FAN", "0") == b"FAN" + bytes([0])
    assert encode_simple_command("DRUM", "100") == b"DRUM" + bytes([100])


def test_encode_simple_command_single_value_float_string():
    # Artisan's Slider events send numeric values as floats (e.g. "92.0").
    assert encode_simple_command("HEAT", "92.0") == b"HEAT" + bytes([92])
    assert encode_simple_command("FAN", "100.0") == b"FAN" + bytes([100])


def test_encode_simple_command_single_value_out_of_range_raises():
    with pytest.raises(ValueError):
        encode_simple_command("HEAT", "150")


def test_encode_simple_command_cotime_uses_two_byte_encoding():
    # M11-follow-up (2026-08-26 real-hardware finding): COTIME takes a
    # cooling-duration-in-seconds argument that can exceed the 0-100
    # actuator range (observed vendor-app value: 3600) -- it must NOT be
    # clamped/truncated to a single byte like HEAT/DRAW/DRUM.
    assert encode_simple_command("COTIME", "3600") == b"COTIME" + (3600).to_bytes(2, "big")
    assert encode_simple_command("COTIME", "0") == b"COTIME" + bytes([0, 0])


def test_encode_simple_command_cotime_out_of_range_still_raises():
    with pytest.raises(ValueError):
        encode_simple_command("COTIME", "-1")
    with pytest.raises(ValueError):
        encode_simple_command("COTIME", "70000")


def test_encode_simple_command_actuator_commands_still_clamp_to_100():
    # Regression guard: COTIME's 2-byte exception must never leak into the
    # real actuator commands -- a value over 100 for HEAT/DRAW/DRUM/etc.
    # must still raise, exactly as before this milestone's change.
    with pytest.raises(ValueError):
        encode_simple_command("HEAT", "3600")
    with pytest.raises(ValueError):
        encode_simple_command("DRAW", "101")


def test_encode_simple_command_single_non_numeric_value_raises():
    with pytest.raises(ValueError):
        encode_simple_command("LIGHT", "on")


def test_encode_simple_command_multi_value_big_endian():
    # HPSTART <timeout_s> <target_temp> -- preheat start command
    expected = b"HPSTART" + (1200).to_bytes(2, "big") + (200).to_bytes(2, "big")
    assert encode_simple_command("HPSTART", "1200", "200") == expected


# --- encode_command_string ------------------------------------------------

def test_encode_command_string_routes_numeric_to_simple_command():
    assert encode_command_string("HEAT 80") == encode_simple_command("HEAT", "80")


def test_encode_command_string_ascii_only_command():
    assert encode_command_string("COTIME") == b"COTIME"
    assert encode_command_string("LIGHT") == b"LIGHT"


def test_encode_command_string_multi_value():
    assert encode_command_string("HPSTART 1200 200") == encode_simple_command(
        "HPSTART", "1200", "200"
    )


# --- parse_preheat_request -------------------------------------------------

def test_parse_preheat_request_target_only():
    assert parse_preheat_request("PREHEAT 200") == ("PREHEAT", 200, None, None, None)


def test_parse_preheat_request_all_fields():
    assert parse_preheat_request("PREHEAT 200 60 5 1200") == ("PREHEAT", 200, 60, 5, 1200)


def test_parse_preheat_request_partial_fields():
    assert parse_preheat_request("PREHEAT 200 60") == ("PREHEAT", 200, 60, None, None)


def test_parse_preheat_request_non_preheat_command_returns_none():
    assert parse_preheat_request("COTIME") is None
    assert parse_preheat_request("HEAT 80") is None


def test_parse_preheat_request_missing_target_returns_none():
    assert parse_preheat_request("PREHEAT") is None


# --- apply_fan_alias (M9-2) -------------------------------------------------

def test_apply_fan_alias_rewrites_fan_to_draw():
    assert apply_fan_alias("FAN 40") == "DRAW 40"


def test_apply_fan_alias_rewrites_float_value_from_artisan_slider():
    assert apply_fan_alias("FAN 40.0") == "DRAW 40.0"


def test_apply_fan_alias_is_case_insensitive_on_the_token():
    assert apply_fan_alias("fan 40") == "DRAW 40"


def test_apply_fan_alias_no_value():
    assert apply_fan_alias("FAN") == "DRAW"


def test_apply_fan_alias_does_not_false_positive_on_similar_words():
    # Exact-token match only -- "FANCY" must not be treated as "FAN".
    assert apply_fan_alias("FANCY 40") == "FANCY 40"


def test_apply_fan_alias_leaves_draw_unchanged():
    assert apply_fan_alias("DRAW 40") == "DRAW 40"


def test_apply_fan_alias_leaves_unrelated_commands_unchanged():
    assert apply_fan_alias("HEAT 80") == "HEAT 80"
    assert apply_fan_alias("COTIME") == "COTIME"


def test_apply_fan_alias_end_to_end_wire_bytes():
    # Full pipeline: alias then encode -- matches plan.md M9-2's example.
    assert encode_command_string(apply_fan_alias("FAN 40")) == b"DRAW" + bytes([40])
    assert encode_command_string(apply_fan_alias("FAN 40.0")) == b"DRAW" + bytes([40])
