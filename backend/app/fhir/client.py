"""Local HAPI FHIR R4 client (P0-3).

Default base URL: http://127.0.0.1:8080/fhir (Docker, embedded H2).
Supports basic patient listing and resource reading. Unreachable servers and
hard HTTP errors raise typed exceptions so the agent can map them to
``source_unavailable`` (distinct from an empty result set -> ``no_data``).
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote, urlparse

import httpx

from app.config.defaults import FHIR_BASE_URL_DEFAULT
from app.config.net_guard import ensure_endpoint_allowed
from app.fhir.errors import (
    ExternalEndpointBlockedError,
    FHIRConfigError,
    FHIRConnectionError,
    FHIRHTTPError,
    FHIRNotFoundError,
    FHIRResponseError,
    FHIRTimeoutError,
)

PAGE_SIZE = 200
MAX_PAGES = 100
# Record types read for a long chart; each is searchable by ``patient``.
RECORD_TYPES = (
    "Observation", "Condition", "MedicationRequest", "MedicationStatement", "AllergyIntolerance",
    "Immunization", "Encounter", "Procedure", "DiagnosticReport", "DocumentReference",
)

_RESOURCE_TYPE_RE = re.compile(r"^[A-Z][A-Za-z]+$")


def validate_resource_type(resource_type: str) -> str:
    """Reject invalid resource types before they are interpolated into a URL path."""
    if not isinstance(resource_type, str) or not _RESOURCE_TYPE_RE.match(resource_type):
        raise ValueError(f"Invalid FHIR resource type: {resource_type!r}")
    return resource_type


def bundle_resources(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the resources inside a search Bundle (empty list when no entries)."""
    if not isinstance(bundle, dict):
        return []
    entries = bundle.get("entry")
    if not isinstance(entries, list):
        return []
    resources: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("resource"), dict):
            resources.append(entry["resource"])
    return resources


def _extract_outcome_message(body: str) -> str | None:
    """Pull a readable diagnostic from a FHIR OperationOutcome body, if present."""
    try:
        import json

        data = json.loads(body)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("resourceType") != "OperationOutcome":
        return None
    issues = data.get("issue")
    if isinstance(issues, list):
        for issue in issues:
            if not isinstance(issue, dict):
                continue
            diagnostics = issue.get("diagnostics")
            if isinstance(diagnostics, str) and diagnostics.strip():
                return diagnostics.strip()
            details = issue.get("details")
            if isinstance(details, dict):
                text = details.get("text")
                if isinstance(text, str) and text.strip():
                    return text.strip()
    return None


@dataclass(frozen=True)
class FHIRConfig:
    """Runtime configuration for the local FHIR server."""

    base_url: str = FHIR_BASE_URL_DEFAULT
    timeout_seconds: float = 15.0
    allow_external_endpoints: bool = False

    def validate(self) -> None:
        if not isinstance(self.base_url, str) or not self.base_url.strip():
            raise FHIRConfigError("FHIR base_url is required")
        if urlparse(self.base_url).scheme not in ("http", "https"):
            raise FHIRConfigError(f"FHIR base_url must be http(s): {self.base_url!r}")
        try:
            ensure_endpoint_allowed(
                self.base_url,
                allow_external=self.allow_external_endpoints,
                label="FHIR endpoint",
            )
        except ExternalEndpointBlockedError as exc:
            raise ExternalEndpointBlockedError(str(exc)) from exc


@dataclass
class FHIRHealth:
    """Result of a FHIR metadata/health check."""

    reachable: bool
    status: Literal["ok", "unreachable", "error"]
    fhir_version: str | None = None
    software: str | None = None
    error: str | None = None
    latency_ms: int = 0


class FHIRClient:
    """Async FHIR R4 client restricted to the configured base URL."""

    def __init__(
        self,
        config: FHIRConfig | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config or FHIRConfig()
        self.config.validate()
        self._base = self.config.base_url.rstrip("/")
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=self.config.timeout_seconds)

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> FHIRClient:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    # ------------------------------------------------------------------ internal
    async def _request(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self._base}/{path.lstrip('/')}"
        try:
            response = await self._http.get(
                url,
                params=params,
                headers={"Accept": "application/fhir+json"},
            )
        except httpx.TimeoutException as exc:
            raise FHIRTimeoutError(f"FHIR request timed out: {url}") from exc
        except httpx.RequestError as exc:
            raise FHIRConnectionError(f"FHIR server unreachable at {url}: {exc}") from exc

        if response.status_code == 404:
            body = response.text
            raise FHIRNotFoundError(404, body, url, _extract_outcome_message(body))
        if response.status_code >= 400:
            body = response.text
            raise FHIRHTTPError(
                response.status_code,
                body,
                url,
                _extract_outcome_message(body),
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise FHIRResponseError(f"FHIR server returned non-JSON response from {url}") from exc
        if not isinstance(data, dict):
            raise FHIRResponseError(f"FHIR response from {url} is not a JSON object")
        return data

    # ------------------------------------------------------------------ public API
    async def check_health(self) -> FHIRHealth:
        """Check reachability via the FHIR CapabilityStatement (``/metadata``)."""
        started = time.perf_counter()
        try:
            data = await self._request("metadata")
        except FHIRTimeoutError as exc:
            return FHIRHealth(
                reachable=False,
                status="unreachable",
                error=str(exc),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        except FHIRConnectionError as exc:
            return FHIRHealth(
                reachable=False,
                status="unreachable",
                error=str(exc),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        except (FHIRHTTPError, FHIRResponseError) as exc:
            return FHIRHealth(
                reachable=True,
                status="error",
                error=str(exc),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )

        software_info = data.get("software") if isinstance(data.get("software"), dict) else {}
        return FHIRHealth(
            reachable=True,
            status="ok",
            fhir_version=data.get("fhirVersion") if isinstance(data.get("fhirVersion"), str) else None,
            software=software_info.get("name") if isinstance(software_info.get("name"), str) else None,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    async def list_patients(
        self,
        *,
        limit: int = 20,
        name: str | None = None,
    ) -> list[dict[str, Any]]:
        """List Patient resources.

        Note: HAPI rejects/empties ``_sort=-_lastUpdated`` on Patient, so only
        a bounded ``_count`` is sent.
        """
        if limit <= 0:
            raise ValueError("limit must be positive")
        params: dict[str, Any] = {"_count": str(limit)}
        if name:
            params["name"] = name
        bundle = await self._request("Patient", params=params)
        return bundle_resources(bundle)

    async def get_patient(self, patient_id: str) -> dict[str, Any]:
        """Read a single Patient resource."""
        if not isinstance(patient_id, str) or not patient_id.strip():
            raise ValueError("patient_id is required")
        return await self._request(f"Patient/{quote(patient_id.strip(), safe='')}")

    async def search_bundle(
        self,
        resource_type: str,
        *,
        params: dict[str, Any] | None = None,
        count: int | None = None,
    ) -> dict[str, Any]:
        """Search resources of one type and return the raw Bundle (with ``total``)."""
        validate_resource_type(resource_type)
        query: dict[str, Any] = dict(params or {})
        if count is not None:
            if count <= 0:
                raise ValueError("count must be positive")
            query["_count"] = str(count)
        return await self._request(resource_type, params=query or None)

    async def search_resources(
        self,
        resource_type: str,
        *,
        params: dict[str, Any] | None = None,
        count: int | None = None,
    ) -> list[dict[str, Any]]:
        """Search resources of one type and return the Bundle's resources."""
        bundle = await self.search_bundle(resource_type, params=params, count=count)
        return bundle_resources(bundle)

    async def get_resource(self, resource_type: str, resource_id: str) -> dict[str, Any]:
        """Read one resource by type and id."""
        validate_resource_type(resource_type)
        if not isinstance(resource_id, str) or not resource_id.strip():
            raise ValueError("resource_id is required")
        return await self._request(
            f"{resource_type}/{quote(resource_id.strip(), safe='')}"
        )

    async def get_patient_everything(
        self,
        patient_id: str,
        *,
        resource_types: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Run ``Patient/{id}/$everything`` and return all resources, across every page.

        The server returns one page at a time. Reading only the first made a type that
        starts on a later page look absent ("no allergies") for any long record.
        """
        if not isinstance(patient_id, str) or not patient_id.strip():
            raise ValueError("patient_id is required")
        params: dict[str, Any] = {"_count": str(PAGE_SIZE)}
        if resource_types:
            for resource_type in resource_types:
                validate_resource_type(resource_type)
            params["_type"] = ",".join(resource_types)
        bundle = await self._request(
            f"Patient/{quote(patient_id.strip(), safe='')}/$everything",
            params=params,
        )
        if self._next_path(bundle) is None:
            return bundle_resources(bundle)
        # A long record. HAPI's own $everything paging can fail part-way (HTTP 500), so
        # read each record type in full with ordinary searches instead.
        patient = await self.get_patient(patient_id)
        found = await asyncio.gather(
            *(self._all_of_type(t, patient_id.strip()) for t in resource_types or RECORD_TYPES if t != "Patient")
        )
        return [patient, *(r for group in found for r in group)]

    async def _all_of_type(self, resource_type: str, patient_id: str) -> list[dict[str, Any]]:
        bundle = await self._request(resource_type, params={"patient": patient_id, "_count": str(PAGE_SIZE)})
        resources = bundle_resources(bundle)
        for _ in range(MAX_PAGES):
            path = self._next_path(bundle)
            if path is None:
                return resources
            bundle = await self._request(path)
            resources.extend(bundle_resources(bundle))
        # An incomplete record must never pass for a complete one.
        raise FHIRResponseError(f"{resource_type} records exceed {MAX_PAGES} pages")

    def _next_path(self, bundle: dict[str, Any]) -> str | None:
        """Path of the next page, or None. Links outside the configured server are refused."""
        for link in bundle.get("link") or []:
            if not isinstance(link, dict) or link.get("relation") != "next":
                continue
            url, base = urlparse(str(link.get("url") or "")), urlparse(self._base)
            if (url.scheme, url.netloc) != (base.scheme, base.netloc) or not url.path.startswith(base.path):
                raise FHIRResponseError("FHIR next-page link points outside the configured server")
            path = url.path[len(base.path) :].lstrip("/")
            return f"{path}?{url.query}" if url.query else path
        return None
