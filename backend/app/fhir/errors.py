"""FHIR client exceptions."""

from __future__ import annotations

from app.config.net_guard import ExternalEndpointBlockedError

__all__ = [
    "ExternalEndpointBlockedError",
    "FHIRConfigError",
    "FHIRConnectionError",
    "FHIRError",
    "FHIRHTTPError",
    "FHIRNotFoundError",
    "FHIRResponseError",
    "FHIRTimeoutError",
]


class FHIRError(Exception):
    """Base class for all FHIR client errors."""


class FHIRConfigError(FHIRError):
    """Invalid FHIR client configuration."""


class FHIRConnectionError(FHIRError):
    """The FHIR server could not be reached."""


class FHIRTimeoutError(FHIRConnectionError):
    """The FHIR request timed out."""


class FHIRHTTPError(FHIRError):
    """The FHIR server returned a non-2xx HTTP status."""

    def __init__(
        self,
        status_code: int,
        body: str,
        url: str = "",
        outcome_message: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.body = body
        self.url = url
        self.outcome_message = outcome_message
        detail = outcome_message or body[:300]
        super().__init__(f"FHIR server returned HTTP {status_code} for {url}: {detail}")


class FHIRNotFoundError(FHIRHTTPError):
    """The requested FHIR resource was not found (HTTP 404)."""


class FHIRResponseError(FHIRError):
    """The FHIR server returned a 2xx response that is not valid FHIR JSON."""
