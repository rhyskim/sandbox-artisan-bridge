"""Application-wide logging configuration.

Writes to both the console and a rotating log file under the user's app
data directory (see utils.paths.log_file). Call configure_logging() once,
early in main.py, before any other module logs.
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

from sandbox_bridge.utils.paths import log_file

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_MAX_BYTES = 1_000_000
_BACKUP_COUNT = 3

# M10-4 (plan.md 3-2): the real-hardware investigation behind this
# milestone found the default INFO log nearly useless -- almost nothing
# below INFO was ever recorded. Setting this env var lets a user/support
# person re-run with full DEBUG output (e.g. HPTEMP polling, raw
# notification frame hex dumps) without needing a code change or a CLI
# flag this GUI-only app doesn't have.
_DEBUG_ENV_VAR = "SANDBOX_BRIDGE_DEBUG"

_configured = False


def configure_logging(level: int | None = None) -> None:
    """Idempotently configure the root logger with console + file handlers.

    `level`, when given explicitly, always wins -- a caller that knows
    exactly what it wants shouldn't have that overridden by an
    environment variable it may not even be aware exists. Only when
    `level` is left at its default (None) does `SANDBOX_BRIDGE_DEBUG`
    get consulted: any truthy value (non-empty, not "0") switches to
    DEBUG; unset/falsy keeps the historical default of INFO.
    """
    global _configured
    if _configured:
        return

    if level is None:
        debug_env = os.environ.get(_DEBUG_ENV_VAR, "")
        level = logging.DEBUG if debug_env.strip().lower() not in ("", "0", "false") else logging.INFO

    root = logging.getLogger()
    root.setLevel(level)

    formatter = logging.Formatter(_LOG_FORMAT)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    root.addHandler(console_handler)

    file_handler = RotatingFileHandler(
        log_file(), maxBytes=_MAX_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
