"""Manual project opt-in and read-only audit CLI for Context Guard."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

RUNTIME_DIR = Path(__file__).resolve().parent
if str(RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(RUNTIME_DIR))

from project_config import load_config, normalize_root, save_config, set_project
from worktree_audit import audit_worktrees


DEFAULT_CONFIG = Path.home() / ".claude" / "project-subagent-context-guard.json"


def _json_out(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Claude Code 子代理上下文保护配置")
    parser.add_argument("action", choices=("enable", "disable", "status", "audit-worktrees"))
    parser.add_argument("--project", required=True)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--base-branch")
    args = parser.parse_args(argv)

    if args.action == "audit-worktrees":
        _json_out(audit_worktrees(Path(args.project), args.base_branch))
        return 0

    root = normalize_root(args.project)
    config = load_config(args.config)
    if args.action in ("enable", "disable"):
        enabled = args.action == "enable"
        save_config(args.config, set_project(config, root, enabled))
        state = "已启用" if enabled else "已停用"
        print(f"子代理上下文保护{state}：{root}")
        return 0

    entry = next((project for project in config.projects if normalize_root(project.root) == root), None)
    _json_out(
        {
            "project": root,
            "registered": entry is not None,
            "enabled": bool(entry.enabled) if entry is not None else False,
            "auto_compact_threshold": config.defaults.auto_compact_threshold,
            "window_seconds": config.defaults.window_seconds,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
