"""Device scan/connect panel.

Review-board decision ("minimal bridge"): this panel -- and the GUI as a
whole -- has NO manual roaster control widgets (no heat/fan/drum/light
sliders, no preheat/cooling buttons). Artisan owns all roaster control
via its websocket `pushMessage` commands (see core/ws_server.py); this
app's only job here is letting the user find and connect to their
roaster.
"""

from __future__ import annotations

from typing import Callable, List, Optional

import customtkinter as ctk

from sandbox_bridge.core.models import DeviceInfo
from sandbox_bridge.i18n.translator import Translator


class DevicePanel(ctk.CTkFrame):
    def __init__(
        self,
        master,
        translator: Translator,
        on_scan: Callable[[], None],
        on_connect: Callable[[DeviceInfo], None],
        on_disconnect: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self.translator = translator
        self.on_scan = on_scan
        self.on_connect = on_connect
        self.on_disconnect = on_disconnect

        self._devices: List[DeviceInfo] = []
        self._connected = False
        self._empty_placeholder = translator.tr("device.empty_list")

        self.grid_columnconfigure(1, weight=1)

        self.scan_button = ctk.CTkButton(
            self, text=translator.tr("device.scan_button"), command=self._handle_scan
        )
        self.scan_button.grid(row=0, column=0, padx=(6, 4), pady=6, sticky="w")

        self.device_menu = ctk.CTkOptionMenu(self, values=[self._empty_placeholder])
        self.device_menu.grid(row=0, column=1, padx=4, pady=6, sticky="ew")

        self.connect_button = ctk.CTkButton(
            self,
            text=translator.tr("device.connect_button"),
            command=self._handle_connect_or_disconnect,
            state="disabled",
        )
        self.connect_button.grid(row=0, column=2, padx=(4, 6), pady=6, sticky="e")

        translator.on_change(self._retranslate)

    # --- user actions ----------------------------------------------------

    def _handle_scan(self) -> None:
        self.on_scan()

    def _handle_connect_or_disconnect(self) -> None:
        if self._connected:
            self.on_disconnect()
            return
        selected = self._selected_device()
        if selected is not None:
            self.on_connect(selected)

    def _selected_device(self) -> Optional[DeviceInfo]:
        label = self.device_menu.get()
        for device in self._devices:
            if self._label_for(device) == label:
                return device
        return None

    @staticmethod
    def _label_for(device: DeviceInfo) -> str:
        return f"{device.name or '?'}  [{device.address}]"

    # --- state updates (called from main_window's event-queue drain) -----

    def set_scanning(self, scanning: bool) -> None:
        self.scan_button.configure(
            state="disabled" if scanning else "normal",
            text=self.translator.tr("status.scanning" if scanning else "device.scan_button"),
        )

    def set_devices(self, devices: List[DeviceInfo]) -> None:
        self._devices = devices
        self.set_scanning(False)
        if not devices:
            self.device_menu.configure(values=[self._empty_placeholder])
            self.device_menu.set(self._empty_placeholder)
            self.connect_button.configure(state="disabled")
            return
        labels = [self._label_for(d) for d in devices]
        self.device_menu.configure(values=labels)
        self.device_menu.set(labels[0])
        if not self._connected:
            self.connect_button.configure(state="normal")

    def set_connected(self, connected: bool) -> None:
        self._connected = connected
        key = "device.disconnect_button" if connected else "device.connect_button"
        self.connect_button.configure(text=self.translator.tr(key), state="normal")
        self.scan_button.configure(state="disabled" if connected else "normal")

    def _retranslate(self, _language: str) -> None:
        self._empty_placeholder = self.translator.tr("device.empty_list")
        if not self._devices:
            self.device_menu.configure(values=[self._empty_placeholder])
            self.device_menu.set(self._empty_placeholder)
        self.scan_button.configure(text=self.translator.tr("device.scan_button"))
        self.connect_button.configure(
            text=self.translator.tr(
                "device.disconnect_button" if self._connected else "device.connect_button"
            )
        )
