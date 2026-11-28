"""Fail-closed, per-project configuration for the subagent context guard."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
import msvcrt
import ntpath
import os
from pathlib import Path
import tempfile
import time


@dataclass(frozen=True)
class GuardDefaults:
    auto_compact_threshold: int = 2
    window_seconds: int = 600


@dataclass(frozen=True)
class ProjectEntry:
    root: str
    enabled: bool


@dataclass(frozen=True)
class GuardConfig:
    version: int
    defaults: GuardDefaults
    projects: tuple[ProjectEntry, ...]


def _disabled_config() -> GuardConfig:
    return GuardConfig(1, GuardDefaults(), ())


def normalize_root(raw: str | Path) -> str:
    try:
        value = os.fspath(raw).strip()
    except (AttributeError, TypeError):
        raise ValueError("An absolute Windows project path is required") from None
    if not value or "\x00" in value or not ntpath.isabs(value):
        raise ValueError("An absolute Windows project path is required")
    return ntpath.normcase(ntpath.normpath(os.path.realpath(value)))


def _positive_int(value: object, field: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{field} must be a positive integer")
    return value


def load_config(path: Path) -> GuardConfig:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("version") != 1:
            raise ValueError("Unsupported context guard configuration")
        defaults_raw = raw.get("defaults", {})
        projects_raw = raw.get("projects", [])
        if not isinstance(defaults_raw, dict) or not isinstance(projects_raw, list):
            raise ValueError("Invalid context guard configuration")
        defaults = GuardDefaults(
            _positive_int(defaults_raw.get("autoCompactThreshold", 2), "autoCompactThreshold"),
            _positive_int(defaults_raw.get("windowSeconds", 600), "windowSeconds"),
        )
        projects: list[ProjectEntry] = []
        seen: set[str] = set()
        for item in projects_raw:
            if not isinstance(item, dict) or type(item.get("enabled")) is not bool:
                raise ValueError("Invalid project entry")
            root = normalize_root(item.get("root"))
            if root in seen:
                raise ValueError("Duplicate project root")
            projects.append(ProjectEntry(root, item["enabled"]))
            seen.add(root)
        return GuardConfig(1, defaults, tuple(projects))
    except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return _disabled_config()


def resolve_project(cwd: str | Path, projects: tuple[ProjectEntry, ...]) -> ProjectEntry | None:
    try:
        current = normalize_root(cwd)
    except ValueError:
        return None
    matches = []
    for project in projects:
        try:
            root = normalize_root(project.root)
        except ValueError:
            continue
        if current == root or current.startswith(root.rstrip("\\") + "\\"):
            matches.append(project)
    return max(matches, key=lambda item: len(normalize_root(item.root))) if matches else None


def set_project(config: GuardConfig, root: str | Path, enabled: bool) -> GuardConfig:
    if type(enabled) is not bool:
        raise ValueError("enabled must be a boolean")
    normalized = normalize_root(root)
    replacement = ProjectEntry(normalized, enabled)
    projects: list[ProjectEntry] = []
    replaced = False
    for project in config.projects:
        if normalize_root(project.root) == normalized:
            if not replaced:
                projects.append(replacement)
                replaced = True
        else:
            projects.append(ProjectEntry(normalize_root(project.root), project.enabled))
    if not replaced:
        projects.append(replacement)
    return GuardConfig(1, config.defaults, tuple(projects))


@contextmanager
def _config_lock(path: Path):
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
                    raise TimeoutError("Context guard configuration is busy") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _encoded(config: GuardConfig) -> bytes:
    if config.version != 1:
        raise ValueError("Unsupported context guard configuration")
    defaults = GuardDefaults(
        _positive_int(config.defaults.auto_compact_threshold, "autoCompactThreshold"),
        _positive_int(config.defaults.window_seconds, "windowSeconds"),
    )
    roots: set[str] = set()
    projects = []
    for project in config.projects:
        root = normalize_root(project.root)
        if root in roots or type(project.enabled) is not bool:
            raise ValueError("Invalid or duplicate project entry")
        roots.add(root)
        projects.append({"root": root, "enabled": project.enabled})
    value = {
        "version": 1,
        "defaults": {
            "autoCompactThreshold": defaults.auto_compact_threshold,
            "windowSeconds": defaults.window_seconds,
        },
        "projects": projects,
    }
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def save_config(path: Path, config: GuardConfig) -> None:
    content = _encoded(config)
    with _config_lock(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=".project-context-guard-", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
