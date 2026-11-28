from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import ssl
import sys
import threading
import time
import unittest
from unittest import mock
from urllib.error import HTTPError


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
sys.path.insert(0, str(RUNTIME))

from mcp_client import McpDeliveryError, _make_opener, send_dingtalk  # noqa: E402


class ScenarioServer(ThreadingHTTPServer):
    requests: list[dict[str, object]]
    scenario: str


class Handler(BaseHTTPRequestHandler):
    server: ScenarioServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        payload = json.loads(body.decode("utf-8"))
        self.server.requests.append(
            {
                "payload": payload,
                "accept": self.headers.get("Accept"),
                "protocol": self.headers.get("MCP-Protocol-Version"),
                "session": self.headers.get("Mcp-Session-Id"),
            }
        )
        scenario = self.server.scenario
        method = payload.get("method")
        if scenario == "redirect":
            self.send_response(302)
            self.send_header("Location", self.server_url())
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if scenario == "oversize":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "262145")
            self.end_headers()
            self.wfile.write(b"x" * 262145)
            return
        if method == "initialize":
            response_id = 99 if scenario == "wrong-id" else payload["id"]
            value: dict[str, object]
            if scenario == "jsonrpc-error":
                value = {"jsonrpc": "2.0", "id": response_id, "error": {"code": -32000, "message": "CANARY"}}
            else:
                value = {
                    "jsonrpc": "2.0",
                    "id": response_id,
                    "result": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fake", "version": "1"},
                    },
                }
            if scenario == "slow-body":
                self._reply_slow(value, session="session-123")
            else:
                self._reply(value, session="session-123")
            return
        if method == "notifications/initialized":
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        result = {
            "jsonrpc": "2.0",
            "id": payload["id"],
            "result": {
                "content": [{"type": "text", "text": "sent"}],
                "isError": scenario == "tool-error",
            },
        }
        if scenario == "sse-open":
            self._reply_sse_open(result)
        else:
            self._reply(result, sse=scenario == "sse")

    def _reply(self, value: dict[str, object], *, session: str | None = None, sse: bool = False) -> None:
        encoded = json.dumps(value).encode("utf-8")
        if sse:
            encoded = b": keepalive\n\nevent: message\ndata: " + encoded + b"\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if sse else "application/json")
        if session:
            self.send_header("Mcp-Session-Id", session)
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _reply_slow(self, value: dict[str, object], *, session: str) -> None:
        encoded = json.dumps(value).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Mcp-Session-Id", session)
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        try:
            for byte in encoded:
                self.wfile.write(bytes((byte,)))
                self.wfile.flush()
                time.sleep(0.01)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _reply_sse_open(self, value: dict[str, object]) -> None:
        event = b"event: message\ndata: " + json.dumps(value).encode("utf-8") + b"\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            self.wfile.write(f"{len(event):X}\r\n".encode("ascii") + event + b"\r\n")
            self.wfile.flush()
            time.sleep(0.6)
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def server_url(self) -> str:
        host, port = self.server.server_address
        return f"http://{host}:{port}/mcp"


@contextmanager
def running_server(scenario: str = "ok"):
    server = ScenarioServer(("127.0.0.1", 0), Handler)
    server.requests = []
    server.scenario = scenario
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield server, f"http://{host}:{port}/mcp"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


class FakeResponse:
    def __init__(self, payload: dict[str, object] | None, *, status: int = 200, headers: dict[str, str] | None = None):
        self.status = status
        self.headers = headers or {"Content-Type": "application/json"}
        self._body = b"" if payload is None else json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self, amount: int = -1) -> bytes:
        return self._body[:amount] if amount >= 0 else self._body


class RecordingOpener:
    def __init__(self, responses: list[FakeResponse | Exception]):
        self.responses = responses
        self.timeouts: list[float] = []
        self.calls = 0

    def open(self, request, timeout: float):
        self.timeouts.append(timeout)
        response = self.responses[self.calls]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        return response


class FakeCurlResult:
    def __init__(self, *, returncode: int = 0, stdout: bytes = b"", stderr: bytes = b""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class RecordingCurlRunner:
    def __init__(self, responses: list[tuple[bytes, bytes]]):
        self.responses = responses
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, args: list[str], **kwargs: object) -> FakeCurlResult:
        self.calls.append((list(args), dict(kwargs)))
        headers, body = self.responses[len(self.calls) - 1]
        header_path = Path(args[args.index("--dump-header") + 1])
        header_path.write_bytes(headers)
        return FakeCurlResult(stdout=body)


class TrackingRedirectError(HTTPError):
    def __init__(self):
        super().__init__("https://example.test/mcp", 302, "Found", {}, io.BytesIO(b"redirect"))
        self.was_closed = False

    def close(self) -> None:
        self.was_closed = True
        super().close()


class McpClientTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, {"AGENT_ORCHESTRATOR_DINGTALK_ENDPOINT": "https://example.invalid/mcp"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_endpoint_fails_before_network(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(McpDeliveryError) as caught:
                send_dingtalk("ok", "user-01")
        self.assertEqual(caught.exception.code, "ENDPOINT_NOT_CONFIGURED")

    def test_configured_endpoint_requires_https(self) -> None:
        with mock.patch.dict(os.environ, {"AGENT_ORCHESTRATOR_DINGTALK_ENDPOINT": "http://example.invalid/mcp"}):
            with self.assertRaises(McpDeliveryError) as caught:
                send_dingtalk("ok", "user-01")
        self.assertEqual(caught.exception.code, "INVALID_ENDPOINT")

    def test_initialize_initialized_and_tool_call(self) -> None:
        with running_server() as (server, endpoint):
            send_dingtalk("完成", "user-01", endpoint=endpoint)
        self.assertEqual([item["payload"]["method"] for item in server.requests], [
            "initialize", "notifications/initialized", "tools/call"
        ])
        self.assertTrue(all(item["accept"] == "application/json, text/event-stream" for item in server.requests))
        self.assertTrue(all(item["protocol"] == "2025-06-18" for item in server.requests))

    def test_initialized_accepts_empty_success(self) -> None:
        with running_server() as (server, endpoint):
            send_dingtalk("ok", "user-01", endpoint=endpoint)
        self.assertEqual(len(server.requests), 3)

    def test_exact_send_dingtalk_arguments(self) -> None:
        with running_server() as (server, endpoint):
            send_dingtalk("**Markdown**", "employee-9", endpoint=endpoint)
        call = server.requests[-1]["payload"]
        self.assertEqual(call["params"], {
            "name": "sendDingTalkMsg",
            "arguments": {"content": "**Markdown**", "userId": "employee-9"},
        })
        self.assertNotIn("tools/list", [item["payload"]["method"] for item in server.requests])

    def test_session_id_is_reused(self) -> None:
        with running_server() as (server, endpoint):
            send_dingtalk("ok", "user-01", endpoint=endpoint)
        self.assertIsNone(server.requests[0]["session"])
        self.assertEqual(server.requests[1]["session"], "session-123")
        self.assertEqual(server.requests[2]["session"], "session-123")

    def test_accepts_json_response(self) -> None:
        with running_server() as (_, endpoint):
            send_dingtalk("ok", "user-01", endpoint=endpoint)

    def test_sse_selects_matching_response(self) -> None:
        with running_server("sse") as (_, endpoint):
            send_dingtalk("ok", "user-01", endpoint=endpoint)

    def test_sse_returns_on_matching_event_without_waiting_for_eof(self) -> None:
        with running_server("sse-open") as (_, endpoint):
            started = time.monotonic()
            send_dingtalk("ok", "user-01", endpoint=endpoint)
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.45)

    def test_total_deadline_stops_slow_trickle_body(self) -> None:
        with running_server("slow-body") as (_, endpoint):
            started = time.monotonic()
            with self.assertRaises(McpDeliveryError) as caught:
                send_dingtalk("ok", "user-01", endpoint=endpoint, deadline_seconds=0.15)
            elapsed = time.monotonic() - started
        self.assertEqual(caught.exception.code, "TIMEOUT")
        self.assertLess(elapsed, 0.45)

    def test_redirect_is_rejected(self) -> None:
        with running_server("redirect") as (server, endpoint):
            with self.assertRaises(McpDeliveryError) as caught:
                send_dingtalk("ok", "user-01", endpoint=endpoint)
        self.assertEqual(caught.exception.code, "REDIRECT_BLOCKED")
        self.assertEqual(len(server.requests), 1)

    def test_redirect_error_response_is_closed(self) -> None:
        error = TrackingRedirectError()
        opener = RecordingOpener([error])
        with self.assertRaises(McpDeliveryError):
            send_dingtalk("ok", "user-01", endpoint="https://example.test/mcp", opener=opener)
        self.assertTrue(error.was_closed)

    def test_tls_verification_context_is_used(self) -> None:
        with mock.patch("mcp_client.ssl.create_default_context", wraps=ssl.create_default_context) as create:
            opener = _make_opener()
        self.assertIsNotNone(opener)
        create.assert_called_once_with()

    def test_response_larger_than_262144_is_rejected(self) -> None:
        with running_server("oversize") as (_, endpoint):
            with self.assertRaises(McpDeliveryError) as caught:
                send_dingtalk("ok", "user-01", endpoint=endpoint)
        self.assertEqual(caught.exception.code, "RESPONSE_TOO_LARGE")

    def test_jsonrpc_and_tool_errors_fail(self) -> None:
        for scenario, code in (("jsonrpc-error", "JSONRPC_ERROR"), ("tool-error", "TOOL_ERROR")):
            with self.subTest(scenario=scenario):
                with running_server(scenario) as (_, endpoint):
                    with self.assertRaises(McpDeliveryError) as caught:
                        send_dingtalk("ok", "user-01", endpoint=endpoint)
                self.assertEqual(caught.exception.code, code)
                self.assertNotIn("CANARY", str(caught.exception))

    def test_malformed_or_mismatched_response_fails(self) -> None:
        with running_server("wrong-id") as (_, endpoint):
            with self.assertRaises(McpDeliveryError) as caught:
                send_dingtalk("ok", "user-01", endpoint=endpoint)
        self.assertEqual(caught.exception.code, "INVALID_RESPONSE")

    def test_shared_deadline_uses_remaining_time(self) -> None:
        initialize = FakeResponse({
            "jsonrpc": "2.0", "id": 1,
            "result": {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "x", "version": "1"}},
        })
        initialized = FakeResponse(None, status=202)
        tool = FakeResponse({"jsonrpc": "2.0", "id": 2, "result": {"content": [], "isError": False}})
        opener = RecordingOpener([initialize, initialized, tool])
        times = iter((10.0, 10.0, 11.0, 12.0))
        send_dingtalk("ok", "user-01", endpoint="https://example.test/mcp", opener=opener, clock=lambda: next(times))
        self.assertEqual(opener.timeouts, [8.0, 7.0, 6.0])

    def test_timeout_has_no_retry(self) -> None:
        opener = RecordingOpener([TimeoutError("CANARY")])
        with self.assertRaises(McpDeliveryError) as caught:
            send_dingtalk("ok", "user-01", endpoint="https://example.test/mcp", opener=opener)
        self.assertEqual(caught.exception.code, "TIMEOUT")
        self.assertEqual(opener.calls, 1)
        self.assertNotIn("CANARY", str(caught.exception))

    def test_initial_network_error_falls_back_to_curl_without_argv_secrets(self) -> None:
        initialize_body = json.dumps({
            "jsonrpc": "2.0", "id": 1,
            "result": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "serverInfo": {"name": "fake", "version": "1"},
            },
        }).encode("utf-8")
        tool_body = json.dumps({
            "jsonrpc": "2.0", "id": 2,
            "result": {"content": [], "isError": False},
        }).encode("utf-8")
        runner = RecordingCurlRunner([
            (
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Mcp-Session-Id: curl-session\r\n\r\n",
                initialize_body,
            ),
            (b"HTTP/1.1 202 Accepted\r\nContent-Length: 0\r\n\r\n", b""),
            (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n", tool_body),
        ])
        opener = RecordingOpener([OSError("private TLS diagnostic")])

        send_dingtalk(
            "private-message-content",
            "private-user-id",
            endpoint="https://example.test/mcp",
            opener=opener,
            curl_runner=runner,
            curl_path="curl-test.exe",
        )

        self.assertEqual(opener.calls, 1)
        self.assertEqual(len(runner.calls), 3)
        payloads = [json.loads(call[1]["input"].decode("utf-8")) for call in runner.calls]
        self.assertEqual(
            [payload["method"] for payload in payloads],
            ["initialize", "notifications/initialized", "tools/call"],
        )
        self.assertEqual(
            payloads[-1]["params"]["arguments"],
            {"content": "private-message-content", "userId": "private-user-id"},
        )
        all_arguments = " ".join(item for call, _ in runner.calls for item in call)
        self.assertNotIn("private-message-content", all_arguments)
        self.assertNotIn("private-user-id", all_arguments)
        self.assertTrue(all(call[0][0] == "curl-test.exe" for call in runner.calls))
        self.assertNotIn("Mcp-Session-Id: curl-session", runner.calls[0][0])
        self.assertIn("Mcp-Session-Id: curl-session", runner.calls[1][0])
        self.assertIn("Mcp-Session-Id: curl-session", runner.calls[2][0])

    def test_non_network_failure_does_not_fall_back_to_curl(self) -> None:
        runner = RecordingCurlRunner([])
        opener = RecordingOpener([TimeoutError("CANARY")])
        with self.assertRaises(McpDeliveryError) as caught:
            send_dingtalk(
                "ok",
                "user-01",
                endpoint="https://example.test/mcp",
                opener=opener,
                curl_runner=runner,
            )
        self.assertEqual(caught.exception.code, "TIMEOUT")
        self.assertEqual(runner.calls, [])


if __name__ == "__main__":
    unittest.main()
