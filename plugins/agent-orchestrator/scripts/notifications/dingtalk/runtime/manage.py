"""Explicit local management for per-project DingTalk completion notices."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
from typing import Callable

if __package__:
    from .hook import CONFIG_PATH, LOG_PATH
    from .mcp_client import send_dingtalk
    from .project_config import (
        Config,
        Project,
        config_lock,
        file_hash,
        load_config,
        normalize_root,
        project_token,
        resolve_user_id,
        save_config,
        validate_user_id,
    )
else:
    from hook import CONFIG_PATH, LOG_PATH
    from mcp_client import send_dingtalk
    from project_config import (
        Config,
        Project,
        config_lock,
        file_hash,
        load_config,
        normalize_root,
        project_token,
        resolve_user_id,
        save_config,
        validate_user_id,
    )


def _label(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("A project label is required")
    value = raw.strip()
    if not value or len(value) > 120 or "\r" in value or "\n" in value:
        raise ValueError("A single-line project label is required")
    return value


def _find(config: Config, root: str) -> Project | None:
    normalized = normalize_root(root)
    return next((project for project in config.projects if project.root == normalized), None)


def _mask(user_id: str | None) -> str | None:
    if user_id is None:
        return None
    return "***" + user_id[-4:]


def status(root: str, config_path: Path = CONFIG_PATH, log_path: Path = LOG_PATH) -> dict[str, object]:
    config = load_config(config_path)
    project = _find(config, root)
    latest = None
    if project is not None:
        token = project_token(project.root)
        try:
            for line in reversed(log_path.read_text(encoding="utf-8").splitlines()):
                parts = line.split()
                if len(parts) == 5 and parts[-2] == token:
                    latest = parts[-1]
                    break
        except OSError:
            pass
    resolved = resolve_user_id(project, config) if project is not None else None
    source = None if project is None or resolved is None else ("override" if project.user_id is not None else "default")
    return {
        "configured": project is not None,
        "enabled": bool(project and project.enabled),
        "label": project.label if project else None,
        "user_source": source,
        "user_hint": _mask(resolved),
        "last_status_code": latest,
    }


def set_default(*, prompt: Callable[[str], str], config_path: Path = CONFIG_PATH) -> None:
    value = validate_user_id(prompt("钉钉工号（例如 38593）："))
    with config_lock(config_path):
        expected = file_hash(config_path)
        config = load_config(config_path)
        if value != config.default_user_id and any(project.enabled and project.user_id is None for project in config.projects):
            raise ValueError("Disable projects that inherit the default account before changing it")
        save_config(config_path, Config(value, config.projects), expected, _locked=True)


def prepare(
    root: str,
    label: str,
    *,
    prompt_override: Callable[[str], str],
    config_path: Path = CONFIG_PATH,
) -> Project:
    normalized = normalize_root(root)
    clean_label = _label(label)
    override_raw = prompt_override("项目覆盖钉钉工号（例如 38593；直接回车使用默认工号）：")
    override = None if not override_raw.strip() else validate_user_id(override_raw)
    project = Project(normalized, clean_label, False, override)
    with config_lock(config_path):
        expected = file_hash(config_path)
        config = load_config(config_path)
        existing = _find(config, normalized)
        if existing is not None and existing.enabled:
            raise ValueError("Disable the project before changing its account")
        projects = list(config.projects)
        if existing is None:
            projects.append(project)
        else:
            projects[projects.index(existing)] = project
        save_config(config_path, Config(config.default_user_id, tuple(projects)), expected, _locked=True)
    return project


def send_test(
    root: str,
    *,
    config_path: Path = CONFIG_PATH,
    sender: Callable[[str, str], None] = send_dingtalk,
) -> None:
    config = load_config(config_path)
    project = _find(config, root)
    if project is None:
        raise ValueError("Project is not configured")
    user_id = resolve_user_id(project, config)
    if user_id is None:
        raise ValueError("DingTalk account is not configured")
    sender(f"{project.label} 钉钉通知测试——收到此消息说明连接正常。", user_id)


def activate(root: str, *, config_path: Path = CONFIG_PATH, confirmed_received: bool) -> None:
    if confirmed_received is not True:
        raise ValueError("Phone receipt confirmation is required")
    normalized = normalize_root(root)
    with config_lock(config_path):
        expected = file_hash(config_path)
        config = load_config(config_path)
        project = _find(config, normalized)
        if project is None:
            raise ValueError("Project is not configured")
        if resolve_user_id(project, config) is None:
            raise ValueError("DingTalk account is not configured")
        projects = tuple(replace(item, enabled=True) if item.root == normalized else item for item in config.projects)
        save_config(config_path, Config(config.default_user_id, projects), expected, _locked=True)


def disable(root: str, *, config_path: Path = CONFIG_PATH) -> None:
    normalized = normalize_root(root)
    with config_lock(config_path):
        expected = file_hash(config_path)
        config = load_config(config_path)
        if _find(config, normalized) is None:
            raise ValueError("Project is not configured")
        projects = tuple(replace(item, enabled=False) if item.root == normalized else item for item in config.projects)
        save_config(config_path, Config(config.default_user_id, projects), expected, _locked=True)


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage per-project Claude Code DingTalk notifications")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("set-default")
    for name in ("status", "prepare", "test", "activate", "disable"):
        command = sub.add_parser(name)
        command.add_argument("--root", required=True)
        if name == "prepare":
            command.add_argument("--label", required=True)
        if name == "activate":
            command.add_argument("--confirmed-received", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command in ("set-default", "prepare") and not sys.stdin.isatty():
            raise ValueError("账号设置必须在本地交互终端完成")
        if args.command == "set-default":
            set_default(prompt=input, config_path=CONFIG_PATH)
            print("默认钉钉工号已保存。")
        elif args.command == "status":
            print(json.dumps(status(args.root, CONFIG_PATH, LOG_PATH), ensure_ascii=False))
        elif args.command == "prepare":
            prepare(args.root, args.label, prompt_override=input, config_path=CONFIG_PATH)
            print("项目已登记，目前保持停用。请先发送测试消息。")
        elif args.command == "test":
            send_test(args.root, config_path=CONFIG_PATH)
            print("测试消息已提交，请检查手机钉钉。")
        elif args.command == "activate":
            activate(args.root, config_path=CONFIG_PATH, confirmed_received=args.confirmed_received)
            print("项目钉钉通知已启用。")
        else:
            disable(args.root, config_path=CONFIG_PATH)
            print("项目钉钉通知已停用；其他项目和邮件通知未改变。")
    except Exception as error:
        message = str(error) if str(error) == "账号设置必须在本地交互终端完成" else "操作未完成；请检查项目状态、账号和网络。"
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())

