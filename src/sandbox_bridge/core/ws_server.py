"""Artisan websocket bridge server.

Ported and refactored from the reference implementation
(jzarca01/artisan-sandboxsmart, src/artisan_sandboxsmart/server.py).

Design split for testability: the Artisan JSON protocol itself (parsing
requests, building responses) is implemented as small pure functions that
take a RoasterState snapshot and a request dict and return a response
dict -- no websocket, no asyncio needed to exercise that logic (see
tests/test_ws_server.py). The ArtisanWebSocketServer class wraps those
pure functions with the actual `websockets` transport.

Review-board requirement (item 3): Artisan protocol compatibility means
the response's `data` object always includes ET_ror/BT_ror alongside
ET/BT/status, even though this project never computes real RoR values
(see RoasterState's docstring in core/models.py) -- build_command_response
below gets those fields straight from RoasterState.to_artisan_data(),
which always serializes the 0.0 placeholders.

Commands arriving via `pushMessage` are not written to BLE from this
module -- they're handed to `command_sink`, a plain callable supplied by
whoever owns the RoasterController (core/bridge.py, M4), keeping this
module free of any BLE-specific imports.
"""

from __future__ import annotations

import json
import logging
from typing import Callable, Optional

import websockets
from websockets.exceptions import ConnectionClosed

from sandbox_bridge.core.models import RoasterState

logger = logging.getLogger(__name__)

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 8080

CommandSink = Callable[[str], None]
ClientChangeCallback = Callable[[int], None]


class ArtisanMessageError(Exception):
    """Raised when an incoming websocket message isn't a valid Artisan request."""


def parse_artisan_message(raw_message: str) -> dict:
    """Parse one incoming websocket text frame as an Artisan JSON request.

    Raises ArtisanMessageError on invalid JSON or a non-object payload
    (e.g. a bare JSON array/number), matching Artisan's request shape
    `{"id": ..., "command": ...}` / `{"id": ..., "pushMessage": ...}`.
    """
    try:
        message = json.loads(raw_message)
    except json.JSONDecodeError as exc:
        raise ArtisanMessageError(f"Invalid JSON: {exc}") from exc
    if not isinstance(message, dict):
        raise ArtisanMessageError("Request must be a JSON object")
    return message


def build_command_response(state: RoasterState, request: dict) -> dict:
    """Build the full status payload sent in reply to a `command` request.

    Schema matches the reference server exactly:
        {"data": {"ET", "BT", "ET_ror", "BT_ror", "status"}, "last_command", "id"}
    """
    return {
        "data": state.to_artisan_data(),
        "last_command": request.get("command", ""),
        "id": request.get("id", 0),
    }


def build_push_message_ack() -> dict:
    """Reply sent after a `pushMessage` control command has been queued.

    Matches the reference server: pushMessage gets a bare acknowledgement,
    not the full status payload (that only goes out on `command` requests).
    """
    return {"success": True}


def build_error_response(message: str = "Invalid JSON") -> dict:
    return {"error": message}


class ArtisanWebSocketServer:
    """Websocket server speaking Artisan's JSON device protocol.

    `state` is a shared RoasterState instance -- core/ble_controller.py's
    RoasterController updates it as BLE notifications arrive, and this
    server reads it fresh on every `command` request. `command_sink` is
    called (synchronously) with the raw pushMessage string for every
    control command Artisan sends; core/bridge.py (M4) wires it to
    `RoasterController.add_command`.

    `on_client_change` (M9-5, claude.md 8.2): called synchronously with
    the current connected-client count every time a client connects or
    disconnects. Previously the connected-clients set (`self.clients`)
    was purely internal bookkeeping with no external visibility;
    core/bridge.py now subscribes to this so it can start/cancel its
    "Artisan went away mid-roast" safety-cooling watchdog. A raising
    callback is caught and logged rather than allowed to break the
    websocket connection handling that triggered it.
    """

    def __init__(
        self,
        state: RoasterState,
        command_sink: Optional[CommandSink] = None,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        on_client_change: Optional[ClientChangeCallback] = None,
    ) -> None:
        self.state = state
        self.command_sink = command_sink
        self.host = host
        self.port = port
        self.on_client_change = on_client_change
        self.clients: set = set()
        self._server = None  # websockets Server object once start()'d

    @property
    def is_running(self) -> bool:
        return self._server is not None

    async def _register(self, websocket) -> None:
        self.clients.add(websocket)
        logger.info("Artisan client connected (%d total)", len(self.clients))
        self._notify_client_change()

    async def _unregister(self, websocket) -> None:
        self.clients.discard(websocket)
        logger.info("Artisan client disconnected (%d total)", len(self.clients))
        self._notify_client_change()

    def _notify_client_change(self) -> None:
        if self.on_client_change is None:
            return
        try:
            self.on_client_change(len(self.clients))
        except Exception:
            logger.exception("on_client_change callback raised")

    async def handle_client(self, websocket) -> None:
        await self._register(websocket)
        try:
            async for raw_message in websocket:
                await self._handle_message(websocket, raw_message)
        except ConnectionClosed:
            pass
        finally:
            await self._unregister(websocket)

    async def _handle_message(self, websocket, raw_message: str) -> None:
        try:
            request = parse_artisan_message(raw_message)
        except ArtisanMessageError as exc:
            logger.warning("Rejecting malformed Artisan message: %s", exc)
            await websocket.send(json.dumps(build_error_response()))
            return

        logger.debug("Artisan request: %s", request)

        if "command" in request:
            await websocket.send(json.dumps(build_command_response(self.state, request)))

        if "pushMessage" in request:
            # M10-4 (plan.md 3-2): logged at INFO (not just the DEBUG-level
            # full request dump above) because the real-hardware
            # investigation behind this milestone found the default log
            # nearly useless -- pushMessage is the one thing in this
            # module a support log always needs to show regardless of
            # log level.
            logger.info("Artisan pushMessage: %r", request["pushMessage"])
            if self.command_sink is not None:
                self.command_sink(request["pushMessage"])
            await websocket.send(json.dumps(build_push_message_ack()))

    async def start(self) -> None:
        """Bind and start listening for Artisan connections.

        Unlike the old serve_forever()-plus-background-task design, this
        binds the socket directly (websockets.serve()'s accept loop runs
        via the event loop's normal socket-reader machinery once started
        -- no dedicated "run forever" task is needed to keep it alive).

        Raises OSError if the port is already in use (or otherwise
        unbindable) -- review-board requirement (M7): callers
        (core/bridge.py) decide how to report that; this method doesn't
        swallow it, so a bad port can never be silently mistaken for a
        successfully started server.
        """
        self._server = await websockets.serve(self.handle_client, self.host, self.port)
        logger.info("Artisan websocket server listening on ws://%s:%s", self.host, self.port)

    async def stop(self) -> None:
        """Stop listening and close all connections, if currently running."""
        if self._server is None:
            return
        self._server.close()
        await self._server.wait_closed()
        self._server = None
        logger.info("Artisan websocket server stopped.")
