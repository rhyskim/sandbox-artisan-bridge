"""Sandbox Smart R1 <-> Artisan bridge client.

Package layout:
    core/   - BLE + Websocket logic, no GUI dependencies (protocol, ble_controller, ws_server, bridge, models)
    ui/     - customtkinter GUI, no direct BLE/websocket calls (talks to core only via queues/futures)
    i18n/   - UI string translation (ko/en)
    config/ - persisted user settings (JSON)
    utils/  - cross-cutting helpers (path abstraction, logging)
"""

__version__ = "0.1.0"
