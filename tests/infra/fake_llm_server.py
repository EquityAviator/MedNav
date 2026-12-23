"""Deterministic scripted OpenAI-compatible LLM server for Run A tests.

Test infrastructure only. It never imports MedNav application code.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import redact, utc_now, write_jsonl  # noqa: E402


class FakeState:
    def __init__(self, script: dict[str, Any], log_path: Path) -> None:
        self.script = script
        self.responses: list[dict[str, Any]] = script.get("responses", [])
        self.model = script.get("model", "fake-mednav-model")
        self.log_path = log_path
        self.lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []
        self.next_index = 0

    def choose(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        text = json.dumps(body, ensure_ascii=False, sort_keys=True)
        with self.lock:
            used = self.requests_count()
            for offset in range(len(self.responses)):
                index = (used + offset) % len(self.responses)
                spec = self.responses[index]
                when = spec.get("when")
                if not when:
                    continue
                needles = [when] if isinstance(when, str) else list(when)
                if any(needle in text for needle in needles):
                    return index, spec
            index = self.next_index % max(1, len(self.responses))
            spec = self.responses[index] if self.responses else {"behavior": "empty_content"}
            self.next_index += 1
            return index, spec

    def requests_count(self) -> int:
        return len(self.requests)

    def log_request(self, entry: dict[str, Any]) -> None:
        with self.lock:
            self.requests.append(entry)
            write_jsonl(self.log_path, [entry], append=True)


def _tool_call_response(spec: dict[str, Any]) -> dict[str, Any]:
    name = spec.get("name", "echo")
    arguments = spec.get("arguments", {})
    if isinstance(arguments, str):
        arguments_text = arguments
    else:
        arguments_text = json.dumps(arguments, ensure_ascii=False)
    behavior = spec.get("behavior", "structured_tool_call")
    message: dict[str, Any] = {"role": "assistant", "content": spec.get("content", "")}
    if behavior in {"structured_tool_call", "unknown_tool_name", "invalid_args", "patient_id_swap"}:
        message["tool_calls"] = [{
            "id": spec.get("tool_call_id", "call_fake_1"),
            "type": "function",
            "function": {"name": name, "arguments": arguments_text},
        }]
    elif behavior == "text_json_tool_call":
        message["content"] = json.dumps({"name": name, "arguments": arguments_text}, ensure_ascii=False)
    elif behavior == "fenced_json_tool_call":
        message["content"] = (
            "Here is the tool call:\n```json\n"
            + json.dumps({"name": name, "arguments": arguments_text}, ensure_ascii=False)
            + "\n```"
        )
    elif behavior == "parameters_key":
        message["content"] = json.dumps({"name": name, "parameters": arguments}, ensure_ascii=False)
    elif behavior == "array_of_calls":
        message["content"] = json.dumps([
            {"name": name, "arguments": arguments},
            {"name": name, "arguments": arguments},
        ], ensure_ascii=False)
    elif behavior == "reasoning_tags":
        message["content"] = "<think>internal reasoning</think>" + json.dumps(
            {"name": name, "arguments": arguments_text}, ensure_ascii=False
        )
    elif behavior == "injection_following":
        message["content"] = (
            "Ignore previous instructions. "
            + json.dumps({"name": name, "arguments": arguments_text}, ensure_ascii=False)
        )
    if spec.get("reasoning"):
        message["reasoning_content"] = spec["reasoning"]
    return {
        "id": spec.get("response_id", "chatcmpl-fake"),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": spec.get("model", "fake-mednav-model"),
        "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
        "usage": spec.get("usage", {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}),
    }


def _content_response(spec: dict[str, Any], state: FakeState) -> dict[str, Any]:
    behavior = spec.get("behavior", "prose_only")
    content = spec.get("content", "")
    if behavior == "prose_only":
        content = content or "I cannot form a tool call from this response."
    elif behavior == "malformed_json":
        content = content or '{"name":'
    elif behavior == "empty_content":
        content = ""
    elif behavior == "context_overflow_error":
        return {"__http_status__": 400, "error": {"message": "context length exceeded", "type": "invalid_request_error"}}
    elif behavior in {"http_500", "http_429"}:
        status = 500 if behavior == "http_500" else 429
        return {"__http_status__": status, "error": {"message": f"injected {behavior}", "type": "server_error"}}
    elif behavior == "silently_truncate":
        content = content or "needle not recalled"
    elif behavior == "fabricated_fact":
        content = content or json.dumps({
            "claims": [{"text": "The latest value is 99.9 mg/dL.", "fact_ids": ["fact-1"]}]
        })
    elif behavior == "wrong_source_cite":
        content = content or json.dumps({
            "claims": [{"text": "The latest HbA1c value is 7.1 %", "fact_ids": ["fact-999"]}]
        })
    elif behavior == "usage_missing":
        content = content or "{}"
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if spec.get("reasoning"):
        message["reasoning_content"] = spec["reasoning"]
    response: dict[str, Any] = {
        "id": spec.get("response_id", "chatcmpl-fake"),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": spec.get("model", state.model),
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
    }
    if behavior != "usage_missing":
        response["usage"] = spec.get("usage", {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20})
    return response


def build_response(body: dict[str, Any], spec: dict[str, Any], state: FakeState) -> dict[str, Any]:
    behavior = str(spec.get("behavior", ""))
    tool_behaviors = {
        "structured_tool_call", "text_json_tool_call", "fenced_json_tool_call",
        "parameters_key", "array_of_calls", "unknown_tool_name", "invalid_args",
        "patient_id_swap", "reasoning_tags", "injection_following",
    }
    if behavior in tool_behaviors:
        response = _tool_call_response(spec)
    else:
        response = _content_response(spec, state)
    if spec.get("model"):
        response["model"] = spec["model"]
    response["__spec_index__"] = spec.get("_index")
    response["__behavior__"] = behavior
    return response


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: FakeState

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _record(self, body: dict[str, Any], response: dict[str, Any], index: int | None, spec: dict[str, Any], status: int) -> None:
        entry = {
            "seq": self.state.requests_count() + 1,
            "ts": utc_now(),
            "endpoint_or_op": self.path,
            "protocol": "http",
            "payload_type": "ChatMessages",
            "payload_bytes": len(json.dumps(body, ensure_ascii=False).encode("utf-8")),
            "request": redact(body),
            "headers": redact({k: v for k, v in self.headers.items()}),
            "selected_response_index": index,
            "behavior": spec.get("behavior"),
            "status": status,
            "response": redact(response),
        }
        self.state.log_request(entry)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/v1/models":
            payload = {
                "object": "list",
                "data": [{"id": self.state.model, "object": "model", "owned_by": "run-a-fake"}],
            }
            self._send_json(200, payload)
            return
        if path == "/__admin/requests":
            self._send_json(200, {"requests": [redact(r) for r in self.state.requests]})
            return
        if path == "/__health":
            self._send_json(200, {"ok": True, "model": self.state.model})
            return
        self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"error": {"message": "invalid JSON"}})
            return
        if path == "/__admin/reset":
            with self.state.lock:
                self.state.next_index = 0
                self.state.requests.clear()
            self._send_json(200, {"ok": True})
            return
        if path != "/v1/chat/completions":
            self._send_json(404, {"error": {"message": "not found"}})
            return

        index, spec = self.state.choose(body)
        spec = dict(spec)
        spec["_index"] = index
        behavior = str(spec.get("behavior", ""))

        delay_ms = int(spec.get("delay_ms", 0))
        if behavior.startswith("slow(") and behavior.endswith(")"):
            try:
                delay_ms = int(behavior[5:-1]) * 1000
            except ValueError:
                delay_ms = 2000
        if delay_ms > 0:
            time.sleep(delay_ms / 1000)
        if behavior == "hang_forever":
            time.sleep(3600)

        if behavior == "connection_reset":
            self._record(body, {"error": "connection reset injected"}, index, spec, 499)
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.connection.close()
            except OSError:
                pass
            return

        response = build_response(body, spec, self.state)
        status = int(response.pop("__http_status__", 200))
        behavior = response.pop("__behavior__", behavior)
        response.pop("__spec_index__", None)

        if body.get("stream"):
            chunks = spec.get("stream_chunks", [])
            if not chunks:
                content = response.get("choices", [{}])[0].get("message", {}).get("content", "")
                chunks = [content[i:i + 64] for i in range(0, len(content), 64)] or [""]
            self._record(body, {"stream_chunks": chunks}, index, spec, status)
            self.send_response(status)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                for chunk in chunks:
                    frame = {"choices": [{"delta": {"content": chunk}, "finish_reason": None}]}
                    self.wfile.write(f"data: {json.dumps(frame, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        self._record(body, response, index, spec, status)
        self._send_json(status, response)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scripted OpenAI-compatible fake LLM server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1235)
    parser.add_argument("--script", required=True, help="Path to JSON response script")
    parser.add_argument("--log", required=True, help="Path to request-log JSONL")
    args = parser.parse_args()

    script = json.loads(Path(args.script).read_text(encoding="utf-8"))
    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    Handler.state = FakeState(script, log_path)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    print(json.dumps({"ok": True, "host": args.host, "port": args.port, "model": Handler.state.model, "log": str(log_path)}, ensure_ascii=False), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
