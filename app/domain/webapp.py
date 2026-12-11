"""Mini App URL rules (pure).

Telegram opens Mini Apps only from a public HTTPS URL; `https://localhost` or a LAN address is
accepted by nobody's phone, so the bot treats such a `WEBAPP_URL` as "not configured".
"""

from __future__ import annotations

import ipaddress
from typing import Final
from urllib.parse import urlsplit

_LOCAL_SUFFIXES: Final = (".local", ".localhost", ".internal", ".lan")


def is_public_https_url(url: str) -> bool:
    """True for `https://<public host>[...]`: no localhost, private/loopback IP or .local name."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    if parts.scheme != "https" or not host:
        return False
    if host == "localhost" or host.endswith(_LOCAL_SUFFIXES):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." in host  # a bare name ("caddy") is never reachable from Telegram
    return address.is_global
