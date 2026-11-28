"""CLI for reversible project-scoped safe permission configuration."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Sequence


RUNTIME_DIR = Path(__file__).resolve().parent
if str(RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(RUNTIME_DIR))

from policy import SAFE_ALLOW_RULES, SAFE_DENY_RULES, build_merge_plan, detect_unsafe_permissions
from settings_store import (
    ProjectState,
    SettingsConflict,
    SettingsError,
    apply_plan,
    disable_policy,
    load_settings,
    load_state,
    rollback_applied,
    restore_backup,
    save_state,
    state_lock,
)


DEFAULT_STATE = Path.home() / ".claude" / "agent-orchestrator" / "safe-permissions-state.json"


def _out(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _project(raw: str) -> tuple[Path, str]:
    path = Path(raw).expanduser()
    if not path.is_dir():
        raise FileNotFoundError
    resolved = path.resolve()
    key = os.path.normcase(str(resolved)).casefold()
    return resolved, key


def _is_enabled(settings: dict[str, object]) -> bool:
    permissions = settings.get("permissions")
    if not isinstance(permissions, dict):
        return False
    allow = permissions.get("allow")
    deny = permissions.get("deny")
    return (
        isinstance(allow, list)
        and isinstance(deny, list)
        and all(rule in allow for rule in SAFE_ALLOW_RULES)
        and all(rule in deny for rule in SAFE_DENY_RULES)
        and permissions.get("defaultMode") == "acceptEdits"
    )


def _status(settings: dict[str, object], state: ProjectState | None) -> str:
    if detect_unsafe_permissions(settings):
        return "UNSAFE_EXISTING_ALLOW"
    enabled = _is_enabled(settings)
    if state and enabled:
        return "ENABLED"
    if state and not enabled:
        return "CONFLICT"
    return "DISABLED"


def _error(code: str, returncode: int = 2) -> int:
    _out({"status": "ERROR", "code": code})
    return returncode


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Project safe permissions manager")
    parser.add_argument("action", choices=("status", "preview", "enable", "disable", "restore-backup"))
    parser.add_argument("--project", required=True)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--confirm-remove-unsafe", action="store_true")
    parser.add_argument("--confirm-restore", action="store_true")
    parser.add_argument("--expected-hash")
    args = parser.parse_args(argv)

    try:
        project, key = _project(args.project)
    except (FileNotFoundError, OSError, ValueError):
        return _error("PROJECT_NOT_FOUND")

    settings_path = project / ".claude" / "settings.local.json"
    try:
        if args.action == "status":
            settings = load_settings(settings_path)
            state = load_state(args.state).get(key)
            status = _status(settings.settings, state)
            _out({"status": status, "managed": state is not None})
            return 0

        if args.action == "preview":
            settings = load_settings(settings_path)
            unsafe = detect_unsafe_permissions(settings.settings)
            blocked_plan = build_merge_plan(settings.settings, remove_unsafe=False)
            plan = build_merge_plan(settings.settings, remove_unsafe=bool(unsafe))
            _out(
                {
                    "status": "UNSAFE_EXISTING_ALLOW" if blocked_plan.blocked else "READY",
                    "unsafe": list(unsafe),
                    "addAllow": list(plan.added_allow),
                    "addDeny": list(plan.added_deny),
                    "setDefaultMode": plan.changed_default_mode,
                    "settingsHash": settings.sha256,
                }
            )
            return 0

        with state_lock(args.state):
            settings = load_settings(settings_path)
            projects = load_state(args.state)
            state = projects.get(key)

            if args.action == "enable":
                if args.expected_hash and settings.sha256 != args.expected_hash:
                    return _error("CONFLICT", 4)
                current_status = _status(settings.settings, state)
                if current_status == "ENABLED":
                    _out({"status": "ENABLED", "changed": False})
                    return 0
                unsafe = detect_unsafe_permissions(settings.settings)
                if unsafe and (not args.confirm_remove_unsafe or not sys.stdin.isatty()):
                    _out({"status": "UNSAFE_EXISTING_ALLOW", "unsafe": list(unsafe), "changed": False})
                    return 3
                plan = build_merge_plan(settings.settings, remove_unsafe=bool(unsafe))
                change = apply_plan(settings_path, settings, plan)
                projects[key] = state.merge_applied(change) if state else ProjectState.from_applied(str(project), change)
                try:
                    save_state(args.state, projects)
                except Exception:
                    rollback_applied(settings_path, change)
                    raise
                _out({"status": "ENABLED", "changed": True, "backupCreated": change.backup_path is not None})
                return 0

            if args.action == "disable":
                if state is None:
                    _out({"status": "DISABLED", "changed": False})
                    return 0
                disable_policy(settings_path, state)
                projects.pop(key, None)
                save_state(args.state, projects)
                _out({"status": "DISABLED", "changed": True})
                return 0

            if state is None or not state.backup_path:
                return _error("BACKUP_NOT_AVAILABLE")
            if not args.confirm_restore or not sys.stdin.isatty():
                return _error("LOCAL_CONFIRMATION_REQUIRED", 3)
            current = load_settings(settings_path)
            restore_backup(settings_path, Path(state.backup_path), current.sha256)
            projects.pop(key, None)
            save_state(args.state, projects)
            _out({"status": "DISABLED", "restored": True})
            return 0
    except SettingsConflict:
        return _error("CONFLICT", 4)
    except (SettingsError, ValueError, OSError):
        return _error("SETTINGS_ERROR")


if __name__ == "__main__":
    raise SystemExit(main())

