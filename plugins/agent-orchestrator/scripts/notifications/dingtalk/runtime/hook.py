"""Nonblocking Claude Code Stop/StopFailure DingTalk hook."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from typing import BinaryIO, Callable, TextIO

if __package__:
    from .event import build_delivery
    from .mcp_client import McpDeliveryError, send_dingtalk
    from .project_config import load_config
else:
    from event import build_delivery
    from mcp_client import McpDeliveryError, send_dingtalk
    from project_config import load_config


CONFIG_PATH = Path.home() / ".claude" / "project-dingtalk-notify.json"
LOG_PATH = Path.home() / ".claude" / "logs" / "project-dingtalk-notify.log"
BEIJING_TIME = timezone(timedelta(hours=8))
MCP_CODES = {
    "INVALID_ARGUMENT",
    "TIMEOUT",
    "REDIRECT_BLOCKED",
    "HTTP_ERROR",
    "NETWORK_ERROR",
    "RESPONSE_TOO_LARGE",
    "INVALID_RESPONSE",
    "JSONRPC_ERROR",
    "PROTOCOL_MISMATCH",
    "TOOL_ERROR",
}


def write_status(
    code: str,
    when: datetime,
    log_path: Path,
    project_token: str = "GLOBAL",
) -> None:
    safe_code = code if code.replace("_", "").isalnum() else "INTERNAL_ERROR"
    safe_token = project_token if len(project_token) == 12 and all(char in "0123456789abcdef" for char in project_token) else "GLOBAL"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(f"{when.astimezone(BEIJING_TIME):%Y-%m-%d %H:%M:%S %z} {safe_token} {safe_code}\n")
    except OSError:
        pass


def _binary_stdin(stdin: TextIO) -> BinaryIO | TextIO:
    """Return the original byte stream when the host text encoding is locale-bound."""
    binary = getattr(stdin, "buffer", None)
    return binary if binary is not None else stdin


def main(
    stdin: BinaryIO | TextIO,
    *,
    config_path: Path = CONFIG_PATH,
    log_path: Path = LOG_PATH,
    now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    sender: Callable[[str, str], None] = send_dingtalk,
) -> int:
    timestamp = now()
    try:
        event = json.load(stdin)
    except (OSError, UnicodeError, ValueError, TypeError):
        write_status("BAD_EVENT", timestamp, log_path)
        return 0
    try:
        config = load_config(config_path)
        delivery = build_delivery(event, config, timestamp)
    except Exception:
        write_status("CONFIG_OR_ROUTE_ERROR", timestamp, log_path)
        return 0
    if delivery is None:
        return 0
    _, user_id, notice = delivery
    try:
        sender(notice.markdown, user_id)
    except McpDeliveryError as error:
        suffix = error.code if error.code in MCP_CODES else "ERROR"
        write_status(f"MCP_{suffix}", timestamp, log_path, notice.project_token)
        return 0
    except Exception:
        write_status("SEND_FAILED", timestamp, log_path, notice.project_token)
        return 0
    write_status("SENT", timestamp, log_path, notice.project_token)
    return 0


if __name__ == "__main__":
    sys.exit(main(_binary_stdin(sys.stdin)))
