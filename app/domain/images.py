"""Image input rules: which files we accept and how we recognise them (by content, not name)."""

from __future__ import annotations

from typing import Final

JPEG: Final = "image/jpeg"
PNG: Final = "image/png"
WEBP: Final = "image/webp"
ALLOWED_IMAGE_TYPES: Final = frozenset({JPEG, PNG, WEBP})

# The Bot API only lets bots download files up to 20 MB.
TELEGRAM_DOWNLOAD_LIMIT_BYTES: Final = 20 * 1024 * 1024


def sniff_image_type(data: bytes) -> str | None:
    """MIME type from the file's magic bytes; None for anything but JPEG / PNG / WebP."""
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    return None


def is_allowed_image_mime(mime_type: str | None) -> bool:
    """A document's declared MIME type (as sent by Telegram) is one we can read."""
    return (mime_type or "").split(";")[0].strip().lower() in ALLOWED_IMAGE_TYPES


def is_too_large(size: int | None, max_bytes: int) -> bool:
    """Unknown size (None) is not rejected here — the download itself is capped too."""
    return size is not None and size > max_bytes
