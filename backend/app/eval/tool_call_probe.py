"""Tool-call reliability probe (P0-6, mandatory before LangGraph nodes).

Runs 10 tool-call prompts × N trials per backend and records:
- structured tool-call %
- text-fallback tool-call %
- unparseable %
- schema-valid and expected-match counts
- median latency per call

Gate (SDLC §4.4): if any backend scores below 80% structured-call validity
WITHOUT the fallback parser, the fallback parser is a hard dependency.
If a backend is below 80% WITH the fallback parser, it is unsupported.

Usage (from backend/):
    python -m app.eval.tool_call_probe \
        --backend "lm_studio=http://127.0.0.1:1234/v1=medgemma-2-e4b" \
        --backend "ollama=http://127.0.0.1:11434/v1=medgemma2:e4b" \
        --trials 5 --output ../tests/tool_call_probe_results_2026-12-15.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.llm.client import ConfigurableLLMClient, LLMConfig
from app.llm.tool_call_parser import ToolCall

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_patient_data_manifest",
            "description": "Return the FHIR resource types and codes available for a patient.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {
                        "type": "string",
                        "description": "The FHIR Patient resource id.",
                    }
                },
                "required": ["patient_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_patient_fhir_resource",
            "description": (
                "Retrieve FHIR resources of one type for a patient, optionally "
                "filtered by a clinical code (e.g. a LOINC code)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string", "description": "The FHIR Patient resource id."},
                    "resource_type": {
                        "type": "string",
                        "description": "FHIR resource type such as Observation, Condition, MedicationRequest, Encounter.",
                    },
                    "code_filter": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        "description": "Optional code filter (e.g. LOINC code).",
                    },
                },
                "required": ["patient_id", "resource_type"],
            },
        },
    },
]

TOOL_NAMES = {tool["function"]["name"] for tool in TOOL_SCHEMAS}


@dataclass(frozen=True)
class ProbePrompt:
    """One fixed tool-call prompt with its expected tool and required arguments."""

    id: str
    text: str
    expected_tool: str
    expected_args: dict[str, str]


PROMPTS: list[ProbePrompt] = [
    ProbePrompt(
        "manifest-1",
        "Get the available data types for patient pat-001.",
        "get_patient_data_manifest",
        {"patient_id": "pat-001"},
    ),
    ProbePrompt(
        "manifest-2",
        "What FHIR resources exist in the record of patient 12345?",
        "get_patient_data_manifest",
        {"patient_id": "12345"},
    ),
    ProbePrompt(
        "manifest-3",
        "List the resource types available for patient p-77.",
        "get_patient_data_manifest",
        {"patient_id": "p-77"},
    ),
    ProbePrompt(
        "manifest-4",
        "Before answering, inspect the record inventory for patient pat-009.",
        "get_patient_data_manifest",
        {"patient_id": "pat-009"},
    ),
    ProbePrompt(
        "resource-1",
        "Fetch the Observation resources for patient pat-001.",
        "get_patient_fhir_resource",
        {"patient_id": "pat-001", "resource_type": "Observation"},
    ),
    ProbePrompt(
        "resource-2",
        "Retrieve Condition records for patient pat-002.",
        "get_patient_fhir_resource",
        {"patient_id": "pat-002", "resource_type": "Condition"},
    ),
    ProbePrompt(
        "resource-3",
        "Get MedicationRequest entries for patient pat-003.",
        "get_patient_fhir_resource",
        {"patient_id": "pat-003", "resource_type": "MedicationRequest"},
    ),
    ProbePrompt(
        "resource-4",
        "Pull Encounter data for patient pat-004.",
        "get_patient_fhir_resource",
        {"patient_id": "pat-004", "resource_type": "Encounter"},
    ),
    ProbePrompt(
        "resource-5",
        "Retrieve AllergyIntolerance resources for patient pat-005.",
        "get_patient_fhir_resource",
        {"patient_id": "pat-005", "resource_type": "AllergyIntolerance"},
    ),
    ProbePrompt(
        "resource-6",
        "Get DiagnosticReport resources for patient pat-007 with code 4548-4.",
        "get_patient_fhir_resource",
        {"patient_id": "pat-007", "resource_type": "DiagnosticReport", "code_filter": "4548-4"},
    ),
]


def _type_ok(prop: dict[str, Any], value: Any) -> bool:
    if "anyOf" in prop and isinstance(prop["anyOf"], list):
        for option in prop["anyOf"]:
            if isinstance(option, dict) and _type_ok(option, value):
                return True
        return False
    expected = prop.get("type")
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _find_tool_schema(tool_name: str) -> dict[str, Any] | None:
    for tool in TOOL_SCHEMAS:
        if tool["function"]["name"] == tool_name:
            return tool
    return None


def validate_call(call: ToolCall | None, prompt: ProbePrompt) -> tuple[bool, bool]:
    """Return (schema_valid, expected_match) for a parsed tool call."""
    if call is None:
        return False, False
    schema = _find_tool_schema(call.name)
    if schema is None:
        return False, False
    params = schema["function"]["parameters"]
    props = params.get("properties", {})
    required = params.get("required", [])
    args = call.arguments if isinstance(call.arguments, dict) else {}

    for key in required:
        if key not in args:
            return False, False
    for key, value in args.items():
        if key not in props:
            return False, False
        if not _type_ok(props[key], value):
            return False, False

    expected_match = call.name == prompt.expected_tool and all(
        args.get(key) == value for key, value in prompt.expected_args.items()
    )
    return True, expected_match


def _pct(count: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(100.0 * count / total, 1)


@dataclass
class BackendProbeResult:
    """Aggregate probe result for one backend/model."""

    label: str
    base_url: str
    model: str
    backend: str
    trials_per_prompt: int
    prompt_count: int
    total_calls: int = 0
    structured_count: int = 0
    structured_valid_count: int = 0
    text_fallback_count: int = 0
    text_fallback_valid_count: int = 0
    unparseable_count: int = 0
    schema_invalid_count: int = 0
    expected_match_count: int = 0
    parse_error_count: int = 0
    errors: list[str] = field(default_factory=list)
    latencies_ms: list[int] = field(default_factory=list)

    @property
    def structured_valid_pct(self) -> float:
        return _pct(self.structured_valid_count, self.total_calls)

    @property
    def text_fallback_pct(self) -> float:
        return _pct(self.text_fallback_count, self.total_calls)

    @property
    def unparseable_pct(self) -> float:
        return _pct(self.unparseable_count, self.total_calls)

    @property
    def structured_any_pct(self) -> float:
        return _pct(self.structured_count, self.total_calls)

    @property
    def valid_with_fallback_pct(self) -> float:
        return _pct(
            self.structured_valid_count + self.text_fallback_valid_count,
            self.total_calls,
        )

    @property
    def requires_fallback_parser(self) -> bool:
        return self.structured_valid_pct < 80.0

    @property
    def supported_with_fallback(self) -> bool:
        return self.valid_with_fallback_pct >= 80.0

    @property
    def median_latency_ms(self) -> int:
        return int(statistics.median(self.latencies_ms)) if self.latencies_ms else 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "base_url": self.base_url,
            "model": self.model,
            "backend": self.backend,
            "trials_per_prompt": self.trials_per_prompt,
            "prompt_count": self.prompt_count,
            "total_calls": self.total_calls,
            "counts": {
                "structured": self.structured_count,
                "structured_valid": self.structured_valid_count,
                "text_fallback": self.text_fallback_count,
                "text_fallback_valid": self.text_fallback_valid_count,
                "unparseable": self.unparseable_count,
                "schema_invalid": self.schema_invalid_count,
                "expected_match": self.expected_match_count,
                "parse_errors": self.parse_error_count,
            },
            "percentages": {
                "structured_any": self.structured_any_pct,
                "structured_valid": self.structured_valid_pct,
                "text_fallback": self.text_fallback_pct,
                "unparseable": self.unparseable_pct,
                "valid_with_fallback": self.valid_with_fallback_pct,
            },
            "median_latency_ms": self.median_latency_ms,
            "requires_fallback_parser": self.requires_fallback_parser,
            "supported_with_fallback": self.supported_with_fallback,
            "errors": self.errors[:20],
        }


async def run_probe_for_backend(
    label: str,
    config: LLMConfig,
    *,
    trials: int = 5,
    temperature: float = 0.0,
    prompts: Sequence[ProbePrompt] = PROMPTS,
    progress: Callable[[str], None] | None = None,
) -> BackendProbeResult:
    """Run the fixed prompts ``trials`` times against one backend."""
    if trials <= 0:
        raise ValueError("trials must be positive")
    client = ConfigurableLLMClient(config)
    result = BackendProbeResult(
        label=label,
        base_url=config.base_url,
        model=config.model,
        backend=client.backend,
        trials_per_prompt=trials,
        prompt_count=len(prompts),
    )
    try:
        for prompt in prompts:
            for trial in range(1, trials + 1):
                messages = [
                    {
                        "role": "system",
                        "content": (
                            "You are a clinical EHR navigation assistant. "
                            "Use the provided tools to answer. Call the single most appropriate tool."
                        ),
                    },
                    {"role": "user", "content": prompt.text},
                ]
                started = time.perf_counter()
                try:
                    chat = await client.chat(
                        messages,
                        tools=TOOL_SCHEMAS,
                        temperature=temperature,
                        max_tokens=256,
                    )
                except Exception as exc:  # noqa: BLE001 - record and continue probing
                    result.total_calls += 1
                    result.unparseable_count += 1
                    result.errors.append(f"{prompt.id} trial {trial}: {type(exc).__name__}: {exc}")
                    result.latencies_ms.append(int((time.perf_counter() - started) * 1000))
                    continue

                result.total_calls += 1
                result.latencies_ms.append(chat.latency_ms or int((time.perf_counter() - started) * 1000))
                result.parse_error_count += len(chat.parse_errors)
                schema_valid, expected_match = validate_call(chat.tool_call, prompt)

                if chat.tool_call_source == "structured":
                    result.structured_count += 1
                    if schema_valid:
                        result.structured_valid_count += 1
                    else:
                        result.schema_invalid_count += 1
                elif chat.tool_call_source == "text_fallback":
                    result.text_fallback_count += 1
                    if schema_valid:
                        result.text_fallback_valid_count += 1
                    else:
                        result.schema_invalid_count += 1
                else:
                    result.unparseable_count += 1

                if expected_match:
                    result.expected_match_count += 1
                if progress:
                    progress(
                        f"[{label}] {prompt.id} trial {trial}/{trials}: "
                        f"source={chat.tool_call_source} schema_valid={schema_valid} expected={expected_match}"
                    )
    finally:
        await client.aclose()
    return result


async def run_probe(
    backends: Iterable[tuple[str, LLMConfig]],
    *,
    trials: int = 5,
    temperature: float = 0.0,
    prompts: Sequence[ProbePrompt] = PROMPTS,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run the probe across all given backends and return a JSON-ready report."""
    results: list[BackendProbeResult] = []
    for label, config in backends:
        results.append(
            await run_probe_for_backend(
                label,
                config,
                trials=trials,
                temperature=temperature,
                prompts=prompts,
                progress=progress,
            )
        )
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "trials_per_prompt": trials,
        "prompt_count": len(prompts),
        "temperature": temperature,
        "backends": [r.to_dict() for r in results],
        "gate": {
            "min_structured_valid_pct_without_fallback": 80.0,
            "backend_count": len(results),
            "requires_two_backends": len(results) >= 2,
            "any_backend_requires_fallback_parser": any(r.requires_fallback_parser for r in results),
            "any_backend_unsupported": any(not r.supported_with_fallback for r in results),
        },
    }
    return report


def _parse_backend_spec(spec: str) -> tuple[str, LLMConfig]:
    parts = spec.split("=", 2)
    if len(parts) != 3:
        raise argparse.ArgumentTypeError(
            "backend spec must be LABEL=BASE_URL=MODEL, e.g. lm_studio=http://127.0.0.1:1234/v1=medgemma-2-e4b"
        )
    label, base_url, model = parts
    return label.strip(), LLMConfig(base_url=base_url.strip(), model=model.strip())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MedNav P0-6 tool-call reliability probe")
    parser.add_argument(
        "--backend",
        action="append",
        required=True,
        type=_parse_backend_spec,
        help="LABEL=BASE_URL=MODEL (repeatable)",
    )
    parser.add_argument("--trials", type=int, default=5, help="trials per prompt (default 5)")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--allow-external", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    backends = []
    for label, config in args.backend:
        if args.allow_external and not config.allow_external_endpoints:
            config = LLMConfig(
                base_url=config.base_url,
                model=config.model,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
                timeout_seconds=config.timeout_seconds,
                allow_external_endpoints=True,
            )
        backends.append((label, config))

    progress = None if args.quiet else print
    report = asyncio.run(
        run_probe(
            backends,
            trials=args.trials,
            temperature=args.temperature,
            progress=progress,
        )
    )
    text = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
