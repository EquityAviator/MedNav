"""Universal result-record helpers for the MedNav Run A evidence bundle."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
# Run A stays the default; Run B and later runs select their bundle via environment
# so a sealed bundle is never written to by accident.
BUNDLE_NAME = os.environ.get("MEDNAV_BUNDLE", "20261216-0401_A-baseline_9548c29")
BUNDLE = ROOT / "test_results" / BUNDLE_NAME
RUN_LABEL = os.environ.get("MEDNAV_RUN_LABEL", "A-baseline")
# Backend under test; lets isolated agents target their own backend instance.
MEDNAV_API_BASE = os.environ.get("MEDNAV_API_BASE", "http://127.0.0.1:8000").rstrip("/")
LLM_MODE_REAL = "real:lm_studio/medgemma-2-e4b-it/Q4_K_XL"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def redact(value: Any) -> Any:
    """Redact secrets/home paths from any JSON-serializable value."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            secret_keys = ("authorization", "api_key", "apikey", "secret", "password", "credential")
            if lowered in {"token", "access_token", "refresh_token", "id_token"} or any(key in lowered for key in secret_keys):
                out[key] = "***REDACTED***"
            else:
                out[key] = redact(item)
        return out
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        text = value
        text = re.sub(r"(?i)(authorization\s*:\s*bearer\s+)\S+", r"\1***REDACTED***", text)
        text = re.sub(r"(?i)(api[_-]?key[\"'\s:=]+)[^\s,}\"']+", r"\1***REDACTED***", text)
        text = text.replace(str(Path.home()), "<HOME>").replace(Path.home().as_posix(), "<HOME>")
        text = text.replace("<HOME>\\OneDrive\\Documents\\MedNav", "<REPO>")
        text = text.replace("<HOME>/OneDrive/Documents/MedNav", "<REPO>")
        return text
    return value


def make_record(
    test_id: str,
    layer: str,
    title: str,
    *,
    status: str,
    llm_mode: str,
    expected: Any,
    observed: Any,
    evidence: Iterable[str] = (),
    design_ref: str = "",
    notes: str = "",
    started_at: str | None = None,
    duration_ms: int = 0,
) -> dict[str, Any]:
    allowed_layers = {
        "unit", "contract", "integration", "dataflow", "llm", "eval",
        "robustness", "privacy", "frontend", "performance",
    }
    if layer not in allowed_layers:
        raise ValueError(f"Unsupported layer: {layer}")
    if status not in {"pass", "fail", "error", "skip", "xfail"}:
        raise ValueError(f"Unsupported status: {status}")
    if not (llm_mode == "none" or llm_mode == "fake" or llm_mode.startswith("real:")):
        raise ValueError(f"Unsupported llm_mode: {llm_mode}")
    return {
        "test_id": test_id,
        "layer": layer,
        "title": title,
        "status": status,
        "llm_mode": llm_mode,
        "started_at": started_at or utc_now(),
        "duration_ms": int(duration_ms),
        "expected": redact(expected),
        "observed": redact(observed),
        "evidence": [str(p) for p in evidence],
        "design_ref": design_ref,
        "notes": notes,
    }


def write_jsonl(path: Path | str, records: Iterable[dict[str, Any]], *, append: bool = False) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with target.open(mode, encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(redact(record), ensure_ascii=False, default=str) + "\n")


def read_jsonl(path: Path | str) -> list[dict[str, Any]]:
    target = Path(path)
    if not target.exists():
        return []
    return [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_json(path: Path | str, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(redact(value), ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest(folder: Path | str, *, exclude_names: Iterable[str] = ()) -> list[str]:
    root = Path(folder)
    excluded = set(exclude_names)
    lines: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name in excluded:
            continue
        lines.append(f"{sha256_file(path)}  {path.relative_to(BUNDLE).as_posix()}")
    return lines


def write_manifest(path: Path | str, folder: Path | str, *, exclude_names: Iterable[str] = ()) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(manifest(folder, exclude_names=exclude_names)) + "\n", encoding="utf-8")


def env_flag(name: str = "MEDNAV_TRACE", default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}
