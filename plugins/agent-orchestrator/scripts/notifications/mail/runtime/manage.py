"""Interactive, explicit management of project mail notifications."""

import argparse
from dataclasses import replace
from datetime import datetime
import getpass
import json
from pathlib import Path
import sys
from typing import Callable

if __package__:
    from .credential_store import read_password, write_password
    from .event import Notice
    from .hook import CONFIG_PATH, LOG_PATH
    from .mailer import is_single_address, send_notice
    from .project_config import Project, config_lock, credential_target, file_hash, load_projects, normalize_root, save_projects
else:
    from credential_store import read_password, write_password
    from event import Notice
    from hook import CONFIG_PATH, LOG_PATH
    from mailer import is_single_address, send_notice
    from project_config import Project, config_lock, credential_target, file_hash, load_projects, normalize_root, save_projects

SETTINGS_PATH = Path.home() / ".claude" / "settings.json"


def status(root: str, config_path: Path = CONFIG_PATH, log_path: Path = LOG_PATH) -> dict[str, object]:
    normalized = normalize_root(root)
    project = next((p for p in load_projects(config_path) if p.root == normalized), None)
    latest = None
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
        token = credential_target(normalized)[-12:]
        for line in reversed(lines):
            parts = line.split()
            if len(parts) >= 2 and parts[-2] == token:
                latest = parts[-1]
                break
    except OSError:
        pass
    return {"configured": project is not None, "enabled": bool(project and project.enabled),
            "label": project.label if project else None, "last_error_code": latest}


def prepare(root: str, label: str, *, prompt: Callable[[str], str], secret_prompt: Callable[[str], str],
            writer: Callable[[str, str, str], None], config_path: Path = CONFIG_PATH,
            settings_path: Path = SETTINGS_PATH) -> Project:
    normalized = normalize_root(root)
    if not isinstance(label, str) or not label.strip() or "\n" in label or "\r" in label:
        raise ValueError("A single-line project label is required")
    expected = file_hash(config_path)
    address = prompt("企业邮箱地址：").strip()
    if not is_single_address(address):
        raise ValueError("A single valid enterprise email address is required")
    password = secret_prompt("三方客户端安全密码（输入时不显示）：")
    if not password:
        raise ValueError("A non-empty app password is required")
    project = Project(normalized, label.strip(), address, False)
    with config_lock(config_path):
        if file_hash(config_path) != expected:
            raise ValueError("Project configuration changed; try again")
        projects = load_projects(config_path)
        existing = next((p for p in projects if p.root == normalized), None)
        if existing and existing.enabled:
            raise ValueError("Disable the project before changing its credential")
        replacement = [p for p in projects if p.root != normalized] + [project]
        # Save disabled state first; a failed WinCred write can be retried safely.
        save_projects(config_path, replacement, expected, _locked=True)
        writer(credential_target(normalized), address, password)
    return project


def send_test(root: str, *, config_path: Path = CONFIG_PATH,
              credential_reader: Callable[[str], str | None] = read_password,
              sender: Callable = send_notice,
              now: Callable[[], datetime] = lambda: datetime.now().astimezone()) -> None:
    normalized = normalize_root(root)
    project = next((p for p in load_projects(config_path) if p.root == normalized), None)
    if project is None:
        raise ValueError("Project is not configured")
    password = credential_reader(credential_target(normalized))
    if not password:
        raise ValueError("Credential is missing")
    notice = Notice(f"{project.label}：邮件提醒测试", f"项目：{project.label}\n状态：测试\n时间：{now():%Y-%m-%d %H:%M %z}\n")
    sender(notice, project.address, password)


def activate(root: str, *, config_path: Path = CONFIG_PATH, confirmed_received: bool) -> None:
    if confirmed_received is not True:
        raise ValueError("Phone receipt confirmation is required")
    normalized = normalize_root(root)
    with config_lock(config_path):
        expected = file_hash(config_path)
        projects = load_projects(config_path)
        if not any(p.root == normalized for p in projects):
            raise ValueError("Project is not configured")
        save_projects(config_path, [replace(p, enabled=True) if p.root == normalized else p for p in projects], expected, _locked=True)


def disable(root: str, *, config_path: Path = CONFIG_PATH) -> None:
    normalized = normalize_root(root)
    with config_lock(config_path):
        expected = file_hash(config_path)
        projects = load_projects(config_path)
        if not any(p.root == normalized for p in projects):
            raise ValueError("Project is not configured")
        save_projects(config_path, [replace(p, enabled=False) if p.root == normalized else p for p in projects], expected, _locked=True)


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage per-project Claude Code mail notifications")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "prepare", "test", "activate", "disable"):
        command = sub.add_parser(name)
        command.add_argument("--root", required=True)
        if name == "prepare":
            command.add_argument("--label", required=True)
        if name == "activate":
            command.add_argument("--confirmed-received", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            print(json.dumps(status(args.root), ensure_ascii=False))
        elif args.command == "prepare":
            if not sys.stdin.isatty():
                raise ValueError("Prepare requires an interactive terminal")
            prepare(args.root, args.label, prompt=input, secret_prompt=getpass.getpass, writer=write_password)
            print("已保存项目配置（仍停用）。请先运行 test，再确认手机收件。")
        elif args.command == "test":
            send_test(args.root)
            print("已提交一封测试邮件。请检查手机收件箱。")
        elif args.command == "activate":
            activate(args.root, confirmed_received=args.confirmed_received)
            print("项目通知已启用。")
        else:
            disable(args.root)
            print("项目通知已停用；凭据保留。")
    except Exception:
        # Do not print exception text: SMTP or credential errors can contain secrets.
        print("操作未完成；请检查配置、网络和凭据。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())
