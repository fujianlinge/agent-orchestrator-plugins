"""Privacy-safe Claude Code lifecycle Hook for subagent context governance."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import math
import msvcrt
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from typing import Mapping, Sequence

RUNTIME_DIR = Path(__file__).resolve().parent
if str(RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(RUNTIME_DIR))

from project_config import load_config, normalize_root, resolve_project


OVERFLOW = re.compile(
    r"max_prompt_tokens|total prompt tokens|context.window|context.length|"
    r"prompt\.too\.long|token\.limit\.exceed|autocompact\.is\.thrashing",
    re.IGNORECASE,
)

HANDOFF_CONTEXT = (
    "SESSION_HANDOFF_REQUIRED: repeated automatic compaction or a prompt-token overflow was detected. "
    "Do not dispatch more agents. Record the current Git/worktree status, save a concise handoff in the "
    "project's approved progress file, finish this turn, and continue in a fresh Claude Code session. "
    "Do not delete worktrees or bypass safeguards."
)

SUBAGENT_CONTEXT = (
    "SUBAGENT_CONTEXT_BUDGET: handle one bounded technical responsibility; read only relevant file segments; "
    "avoid full build logs; return no more than 800 tokens with evidence paths; checkpoint before context "
    "pressure; never delete or merge worktrees yourself."
)

RECOVERY_CONTEXT = (
    "AGENT_RECOVERY_REQUIRED: a delegated task appears to have exceeded its context budget. Inspect its "
    "handback and worktree, preserve evidence, then retry only a smaller bounded task in a fresh agent if "
    "needed. Do not automatically merge, delete, reset, retry broadly, or change permissions."
)


def state_directory(project_root: str | Path, temp_root: Path | None = None) -> Path:
    normalized = normalize_root(project_root)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
    base = Path(tempfile.gettempdir()) if temp_root is None else Path(temp_root)
    return base / "claude-governance" / digest


def state_file(root: Path, session_id: str) -> Path:
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]
    return root / "sessions" / f"{digest}.json"


def load_state(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            return {}
        allowed = {
            "version",
            "status",
            "auto_compacts",
            "agents_started",
            "agents_stopped",
            "agent_recovery_required",
            "reason",
            "last_alert_at",
            "last_agent_failure",
            "last_agent_failure_at",
        }
        required = {
            "version",
            "status",
            "auto_compacts",
            "agents_started",
            "agents_stopped",
            "agent_recovery_required",
        }
        if set(value) - allowed or not required.issubset(value):
            return {}
        if value["version"] != 1 or type(value["version"]) is not int:
            return {}
        if value["status"] not in ("NORMAL", "SESSION_HANDOFF_REQUIRED"):
            return {}
        auto_compacts = value["auto_compacts"]
        if (
            not isinstance(auto_compacts, list)
            or len(auto_compacts) > 10
            or any(type(item) not in (int, float) or not math.isfinite(item) for item in auto_compacts)
        ):
            return {}
        agents_started = value["agents_started"]
        if (
            not isinstance(agents_started, list)
            or len(agents_started) > 50
            or any(not isinstance(item, str) or re.fullmatch(r"[0-9a-f]{12}", item) is None for item in agents_started)
        ):
            return {}
        agents_stopped = value["agents_stopped"]
        if not isinstance(agents_stopped, list) or len(agents_stopped) > 20:
            return {}
        for item in agents_stopped:
            if (
                not isinstance(item, dict)
                or set(item) != {"agent_hash", "at"}
                or not isinstance(item["agent_hash"], str)
                or re.fullmatch(r"[0-9a-f]{12}", item["agent_hash"]) is None
                or type(item["at"]) is not int
            ):
                return {}
        if type(value["agent_recovery_required"]) is not bool:
            return {}
        if value["status"] == "SESSION_HANDOFF_REQUIRED":
            if value.get("reason") not in ("RAPID_AUTO_COMPACTION", "SESSION_PROMPT_TOKEN_OVERFLOW"):
                return {}
            if type(value.get("last_alert_at")) not in (int, float) or not math.isfinite(value["last_alert_at"]):
                return {}
        elif "reason" in value or "last_alert_at" in value:
            return {}
        if value["agent_recovery_required"]:
            if value.get("last_agent_failure") != "CHILD_PROMPT_TOKEN_OVERFLOW":
                return {}
            if type(value.get("last_agent_failure_at")) is not int:
                return {}
        elif "last_agent_failure" in value or "last_agent_failure_at" in value:
            return {}
        return dict(value)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return {}


def save_state(path: Path, state: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(dict(state), stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def state_lock(path: Path, timeout_seconds: float = 1.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+b") as stream:
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b"\0")
            stream.flush()
        deadline = time.monotonic() + timeout_seconds
        while True:
            try:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("state lock timeout") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _new_state() -> dict[str, object]:
    return {
        "version": 1,
        "status": "NORMAL",
        "auto_compacts": [],
        "agents_started": [],
        "agents_stopped": [],
        "agent_recovery_required": False,
    }


def _valid_timestamp(value: object, clock: float, window_seconds: int) -> bool:
    return type(value) in (int, float) and clock - window_seconds <= value <= clock


def _hook_output(event_name: str, **values: object) -> dict[str, object]:
    return {"hookSpecificOutput": {"hookEventName": event_name, **values}}


def _agent_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def _has_overflow_signal(event: Mapping[str, object]) -> bool:
    parts: list[str] = []
    for key in ("error_details", "last_assistant_message", "error", "tool_response", "error_message"):
        value = event.get(key)
        if isinstance(value, (dict, list)):
            try:
                value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            except (TypeError, ValueError):
                value = ""
        if isinstance(value, str):
            parts.append(value[:3000])
    return OVERFLOW.search(" ".join(parts)) is not None


def event_handler(
    event: Mapping[str, object],
    *,
    config_path: Path,
    temp_root: Path | None = None,
    now: float | None = None,
) -> dict[str, object] | None:
    if not isinstance(event, Mapping):
        return None
    name = event.get("hook_event_name")
    cwd = event.get("cwd")
    session_id = event.get("session_id")
    if not isinstance(name, str) or not isinstance(cwd, str) or not isinstance(session_id, str) or not session_id:
        return None

    config = load_config(config_path)
    project = resolve_project(cwd, config.projects)
    if project is None or not project.enabled:
        return None

    clock = time.time() if now is None else float(now)
    path = state_file(state_directory(project.root, temp_root), session_id)
    if name == "PreCompact" and event.get("trigger") != "auto":
        return None
    if name == "SessionStart" and event.get("source") not in ("startup", "clear", "compact"):
        return None
    if name in ("SubagentStart", "SubagentStop") and (
        not isinstance(event.get("agent_id"), str) or not event.get("agent_id")
    ):
        return None
    if name == "StopFailure" and (
        isinstance(event.get("agent_id"), str) or not _has_overflow_signal(event)
    ):
        return None
    if name in ("PostToolUseFailure", "PostToolUse") and (
        event.get("tool_name") not in ("Agent", "Task") or not _has_overflow_signal(event)
    ):
        return None
    if name == "PreToolUse" and event.get("tool_name") not in ("Agent", "Task"):
        return None
    if name not in (
        "PreCompact",
        "SessionStart",
        "SubagentStart",
        "SubagentStop",
        "StopFailure",
        "PostToolUseFailure",
        "PostToolUse",
        "PreToolUse",
    ):
        return None

    try:
        with state_lock(path):
            state = load_state(path)

            if name == "PreCompact":
                state = state or _new_state()
                values = state["auto_compacts"]
                retained = [
                    value for value in values if _valid_timestamp(value, clock, config.defaults.window_seconds)
                ]
                retained.append(clock)
                state["auto_compacts"] = retained[-10:]
                if len(retained) >= config.defaults.auto_compact_threshold:
                    state["status"] = "SESSION_HANDOFF_REQUIRED"
                    state["reason"] = "RAPID_AUTO_COMPACTION"
                    state["last_alert_at"] = clock
                save_state(path, state)
                return None

            if name == "SessionStart":
                source = event["source"]
                if source in ("startup", "clear"):
                    save_state(path, _new_state())
                    return None
                if source == "compact" and state.get("status") == "SESSION_HANDOFF_REQUIRED":
                    return _hook_output("SessionStart", additionalContext=HANDOFF_CONTEXT)
                return None

            if name == "SubagentStart":
                state = state or _new_state()
                agent_hash = _agent_hash(event["agent_id"])
                started = state["agents_started"]
                if agent_hash in started:
                    return None
                started.append(agent_hash)
                state["agents_started"] = started[-50:]
                save_state(path, state)
                return _hook_output("SubagentStart", additionalContext=SUBAGENT_CONTEXT)

            if name == "SubagentStop":
                state = state or _new_state()
                stopped = state["agents_stopped"]
                stopped.append({"agent_hash": _agent_hash(event["agent_id"]), "at": int(clock)})
                state["agents_stopped"] = stopped[-20:]
                save_state(path, state)
                return None

            if name == "StopFailure":
                state = state or _new_state()
                state["status"] = "SESSION_HANDOFF_REQUIRED"
                state["reason"] = "SESSION_PROMPT_TOKEN_OVERFLOW"
                state["last_alert_at"] = clock
                save_state(path, state)
                return None

            if name in ("PostToolUseFailure", "PostToolUse"):
                state = state or _new_state()
                state["agent_recovery_required"] = True
                state["last_agent_failure"] = "CHILD_PROMPT_TOKEN_OVERFLOW"
                state["last_agent_failure_at"] = int(clock)
                save_state(path, state)
                return _hook_output(name, additionalContext=RECOVERY_CONTEXT)

            if name == "PreToolUse" and state.get("status") == "SESSION_HANDOFF_REQUIRED":
                return _hook_output(
                    "PreToolUse",
                    permissionDecision="deny",
                    permissionDecisionReason=(
                        "This session requires handoff after repeated automatic compaction or token overflow. "
                        "Save a concise handoff and continue in a fresh session before dispatching another agent."
                    ),
                )
            return None
    except (OSError, TimeoutError):
        return None


def _json_out(value: Mapping[str, object]) -> None:
    sys.stdout.write(json.dumps(dict(value), ensure_ascii=False, separators=(",", ":")) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("hook", "status"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--project")
    parser.add_argument("--session-id")
    args = parser.parse_args(argv)
    if args.mode == "hook":
        try:
            event = json.loads(sys.stdin.read())
            if isinstance(event, dict):
                output = event_handler(event, config_path=args.config)
                if output is not None:
                    _json_out(output)
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
            pass
        return 0
    if not args.project or not args.session_id:
        parser.error("--project and --session-id are required for status")
    output = load_state(state_file(state_directory(args.project), args.session_id))
    _json_out(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
