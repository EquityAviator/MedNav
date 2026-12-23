"""Network privacy guard shared by LLM and FHIR clients (Architecture §6.1).

Default policy: only loopback endpoints are allowed. Non-loopback URLs are
blocked unless the user explicitly enables the external-endpoint override.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse


class ExternalEndpointBlockedError(Exception):
    """Non-loopback endpoint used while the external-endpoint override is off."""


def is_loopback_url(url: str) -> bool:
    """True when ``url`` is http(s) and points at loopback (localhost/127.0.0.0/8/::1)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def ensure_endpoint_allowed(url: str, *, allow_external: bool, label: str = "endpoint") -> None:
    """Raise ``ExternalEndpointBlockedError`` if a non-loopback URL is not permitted."""
    if not allow_external and not is_loopback_url(url):
        raise ExternalEndpointBlockedError(
            f"Blocked non-loopback {label}. Enable 'Allow external endpoints' "
            "in Settings to use it."
        )
