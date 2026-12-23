# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: single-file, windowed .exe for RoastLink (the Sandbox
Smart R1 <-> Artisan Bridge GUI's official product name as of 2026-09-01).

Build with:
    pyinstaller build.spec

Produces dist/RoastLink.exe -- a single file with no external
.py/.json dependencies, launchable on a machine with no Python installed.

Review-board requirements (M8):
  1. GUI-only mode: EXE(..., console=False) below -- no black terminal
     window on launch (the --windowed/--noconsole equivalent for a spec
     file, since spec files don't take CLI flags).
  2. Asset bundling: `datas` explicitly includes customtkinter's theme/
     font/icon files (real, non-Python resources customtkinter loads
     from paths relative to its own installed package directory --
     PyInstaller's import-graph analysis never finds these on its own,
     since they aren't imported, they're read as files at runtime).
     `hiddenimports` explicitly lists our own i18n modules (ko.py/en.py)
     as a defense-in-depth guarantee, even though PyInstaller's static
     analysis already finds them via the normal
     `from sandbox_bridge.i18n import ko, en` import in
     i18n/translator.py -- and lists the exact `winrt.*` submodules
     bleak's Windows BLE backend needs (confirmed by grepping bleak's
     actual source, not guessed), since `winrt` is a dynamically
     projected namespace package that PyInstaller's static import
     analysis cannot follow on its own.
  3. Metadata: version_info.txt sets ProductName/FileDescription to the
     official title "RoastLink" (visible in Windows Explorer's file
     Properties > Details tab).

This matches utils/paths.py's bundled_root(), which resolves
`sys._MEIPASS` (the temp directory PyInstaller extracts bundled `datas`
into at runtule) instead of the project root when running frozen --
CustomTkinter's own asset loading and this app's own config/log paths
(utils/paths.py's app_data_dir(), which always uses Path.home(), never
sys._MEIPASS -- user data must survive past the frozen temp dir being
wiped on exit) both already account for this dynamic path split.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

PROJECT_ROOT = Path(SPECPATH)  # SPECPATH is injected into the spec's globals by PyInstaller
SRC_DIR = PROJECT_ROOT / "src"

APP_NAME = "RoastLink"

# --- Data assets (requirement 2) --------------------------------------------
#
# collect_data_files walks the *installed* customtkinter package and
# gathers every non-.py file (assets/themes/*.json, assets/fonts/*,
# assets/icons/*) -- calling it directly here (rather than relying only
# on the optional pyinstaller-hooks-contrib package's own
# hook-customtkinter.py, which does the same thing but isn't guaranteed
# to be installed on every machine that might run this build) keeps this
# spec file self-contained and explicit, per review-board requirement 2.
datas = collect_data_files("customtkinter")
# M-notice-popup (2026-09-01): the notification sound (utils/sound.py) is a
# real, non-Python resource read from disk at runtime via
# utils/paths.py::bundled_root() -- PyInstaller's import-graph analysis
# never finds it since it's never imported, only opened as a file, so it
# must be listed explicitly here (same reasoning as customtkinter's own
# assets above).
datas.append((str(PROJECT_ROOT / "assets" / "sounds" / "notification.wav"), "assets/sounds"))
# Window/taskbar/popup icon (ui/theme.py::apply_window_icon) -- also the exe icon below.
ICON_PATH = PROJECT_ROOT / "assets" / "icons" / "roastlink.ico"
datas.append((str(ICON_PATH), "assets/icons"))

# --- Hidden imports (requirement 2 + real Windows BLE support) -------------
hiddenimports = [
    # Our own i18n dictionaries -- PyInstaller's static analysis already
    # finds these via the plain `from sandbox_bridge.i18n import ko, en`
    # import in i18n/translator.py, but they're listed explicitly so a
    # language file can never be silently dropped from the bundle.
    "sandbox_bridge.i18n.ko",
    "sandbox_bridge.i18n.en",
    "sandbox_bridge.i18n.translator",
    # bleak's Windows (WinRT) BLE backend -- `winrt.*` is a dynamically
    # projected namespace package (bleak/backends/winrt/{scanner,client}.py
    # import these exact submodules; grepped from the installed bleak
    # source, not guessed). PyInstaller's static import-graph analysis
    # cannot follow WinRT's runtime projection machinery on its own, so
    # without these, `import bleak` would succeed in the frozen exe but
    # an actual BLE scan/connect would fail with a ModuleNotFoundError.
    "winrt.system",
    "winrt.windows.devices.bluetooth",
    "winrt.windows.devices.bluetooth.advertisement",
    "winrt.windows.devices.bluetooth.genericattributeprofile",
    "winrt.windows.devices.enumeration",
    "winrt.windows.devices.radios",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
    "winrt.windows.storage.streams",
]

a = Analysis(
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(SRC_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    # Requirement 1: GUI-only, no console window.
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # Requirement 3: official title in the .exe's Version metadata.
    version=str(PROJECT_ROOT / "version_info.txt"),
    icon=str(ICON_PATH),
)
