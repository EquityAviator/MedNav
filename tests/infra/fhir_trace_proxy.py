"""Loopback FHIR trace proxy for Run A dataflow evidence.

Only enabled logging when MEDNAV_TRACE=1. The proxy performs a plain GET
forward and does not alter request or response payloads.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import env_flag, redact, utc_now, write_jsonl  # noqa: E402


class ProxyState:
    def __init__(self, target: str, log_path: Path | None) -> None:
        self.target = target.rstrip("/")
        self.log_path = log_path
        self.seq = 0

    def record(self, entry: dict[str, Any]) -> None:
        if self.log_path is None:
            return
        self.seq += 1
        entry = {"seq": self.seq, "ts": utc_now(), **entry}
        write_jsonl(self.log_path, [redact(entry)], append=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: ProxyState

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _forward(self, method: str) -> None:
        source_path = self.path
        parsed = urllib.parse.urlparse(source_path)
        suffix = parsed.path
        if suffix.startswith("/fhir"):
            suffix = suffix[5:]
        target_url = f"{self.state.target}{suffix}"
        if parsed.query:
            target_url += f"?{parsed.query}"
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else None
        req = urllib.request.Request(target_url, data=body, method=method)
        for key, value in self.headers.items():
            if key.lower() in {"host", "content-length", "accept-encoding"}:
                continue
            req.add_header(key, value)
        req.add_header("Accept-Encoding", "identity")
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                payload = response.read()
                status = response.status
                headers = {k: v for k, v in response.getheaders()}
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            status = exc.code
            headers = {k: v for k, v in exc.headers.items()}
        except urllib.error.URLError as exc:
            payload = json.dumps({"error": str(exc.reason)}).encode("utf-8")
            status = 502
            headers = {"Content-Type": "application/json"}

        parsed: Any = None
        if payload:
            try:
                parsed = json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = {"raw_bytes": len(payload)}
        resource_count = 0
        if isinstance(parsed, dict):
            if isinstance(parsed.get("entry"), list):
                resource_count = len(parsed["entry"])
            elif parsed.get("resourceType"):
                resource_count = 1
        self.state.record({
            "boundary": "B3/B4",
            "direction": "request",
            "protocol": "http",
            "endpoint_or_op": f"{method} {source_path}",
            "payload_type": "FHIR search URL",
            "payload_bytes": len(source_path.encode("utf-8")),
            "payload": urllib.parse.parse_qs(urllib.parse.urlparse(source_path).query),
            "status": status,
        })
        self.state.record({
            "boundary": "B3/B4",
            "direction": "response",
            "protocol": "http",
            "endpoint_or_op": f"{method} {source_path}",
            "payload_type": "FHIR Bundle/resource",
            "payload_bytes": len(payload),
            "fhir_resource_count": resource_count,
            "payload": parsed,
            "status": status,
        })

        self.send_response(status)
        for key, value in headers.items():
            if key.lower() in {"content-length", "transfer-encoding", "connection"}:
                continue
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    do_GET = lambda self: self._forward("GET")  # noqa: E731
    do_HEAD = do_GET


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8083)
    parser.add_argument("--target", default="http://127.0.0.1:8082/fhir")
    parser.add_argument("--log", required=True)
    args = parser.parse_args()
    log_path = Path(args.log) if args.log.lower() != "off" else None
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
    Handler.state = ProxyState(
        args.target,
        log_path if env_flag("MEDNAV_TRACE", default=False) else None,
    )
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    print(json.dumps({
        "ok": True,
        "host": args.host,
        "port": args.port,
        "target": args.target,
        "trace": log_path is not None,
    }, ensure_ascii=False), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
