"""FHIR client package (P0-3). Talks only to the configured FHIR base URL."""

from app.fhir.client import (
    FHIRClient,
    FHIRConfig,
    FHIRHealth,
    bundle_resources,
    validate_resource_type,
)
from app.fhir.errors import (
    ExternalEndpointBlockedError,
    FHIRConfigError,
    FHIRConnectionError,
    FHIRError,
    FHIRHTTPError,
    FHIRNotFoundError,
    FHIRResponseError,
    FHIRTimeoutError,
)
from app.fhir.mappers import (
    patient_age,
    patient_display_name,
    patient_mrn,
    summarize_patient,
)

__all__ = [
    "ExternalEndpointBlockedError",
    "FHIRClient",
    "FHIRConfig",
    "FHIRConfigError",
    "FHIRConnectionError",
    "FHIRError",
    "FHIRHTTPError",
    "FHIRHealth",
    "FHIRNotFoundError",
    "FHIRResponseError",
    "FHIRTimeoutError",
    "bundle_resources",
    "patient_age",
    "patient_display_name",
    "patient_mrn",
    "summarize_patient",
    "validate_resource_type",
]
