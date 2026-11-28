"""Minimal privacy-safe Streamable HTTP MCP client for DingTalk delivery."""

from __future__ import annotations

import json
import os
import ssl
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, OpenerDirector, Request, build_opener


PROTOCOL_VERSION = "2025-06-18"
TOOL_NAME = "sendDingTalkMsg"
TOTAL_DEADLINE_SECONDS = 8.0
MAX_RESPONSE_BYTES = 262144


class McpDeliveryError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        return None


def _make_opener() -> OpenerDirector:
    context = ssl.create_default_context()
    return build_opener(_NoRedirect(), HTTPSHandler(context=context))


def _remaining(clock: Callable[[], float], deadline: float) -> float:
    value = deadline - clock()
    if value <= 0:
        raise McpDeliveryError("TIMEOUT")
    return value


def _matching_response(value: object, request_id: int) -> dict[str, object] | None:
    if isinstance(value, dict) and value.get("jsonrpc") == "2.0" and value.get("id") == request_id:
        return value
    return None


def _decode_json_response(body: bytes, request_id: int) -> dict[str, object]:
    try:
        candidate = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise McpDeliveryError("INVALID_RESPONSE") from None
    matched = _matching_response(candidate, request_id)
    if matched is not None:
        return matched
    raise McpDeliveryError("INVALID_RESPONSE")


def _set_response_timeout(response: object, seconds: float) -> None:
    """Tighten the live socket timeout when urllib exposes its response socket."""
    current = response
    for attribute in ("fp", "raw", "_sock"):
        current = getattr(current, attribute, None)
        if current is None:
            return
    setter = getattr(current, "settimeout", None)
    if setter is not None:
        setter(seconds)


def _read_bounded_json(
    response: object,
    *,
    socket_timeout: float,
    request_id: int,
) -> dict[str, object]:
    _set_response_timeout(response, socket_timeout)
    body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise McpDeliveryError("RESPONSE_TOO_LARGE")
    return _decode_json_response(body, request_id)


def _read_sse_response(
    response: object,
    *,
    socket_timeout: float,
    request_id: int,
) -> dict[str, object]:
    total = 0
    data_lines: list[bytes] = []
    while True:
        remaining_bytes = MAX_RESPONSE_BYTES + 1 - total
        if remaining_bytes <= 0:
            raise McpDeliveryError("RESPONSE_TOO_LARGE")
        _set_response_timeout(response, socket_timeout)
        line = response.readline(remaining_bytes)
        total += len(line)
        if total > MAX_RESPONSE_BYTES:
            raise McpDeliveryError("RESPONSE_TOO_LARGE")
        if not line:
            break
        stripped = line.rstrip(b"\r\n")
        if stripped:
            if stripped.startswith(b"data:"):
                data_lines.append(stripped[5:].lstrip())
            continue
        if not data_lines:
            continue
        try:
            candidate = json.loads(b"\n".join(data_lines).decode("utf-8"))
        except (ValueError, UnicodeError):
            raise McpDeliveryError("INVALID_RESPONSE") from None
        data_lines = []
        matched = _matching_response(candidate, request_id)
        if matched is not None:
            return matched
    raise McpDeliveryError("INVALID_RESPONSE")


def _decode_sse_body(body: bytes, request_id: int) -> dict[str, object]:
    data_lines: list[bytes] = []
    for line in body.splitlines() + [b""]:
        if line:
            if line.startswith(b"data:"):
                data_lines.append(line[5:].lstrip())
            continue
        if not data_lines:
            continue
        try:
            candidate = json.loads(b"\n".join(data_lines).decode("utf-8"))
        except (ValueError, UnicodeError):
            raise McpDeliveryError("INVALID_RESPONSE") from None
        data_lines = []
        matched = _matching_response(candidate, request_id)
        if matched is not None:
            return matched
    raise McpDeliveryError("INVALID_RESPONSE")


def _parse_curl_headers(raw: bytes) -> tuple[int, dict[str, str]]:
    last_status: int | None = None
    last_headers: dict[str, str] = {}
    normalized = raw.replace(b"\r\n", b"\n")
    for block in normalized.split(b"\n\n"):
        lines = block.splitlines()
        if not lines or not lines[0].startswith(b"HTTP/"):
            continue
        try:
            status = int(lines[0].split(None, 2)[1])
        except (IndexError, ValueError):
            raise McpDeliveryError("INVALID_RESPONSE") from None
        headers: dict[str, str] = {}
        for line in lines[1:]:
            if b":" not in line:
                continue
            name, value = line.split(b":", 1)
            try:
                headers[name.decode("ascii").strip().lower()] = value.decode("iso-8859-1").strip()
            except UnicodeError:
                raise McpDeliveryError("INVALID_RESPONSE") from None
        last_status = status
        last_headers = headers
    if last_status is None:
        raise McpDeliveryError("INVALID_RESPONSE")
    return last_status, last_headers


def _curl_post(
    endpoint: str,
    payload: dict[str, object],
    *,
    clock: Callable[[], float],
    deadline: float,
    session_id: str | None,
    request_id: int | None,
    curl_runner: Callable[..., object],
    curl_path: str,
) -> tuple[dict[str, object] | None, str | None]:
    operation_timeout = _remaining(clock, deadline)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    header_handle = tempfile.NamedTemporaryFile(prefix="claude-dingtalk-", suffix=".headers", delete=False)
    header_path = Path(header_handle.name)
    header_handle.close()
    arguments = [
        curl_path,
        "--silent",
        "--show-error",
        "--no-buffer",
        "--request",
        "POST",
        "--max-time",
        f"{operation_timeout:.3f}",
        "--connect-timeout",
        f"{operation_timeout:.3f}",
        "--max-redirs",
        "0",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "--max-filesize",
        str(MAX_RESPONSE_BYTES),
        "--header",
        "Content-Type: application/json",
        "--header",
        "Accept: application/json, text/event-stream",
        "--header",
        f"MCP-Protocol-Version: {PROTOCOL_VERSION}",
    ]
    if session_id:
        arguments.extend(["--header", f"Mcp-Session-Id: {session_id}"])
    arguments.extend([
        "--dump-header",
        str(header_path),
        "--output",
        "-",
        "--data-binary",
        "@-",
        endpoint,
    ])
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        completed = curl_runner(
            arguments,
            input=body,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=operation_timeout,
            check=False,
            creationflags=creation_flags,
        )
        return_code = getattr(completed, "returncode", None)
        if return_code == 28:
            raise McpDeliveryError("TIMEOUT")
        if return_code == 63:
            raise McpDeliveryError("RESPONSE_TOO_LARGE")
        if return_code != 0:
            raise McpDeliveryError("NETWORK_ERROR")
        response_body = getattr(completed, "stdout", b"")
        if not isinstance(response_body, bytes):
            raise McpDeliveryError("INVALID_RESPONSE")
        if len(response_body) > MAX_RESPONSE_BYTES:
            raise McpDeliveryError("RESPONSE_TOO_LARGE")
        status, headers = _parse_curl_headers(header_path.read_bytes())
        if 300 <= status < 400:
            raise McpDeliveryError("REDIRECT_BLOCKED")
        if not 200 <= status < 300:
            raise McpDeliveryError("HTTP_ERROR")
        next_session = headers.get("mcp-session-id") or session_id
        if request_id is None:
            return None, next_session
        media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type == "text/event-stream":
            decoded = _decode_sse_body(response_body, request_id)
        elif media_type == "application/json" or media_type.endswith("+json"):
            decoded = _decode_json_response(response_body, request_id)
        else:
            raise McpDeliveryError("INVALID_RESPONSE")
        return decoded, next_session
    except McpDeliveryError:
        raise
    except subprocess.TimeoutExpired:
        raise McpDeliveryError("TIMEOUT") from None
    except (OSError, ValueError):
        raise McpDeliveryError("NETWORK_ERROR") from None
    finally:
        try:
            header_path.unlink(missing_ok=True)
        except OSError:
            pass


def _post(
    opener: OpenerDirector,
    endpoint: str,
    payload: dict[str, object],
    *,
    clock: Callable[[], float],
    deadline: float,
    session_id: str | None,
    request_id: int | None,
) -> tuple[dict[str, object] | None, str | None]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOL_VERSION,
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    request = Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    operation_timeout = _remaining(clock, deadline)
    result: list[tuple[dict[str, object] | None, str | None]] = []
    failure: list[BaseException] = []
    active_response: list[object] = []
    completed = threading.Event()

    def perform() -> None:
        try:
            with opener.open(request, timeout=operation_timeout) as response:
                active_response.append(response)
                status = getattr(response, "status", 200)
                if not 200 <= status < 300:
                    raise McpDeliveryError("HTTP_ERROR")
                next_session = response.headers.get("Mcp-Session-Id") or session_id
                if request_id is None:
                    result.append((None, next_session))
                    return
                media_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if media_type == "text/event-stream":
                    decoded = _read_sse_response(
                        response, socket_timeout=operation_timeout, request_id=request_id
                    )
                elif media_type == "application/json" or media_type.endswith("+json"):
                    decoded = _read_bounded_json(
                        response, socket_timeout=operation_timeout, request_id=request_id
                    )
                else:
                    raise McpDeliveryError("INVALID_RESPONSE")
                result.append((decoded, next_session))
        except BaseException as error:
            failure.append(error)
        finally:
            completed.set()

    try:
        worker = threading.Thread(target=perform, name="dingtalk-mcp-request", daemon=True)
        worker.start()
        if not completed.wait(operation_timeout):
            if active_response:
                def close_late_response() -> None:
                    try:
                        active_response[0].close()
                    except OSError:
                        pass

                threading.Thread(
                    target=close_late_response, name="dingtalk-mcp-timeout-close", daemon=True
                ).start()
            raise McpDeliveryError("TIMEOUT")
        if failure:
            raise failure[0]
        if not result:
            raise McpDeliveryError("INVALID_RESPONSE")
        return result[0]
    except HTTPError as error:
        try:
            code = "REDIRECT_BLOCKED" if 300 <= error.code < 400 else "HTTP_ERROR"
        finally:
            error.close()
        raise McpDeliveryError(code) from None
    except McpDeliveryError:
        raise
    except TimeoutError:
        raise McpDeliveryError("TIMEOUT") from None
    except URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise McpDeliveryError("TIMEOUT") from None
        raise McpDeliveryError("NETWORK_ERROR") from None
    except OSError:
        raise McpDeliveryError("NETWORK_ERROR") from None


def _validate_result(response: dict[str, object], *, tool_call: bool) -> dict[str, object]:
    if "error" in response:
        raise McpDeliveryError("JSONRPC_ERROR")
    result = response.get("result")
    if not isinstance(result, dict):
        raise McpDeliveryError("INVALID_RESPONSE")
    if tool_call and result.get("isError") is True:
        raise McpDeliveryError("TOOL_ERROR")
    return result


def send_dingtalk(
    content: str,
    user_id: str,
    *,
    endpoint: str | None = None,
    opener: OpenerDirector | None = None,
    clock: Callable[[], float] = time.monotonic,
    deadline_seconds: float = TOTAL_DEADLINE_SECONDS,
    curl_runner: Callable[..., object] = subprocess.run,
    curl_path: str = "curl.exe",
) -> None:
    if not isinstance(content, str) or not content or not isinstance(user_id, str) or not user_id:
        raise McpDeliveryError("INVALID_ARGUMENT")
    if endpoint is None:
        endpoint = os.environ.get("AGENT_ORCHESTRATOR_DINGTALK_ENDPOINT", "").strip()
        if not endpoint:
            raise McpDeliveryError("ENDPOINT_NOT_CONFIGURED")
        if not endpoint.startswith("https://") or any(char.isspace() for char in endpoint):
            raise McpDeliveryError("INVALID_ENDPOINT")
    transport = opener or _make_opener()
    deadline = clock() + deadline_seconds
    session_id: str | None = None
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "claude-project-dingtalk-notify", "version": "1.0.0"},
        },
    }
    use_curl = False
    try:
        response, session_id = _post(
            transport,
            endpoint,
            initialize,
            clock=clock,
            deadline=deadline,
            session_id=session_id,
            request_id=1,
        )
    except McpDeliveryError as error:
        if error.code != "NETWORK_ERROR":
            raise
        use_curl = True
        response, session_id = _curl_post(
            endpoint,
            initialize,
            clock=clock,
            deadline=deadline,
            session_id=session_id,
            request_id=1,
            curl_runner=curl_runner,
            curl_path=curl_path,
        )
    result = _validate_result(response or {}, tool_call=False)
    if result.get("protocolVersion") != PROTOCOL_VERSION:
        raise McpDeliveryError("PROTOCOL_MISMATCH")
    initialized = {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
    if use_curl:
        _, session_id = _curl_post(
            endpoint,
            initialized,
            clock=clock,
            deadline=deadline,
            session_id=session_id,
            request_id=None,
            curl_runner=curl_runner,
            curl_path=curl_path,
        )
    else:
        _, session_id = _post(
            transport,
            endpoint,
            initialized,
            clock=clock,
            deadline=deadline,
            session_id=session_id,
            request_id=None,
        )
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": TOOL_NAME, "arguments": {"content": content, "userId": user_id}},
    }
    if use_curl:
        response, _ = _curl_post(
            endpoint,
            call,
            clock=clock,
            deadline=deadline,
            session_id=session_id,
            request_id=2,
            curl_runner=curl_runner,
            curl_path=curl_path,
        )
    else:
        response, _ = _post(
            transport,
            endpoint,
            call,
            clock=clock,
            deadline=deadline,
            session_id=session_id,
            request_id=2,
        )
    _validate_result(response or {}, tool_call=True)
