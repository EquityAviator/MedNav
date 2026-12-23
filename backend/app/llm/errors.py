"""LLM client exceptions."""

from __future__ import annotations

from app.config.net_guard import ExternalEndpointBlockedError

__all__ = [
    "ExternalEndpointBlockedError",
    "LLMConfigError",
    "LLMConnectionError",
    "LLMError",
    "LLMHTTPError",
    "LLMResponseError",
    "LLMTimeoutError",
]


class LLMError(Exception):
    """Base class for all LLM client errors."""


class LLMConfigError(LLMError):
    """Invalid client configuration (missing base_url/model, bad URL, ...)."""


class LLMConnectionError(LLMError):
    """The LLM server could not be reached (connection refused, DNS, ...)."""


class LLMTimeoutError(LLMConnectionError):
    """The LLM request timed out."""


class LLMHTTPError(LLMError):
    """The LLM server returned a non-2xx HTTP status."""

    def __init__(self, status_code: int, body: str, url: str = "") -> None:
        self.status_code = status_code
        self.body = body
        self.url = url
        super().__init__(f"LLM server returned HTTP {status_code} for {url}: {body[:300]}")


class LLMResponseError(LLMError):
    """The LLM server returned a 2xx response that is not a valid completion."""
