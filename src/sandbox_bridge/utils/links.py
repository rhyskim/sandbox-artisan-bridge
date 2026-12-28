"""External web links (single source of truth for the site URL)."""

from __future__ import annotations

SITE_URL = "https://roastlink.rhyskim.workers.dev"

_SUPPORTED_LANGUAGES = ("ko", "en")


def feedback_url(language: str) -> str:
    """URL of the site's feedback/updates section in `language` (falls back to en)."""
    lang = language if language in _SUPPORTED_LANGUAGES else "en"
    return f"{SITE_URL}/{lang}/updates/#feedback"
