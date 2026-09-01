"""Central, OS-agnostic path resolution.

CLAUDE.md 4항 요구사항: 모든 경로는 pathlib.Path 로만 다루고, 하드코딩된
'/' 또는 '\\' 구분자, os.system 등 OS 종속 호출을 금지한다.

This module is the ONLY place in the codebase allowed to reason about
"where does this OS keep app data". Every other module must obtain paths
through the functions below rather than constructing them manually.

Frozen-executable awareness: when packaged with PyInstaller (--onefile),
the app runs from a temporary extraction directory (sys._MEIPASS) that is
wiped after exit. User data (settings, logs) must NOT live there - it must
live in the user's persistent home directory. bundled_root() is only for
read-only assets shipped inside the executable (e.g. customtkinter themes).
"""

from __future__ import annotations

import sys
from pathlib import Path

APP_DIR_NAME = ".sandbox_bridge"


def app_data_dir() -> Path:
    """Return the writable, persistent directory for this app's user data.

    Cross-platform: Path.home() resolves correctly on Windows, macOS, and
    Linux without any OS-specific branching.
    """
    directory = Path.home() / APP_DIR_NAME
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def settings_file() -> Path:
    """Path to the persisted JSON settings file (see config/settings.py)."""
    return app_data_dir() / "settings.json"


def log_dir() -> Path:
    """Directory where rotating log files are written."""
    directory = app_data_dir() / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def log_file() -> Path:
    return log_dir() / "sandbox_bridge.log"


def bundled_root() -> Path:
    """Root directory for read-only assets bundled with the app.

    Under a normal `python main.py` run this is the project root. Under a
    PyInstaller --onefile build, resources are unpacked to a temp dir
    exposed as `sys._MEIPASS`; this function returns that dir instead so
    bundled assets (themes, i18n data files, icons) resolve correctly in
    both environments.
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass is not None:
        return Path(meipass)
    # Development run: project root is 3 levels up from this file
    # (src/sandbox_bridge/utils/paths.py -> project root).
    return Path(__file__).resolve().parents[3]
