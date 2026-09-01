"""Best-effort audible notification helper.

Used by M10-1's "preheat target reached" alert and the M-notice-popup
safety alerts (cooling started, connection issues) -- a non-developer
user staring at a roaster, not the GUI, should still notice when
something needs their attention. This module only owns the *sound* half
of that notification; the visual `bell()` fallback (for platforms/
environments where `winsound` isn't available, e.g. macOS/Linux or a CI
box with no audio device) is a customtkinter widget concern and belongs
to the UI layer (ui/*.py) -- this function stays a plain, dependency-free
callable so it's trivial to monkeypatch in tests and to call from the
background asyncio thread without touching any widget.

Design constraint (claude.md's cross-platform principle + this module's
own contract): `import winsound` must never blow up module import on a
non-Windows platform, and notify() must never raise -- an audio failure
(no sound card, muted OS, sandboxed test runner, etc.) is a cosmetic
inconvenience, not something that should ever crash the bridge or a
roast in progress.

M-notice-popup (2026-09-01): plays a bundled custom ringtone
(assets/sounds/notification.wav, user-sourced from Pixabay -- Pixabay
License, free for commercial use, no attribution required) instead of
the generic system beep, so the alert is more likely to actually be
noticed over roaster/fan noise. `winsound.PlaySound()` only supports WAV
(not MP3) -- the original Pixabay download was MP3 and was converted to
WAV once at development time (not a runtime dependency); see this
module's own directory for the resulting asset. Falls back to
`MessageBeep()` (old behavior) if the WAV is missing or fails to play,
so a corrupted/missing asset degrades gracefully instead of losing sound
entirely.
"""

from __future__ import annotations

from sandbox_bridge.utils.paths import bundled_root
from sandbox_bridge.utils.logging_setup import get_logger

logger = get_logger(__name__)

_SOUND_RELATIVE_PATH = ("assets", "sounds", "notification.wav")


def notify() -> bool:
    """Play the bundled notification sound, best-effort.

    Returns True if a sound was actually played (Windows + winsound
    available and playback didn't raise), False otherwise -- callers
    (ui/main_window.py) are expected to fall back to `widget.bell()` when
    this returns False, since that fallback needs a live Tk widget this
    module deliberately knows nothing about.

    All exceptions are swallowed and logged at debug level: a missing
    audio device or an unsupported platform must never propagate up into
    BLE/websocket code that happens to trigger a notification.
    """
    try:
        import winsound
    except ImportError:
        # Not on Windows (or winsound otherwise unavailable) -- nothing
        # more this function can do; UI-layer bell() fallback handles it.
        return False

    sound_path = bundled_root().joinpath(*_SOUND_RELATIVE_PATH)
    if sound_path.is_file():
        try:
            # SND_ASYNC: returns immediately rather than blocking the
            # caller (the background asyncio thread, in most call sites)
            # for the ~2s duration of the clip.
            winsound.PlaySound(str(sound_path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
        except Exception as exc:  # pragma: no cover - depends on host audio hw
            logger.debug("winsound.PlaySound(%s) failed: %s", sound_path, exc)
            # Fall through to the MessageBeep fallback below.
    else:
        logger.debug("Notification sound asset not found at %s -- falling back.", sound_path)

    try:
        winsound.MessageBeep()
        return True
    except Exception as exc:  # pragma: no cover - depends on host audio hw
        logger.debug("winsound.MessageBeep failed: %s", exc)
        return False


def notify_system_beep() -> bool:
    """Play the plain OS "ding" (winsound.MessageBeep), never the bundled
    custom ringtone.

    Real-hardware feedback (2026-09-01): the "BLE disconnected, retrying"
    popup should sound like a neutral system alert, not the same custom
    notification.wav used for "good news" events (reconnected, cooling
    started) -- reusing that tone for the very first, most alarming signal
    in a disconnect would blur the two apart. Same swallow-everything
    contract as notify() above: never raises, returns False on any
    failure or non-Windows platform.
    """
    try:
        import winsound
    except ImportError:
        return False
    try:
        winsound.MessageBeep()
        return True
    except Exception as exc:  # pragma: no cover - depends on host audio hw
        logger.debug("winsound.MessageBeep failed: %s", exc)
        return False
