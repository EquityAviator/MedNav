"""Lifecycle helpers for fake-LLM Run A phases.

Starts a scripted LLM server and, when requested, a FHIR trace proxy, points
the running backend at them through its public config API, and restores the
original config afterwards. Test infrastructure only.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import MEDNAV_API_BASE, BUNDLE, redact, write_json  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def http_json(url: str, *, method: str = "GET", payload: Any | None = None, timeout: float = 15.0) -> tuple[int, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            return response.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body) if body else {}
        except json.JSONDecodeError:
            parsed = {"raw": body[:500]}
        return exc.code, parsed


def wait_for(url: str, *, attempts: int = 50, delay: float = 0.1) -> bool:
    for _ in range(attempts):
        try:
            status, _ = http_json(url, timeout=2.0)
            if status == 200:
                return True
        except Exception:
            pass
        time.sleep(delay)
    return False


def start_server(script: str, module: str, *, port: int, log: Path, extra: list[str] | None = None) -> subprocess.Popen[bytes]:
    stdout_path = log.with_suffix(log.suffix + ".stdout.log")
    stdout_path.parent.mkdir(parents=True, exist_ok=True)
    handle = stdout_path.open("wb")
    command = [
        sys.executable,
        str(HERE / module),
        "--host", "127.0.0.1",
        "--port", str(port),
    ]
    if module == "fake_llm_server.py":
        command += ["--script", script, "--log", str(log)]
    else:
        command += ["--log", str(log)]
    if extra:
        command += extra
    process = subprocess.Popen(command, stdout=handle, stderr=subprocess.STDOUT, cwd=str(ROOT))
    process._stdout_file = handle  # type: ignore[attr-defined]
    return process


def stop_server(process: subprocess.Popen[bytes] | None) -> None:
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    handle = getattr(process, "_stdout_file", None)
    if handle is not None:
        handle.close()


def snapshot_config(api_base: str) -> dict[str, Any]:
    status, config = http_json(f"{api_base}/api/config")
    if status != 200:
        raise RuntimeError(f"Cannot read backend config: HTTP {status}: {config}")
    return config


def restore_config(api_base: str, config: dict[str, Any]) -> tuple[int, Any]:
    llm = config.get("llm", {})
    update = {
        "llm": {
            "base_url": llm.get("base_url"),
            "model": llm.get("model"),
            "temperature": llm.get("temperature"),
            "max_tokens": llm.get("max_tokens"),
        },
        "fhir_base_url": config.get("fhir_base_url"),
        "allow_external_endpoints": bool(config.get("allow_external_endpoints")),
    }
    return http_json(f"{api_base}/api/config", method="PUT", payload=update)


@contextmanager
def fake_runtime(
    *,
    script_name: str = "fake_happy.json",
    llm_port: int = 1235,
    fhir_proxy_port: int = 8083,
    target_hapi: str = "http://127.0.0.1:8082/fhir",
    api_base: str = f"{MEDNAV_API_BASE}",
    use_fhir_proxy: bool = True,
) -> Iterator[dict[str, Any]]:
    evidence = BUNDLE / "00_env"
    evidence.mkdir(parents=True, exist_ok=True)
    original = snapshot_config(api_base)
    write_json(evidence / "settings_before_fake.json", redact(original))

    llm_log = BUNDLE / "06_dataflow" / "wire_trace" / "fake_llm_requests.jsonl"
    llm_log.parent.mkdir(parents=True, exist_ok=True)
    llm_log.write_text("", encoding="utf-8")
    llm_proc = start_server(
        str(HERE / "scripts" / script_name),
        "fake_llm_server.py",
        port=llm_port,
        log=llm_log,
    )
    context: dict[str, Any] = {
        "api_base": api_base,
        "original_config": original,
        "llm_port": llm_port,
        "llm_log": llm_log,
        "llm_process": llm_proc,
        "proxy_process": None,
    }
    try:
        if not wait_for(f"http://127.0.0.1:{llm_port}/v1/models"):
            raise RuntimeError("Fake LLM server did not become healthy")
        if use_fhir_proxy:
            proxy_log = BUNDLE / "06_dataflow" / "wire_trace" / "fhir_proxy.jsonl"
            proxy_log.write_text("", encoding="utf-8")
            import os
            os.environ["MEDNAV_TRACE"] = "1"
            proxy_proc = start_server(
                "",
                "fhir_trace_proxy.py",
                port=fhir_proxy_port,
                log=proxy_log,
                extra=["--target", target_hapi],
            )
            context["proxy_process"] = proxy_proc
            context["proxy_log"] = proxy_log
            if not wait_for(f"http://127.0.0.1:{fhir_proxy_port}/fhir/metadata", attempts=100):
                raise RuntimeError("FHIR trace proxy did not become healthy")

        update = {
            "llm": {
                "base_url": f"http://127.0.0.1:{llm_port}/v1",
                "model": "fake-mednav-model",
                "temperature": 0.2,
                "max_tokens": 2048,
            },
            "fhir_base_url": f"http://127.0.0.1:{fhir_proxy_port}/fhir" if use_fhir_proxy else target_hapi,
            "allow_external_endpoints": False,
        }
        status, applied = http_json(f"{api_base}/api/config", method="PUT", payload=update)
        if status != 200:
            raise RuntimeError(f"Cannot point backend at fake runtime: HTTP {status}: {applied}")
        context["applied_config"] = applied
        yield context
    finally:
        try:
            restore_config(api_base, original)
        finally:
            stop_server(context.get("proxy_process"))
            stop_server(llm_proc)
            if "MEDNAV_TRACE" in __import__("os").environ:
                __import__("os").environ.pop("MEDNAV_TRACE", None)
