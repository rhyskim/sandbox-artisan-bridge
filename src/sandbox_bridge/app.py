"""Top-level assembly layer.

This is the single place that decides bootstrap order for the whole
process: load settings -> start the background AsyncWorker -> build
RoasterBridge -> start the Artisan websocket server -> attempt autoconnect
(if enabled) -> hand everything to MainWindow and run the Tk mainloop.

ui/main_window.py never constructs its own Settings/AsyncWorker/
RoasterBridge -- it only consumes what app.py builds, so the GUI stays a
pure presentation layer and this module stays the only place that needs
to reason about startup sequencing.
"""

from __future__ import annotations

import queue

from sandbox_bridge.async_worker import AsyncWorker
from sandbox_bridge.config.settings import Settings, load_settings
from sandbox_bridge.core.bridge import RoasterBridge
from sandbox_bridge.core.models import ControllerEvent
from sandbox_bridge.ui.main_window import MainWindow
from sandbox_bridge.utils.logging_setup import configure_logging, get_logger

logger = get_logger(__name__)

_AUTOCONNECT_SCAN_TIMEOUT_S = 5.0


async def try_autoconnect(bridge: RoasterBridge, address: str) -> bool:
    """Look for `address` nearby and connect to it if found.

    Review-board requirement 2: on startup, if autoconnect is enabled and
    a last-known device is on record, search for it in the background and
    connect with no GUI interaction required -- but don't blindly attempt
    a long BLE connect to a MAC that might not even be powered on/in
    range; scan first and only connect if it actually shows up. If it
    isn't found, this returns False and the app falls back silently to
    the normal scan-and-select screen (no error dialog, no popup -- the
    user just sees an empty/disconnected state and can hit "Scan"
    themselves, exactly as if autoconnect were off).

    Runs entirely on the background AsyncWorker loop (submitted from
    main() below, before the Tk mainloop starts), so it can take a few
    seconds without ever blocking or delaying the GUI appearing.
    """
    logger.info("Autoconnect: scanning for last-known device %s", address)
    devices = await bridge.scan(timeout=_AUTOCONNECT_SCAN_TIMEOUT_S)
    if not any(device.address == address for device in devices):
        logger.info("Autoconnect: %s not found nearby; falling back to manual scan.", address)
        return False
    logger.info("Autoconnect: %s found, connecting...", address)
    connected = await bridge.connect(address)
    if connected:
        logger.info("Autoconnect: connected to %s.", address)
    else:
        logger.warning("Autoconnect: found %s but failed to connect.", address)
    return connected


def _maybe_start_autoconnect(worker: AsyncWorker, bridge: RoasterBridge, settings: Settings) -> None:
    if not settings.autoconnect_enabled:
        logger.info("Autoconnect disabled; waiting for manual scan/connect.")
        return
    if settings.last_device is None:
        logger.info("Autoconnect enabled but no previously-connected device on record.")
        return
    worker.submit(try_autoconnect(bridge, settings.last_device.address))


def main() -> None:
    configure_logging()
    logger.info("Sandbox Bridge starting up.")

    settings = load_settings()

    ui_events: "queue.Queue[ControllerEvent]" = queue.Queue()
    worker = AsyncWorker()
    worker.start()

    bridge = RoasterBridge(
        ui_events,
        ws_port=settings.ws_port,
        # M10-1 (plan.md 3-2): inject the user's saved preheat target /
        # cooling auto-stop settings so the bridge's outward "PREHEAT"
        # rewrite and 50C auto-stop watchdog use the saved values from
        # the very first connection, not just after the user changes them
        # once in the running settings panel (RoasterBridge.set_preheat_target
        # /set_cooling_auto_stop only update it *live*; this is what makes
        # a value the user changed on a *previous* run actually take
        # effect on this one).
        preheat_target_c=settings.preheat_target_c,
        cooling_auto_stop_c=settings.cooling_auto_stop_c,
        # Same for the preheat pre-alert (on/off + N degrees before target).
        preheat_pre_alert_enabled=settings.preheat_pre_alert_enabled,
        preheat_pre_alert_c=settings.preheat_pre_alert_c,
    )
    worker.submit(bridge.start_server())
    _maybe_start_autoconnect(worker, bridge, settings)

    window = MainWindow(settings=settings, worker=worker, bridge=bridge, ui_events=ui_events)
    window.mainloop()


if __name__ == "__main__":
    main()
