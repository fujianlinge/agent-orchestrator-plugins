"""Non-secret configuration and Windows project routing for DingTalk notices."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
import msvcrt
import ntpath
import os
from pathlib import Path
import tempfile
import time


@dataclass(frozen=True)
class Project:
    root: str
    label: str
    enabled: bool
    user_id: str | None


@dataclass(frozen=True)
class Config:
    default_user_id: str | None
    projects: tuple[Project, ...]


def normalize_root(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw or not ntpath.isabs(raw):
        raise ValueError("An absolute Windows project path is required")
    return ntpath.normcase(ntpath.normpath(os.path.realpath(raw.strip())))


def validate_user_id(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("A DingTalk user ID is required")
    value = raw.strip()
    if not value or len(value) > 256 or any(mark in value for mark in (",", "，", ";", "；", "\r", "\n")):
        raise ValueError("Exactly one DingTalk user ID is required")
    return value


def _validate_label(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError("A project label is required")
    value = raw.strip()
    if not value or "\r" in value or "\n" in value or len(value) > 120:
        raise ValueError("A single-line project label is required")
    return value


def project_token(root: str) -> str:
    return hashlib.sha256(normalize_root(root).encode("utf-8")).hexdigest()[:12]


def file_hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def load_config(path: Path) -> Config:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config(None, ())
    if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("projects"), list):
        raise ValueError("Invalid DingTalk notification configuration")
    default_raw = raw.get("defaultUserId")
    default_user_id = None if default_raw is None else validate_user_id(default_raw)
    projects: list[Project] = []
    seen: set[str] = set()
    for item in raw["projects"]:
        if not isinstance(item, dict) or not all(key in item for key in ("root", "label", "enabled", "userId")):
            raise ValueError("Invalid project entry")
        root = normalize_root(item["root"])
        if root in seen or type(item["enabled"]) is not bool:
            raise ValueError("Invalid or duplicate project entry")
        user_raw = item["userId"]
        user_id = None if user_raw is None else validate_user_id(user_raw)
        projects.append(Project(root, _validate_label(item["label"]), item["enabled"], user_id))
        seen.add(root)
    return Config(default_user_id, tuple(projects))


@contextmanager
def config_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+b") as stream:
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b"\0")
            stream.flush()
        deadline = time.monotonic() + 10.0
        while True:
            try:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("DingTalk notification configuration is busy") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _encoded(config: Config) -> bytes:
    roots = [normalize_root(project.root) for project in config.projects]
    if len(roots) != len(set(roots)):
        raise ValueError("Duplicate project root")
    default_user_id = None if config.default_user_id is None else validate_user_id(config.default_user_id)
    projects = []
    for project in config.projects:
        projects.append(
            {
                "root": normalize_root(project.root),
                "label": _validate_label(project.label),
                "enabled": bool(project.enabled),
                "userId": None if project.user_id is None else validate_user_id(project.user_id),
            }
        )
    value = {"version": 1, "defaultUserId": default_user_id, "projects": projects}
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _atomic_write(path: Path, content: bytes) -> None:
    fd, temporary = tempfile.mkstemp(prefix=".project-dingtalk-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_config(path: Path, config: Config, expected_hash: str | None, *, _locked: bool = False) -> None:
    if not _locked:
        with config_lock(path):
            return save_config(path, config, expected_hash, _locked=True)
    if file_hash(path) != expected_hash:
        raise ValueError("DingTalk notification configuration changed; reload before saving")
    content = _encoded(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    if file_hash(path) != expected_hash:
        raise ValueError("DingTalk notification configuration changed during save")
    if expected_hash is not None:
        _atomic_write(path.with_name(path.name + ".bak"), path.read_bytes())
    _atomic_write(path, content)


def resolve_project(cwd: str, projects: tuple[Project, ...]) -> Project | None:
    try:
        current = normalize_root(cwd)
    except ValueError:
        return None
    matches = [
        project
        for project in projects
        if project.enabled and (current == project.root or current.startswith(project.root.rstrip("\\") + "\\"))
    ]
    return max(matches, key=lambda project: len(project.root)) if matches else None


def resolve_user_id(project: Project, config: Config) -> str | None:
    value = project.user_id if project.user_id is not None else config.default_user_id
    if value is None:
        return None
    try:
        return validate_user_id(value)
    except ValueError:
        return None

