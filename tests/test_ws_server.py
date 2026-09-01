"""Unit tests for core.ws_server -- the Artisan JSON protocol layer.

The pure request/response builder functions are tested directly. The
`_handle_message` method is exercised against a minimal fake websocket
object (records sent frames, no real networking) so the full
request -> response wiring is covered without needing an actual open
socket -- consistent with core/ws_server.py's design goal of keeping the
protocol logic testable independent of the `websockets` transport.
"""

import asyncio
import json

import pytest

from sandbox_bridge.core.models import RoasterState
from sandbox_bridge.core.ws_server import (
    ArtisanMessageError,
    ArtisanWebSocketServer,
    build_command_response,
    build_error_response,
    build_push_message_ack,
    parse_artisan_message,
)


class FakeWebSocket:
    """Minimal stand-in for a websockets ServerConnection: just records sends."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, message: str) -> None:
        self.sent.append(message)


# --- parse_artisan_message ---------------------------------------------------

def test_parse_artisan_message_valid():
    assert parse_artisan_message('{"id": 1, "command": "read"}') == {"id": 1, "command": "read"}


def test_parse_artisan_message_invalid_json_raises():
    with pytest.raises(ArtisanMessageError):
        parse_artisan_message("not json")


def test_parse_artisan_message_non_object_raises():
    with pytest.raises(ArtisanMessageError):
        parse_artisan_message("[1, 2, 3]")


# --- build_command_response (review-board requirement 3: RoR placeholders) --

def test_build_command_response_includes_ror_placeholders():
    state = RoasterState(et=180, bt=165)
    request = {"id": 42, "command": "read"}
    response = build_command_response(state, request)
    assert response == {
        "data": {"ET": 180, "BT": 165, "ET_ror": 0.0, "BT_ror": 0.0, "status": ""},
        "last_command": "read",
        "id": 42,
    }


def test_build_command_response_defaults_id_and_command_when_absent():
    response = build_command_response(RoasterState(), {})
    assert response["id"] == 0
    assert response["last_command"] == ""


def test_build_push_message_ack():
    assert build_push_message_ack() == {"success": True}


def test_build_error_response_default_message():
    assert build_error_response() == {"error": "Invalid JSON"}


# --- ArtisanWebSocketServer._handle_message (no real socket needed) --------

def test_handle_message_command_sends_full_status():
    async def scenario():
        state = RoasterState(et=100, bt=90)
        server = ArtisanWebSocketServer(state=state)
        ws = FakeWebSocket()
        await server._handle_message(ws, json.dumps({"id": 1, "command": "read"}))
        assert len(ws.sent) == 1
        payload = json.loads(ws.sent[0])
        assert payload == {
            "data": {"ET": 100, "BT": 90, "ET_ror": 0.0, "BT_ror": 0.0, "status": ""},
            "last_command": "read",
            "id": 1,
        }

    asyncio.run(scenario())


def test_handle_message_push_message_forwards_to_command_sink_and_acks():
    async def scenario():
        received = []
        server = ArtisanWebSocketServer(state=RoasterState(), command_sink=received.append)
        ws = FakeWebSocket()
        await server._handle_message(ws, json.dumps({"id": 2, "pushMessage": "HEAT 80"}))
        assert received == ["HEAT 80"]
        assert len(ws.sent) == 1
        assert json.loads(ws.sent[0]) == {"success": True}

    asyncio.run(scenario())


def test_handle_message_invalid_json_sends_error():
    async def scenario():
        server = ArtisanWebSocketServer(state=RoasterState())
        ws = FakeWebSocket()
        await server._handle_message(ws, "not json")
        assert len(ws.sent) == 1
        assert json.loads(ws.sent[0]) == {"error": "Invalid JSON"}

    asyncio.run(scenario())


def test_handle_message_command_and_push_message_send_two_replies():
    async def scenario():
        received = []
        server = ArtisanWebSocketServer(state=RoasterState(et=50), command_sink=received.append)
        ws = FakeWebSocket()
        await server._handle_message(
            ws, json.dumps({"id": 3, "command": "read", "pushMessage": "FAN 50"})
        )
        assert len(ws.sent) == 2
        first, second = (json.loads(m) for m in ws.sent)
        assert first["data"]["ET"] == 50
        assert second == {"success": True}
        assert received == ["FAN 50"]

    asyncio.run(scenario())


def test_handle_message_push_message_without_sink_still_acks():
    async def scenario():
        server = ArtisanWebSocketServer(state=RoasterState())  # no command_sink wired
        ws = FakeWebSocket()
        await server._handle_message(ws, json.dumps({"id": 4, "pushMessage": "LIGHT"}))
        assert json.loads(ws.sent[0]) == {"success": True}

    asyncio.run(scenario())


# --- on_client_change callback (M9-5) ---------------------------------------

def test_register_and_unregister_notify_client_change_with_current_count():
    async def scenario():
        counts = []
        server = ArtisanWebSocketServer(state=RoasterState(), on_client_change=counts.append)
        ws1, ws2 = FakeWebSocket(), FakeWebSocket()
        await server._register(ws1)
        await server._register(ws2)
        await server._unregister(ws1)
        await server._unregister(ws2)
        return counts

    assert asyncio.run(scenario()) == [1, 2, 1, 0]


def test_on_client_change_is_optional():
    async def scenario():
        server = ArtisanWebSocketServer(state=RoasterState())  # no callback wired
        await server._register(FakeWebSocket())  # must not raise
        await server._unregister(FakeWebSocket())  # must not raise

    asyncio.run(scenario())


def test_on_client_change_exception_does_not_propagate():
    async def scenario():
        def bad_callback(_count):
            raise RuntimeError("boom")

        server = ArtisanWebSocketServer(state=RoasterState(), on_client_change=bad_callback)
        await server._register(FakeWebSocket())  # must not raise even though the callback is broken

    asyncio.run(scenario())


# --- M10-4: pushMessage INFO logging (plan.md 3-2) --------------------------
# The real-hardware investigation behind this milestone found the default
# log nearly useless -- pushMessage was only ever dumped at DEBUG as part
# of the full request. This must be visible at the default INFO level.

def test_handle_message_push_message_logs_at_info_level(caplog):
    import logging

    async def scenario():
        server = ArtisanWebSocketServer(state=RoasterState(), command_sink=lambda c: None)
        ws = FakeWebSocket()
        await server._handle_message(ws, json.dumps({"id": 1, "pushMessage": "HEAT 80"}))

    with caplog.at_level(logging.INFO):
        asyncio.run(scenario())

    info_records = [r for r in caplog.records if r.levelno == logging.INFO]
    assert any("Artisan pushMessage" in r.message and "HEAT 80" in r.message for r in info_records)
