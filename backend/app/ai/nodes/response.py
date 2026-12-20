"""Spoken-response formatting and TTS-readiness sanitization."""

from __future__ import annotations

import re

_MARKDOWN_DECORATION_RE = re.compile(r"(\*\*|__|\*|`{1,3}|#{1,6}\s*)")
_BULLET_LINE_RE = re.compile(r"^\s*[-*•]\s+", re.MULTILINE)
_URL_RE = re.compile(r"https?://\S+")
_WHITESPACE_RE = re.compile(r"\s+")


def sanitize_spoken_response(text: str) -> str:
    """Remove markdown, bullet symbols, and raw URLs so TTS reads responses naturally."""
    cleaned = _URL_RE.sub("", text or "")
    cleaned = _BULLET_LINE_RE.sub("", cleaned)
    cleaned = _MARKDOWN_DECORATION_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return cleaned[:1000] if cleaned else text.strip()[:1000]
