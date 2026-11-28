"""Non-secret per-project configuration; Windows path identity is case-insensitive."""

from dataclasses import asdict, dataclass
from contextlib import contextmanager
import hashlib
import json
import ntpath
import os
from pathlib import Path
import tempfile
import time
import msvcrt


@dataclass(frozen=True)
class Project:
    root: str
    label: str
    address: str
    enabled: bool


def normalize_root(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw or not ntpath.isabs(raw):
        raise ValueError("An absolute Windows project path is required")
    # Windows normcase gives a stable comparison key, regardless of caller spelling.
    return ntpath.normcase(ntpath.normpath(os.path.realpath(raw)))


def credential_target(root: str) -> str:
    digest = hashlib.sha256(normalize_root(root).encode("utf-8")).hexdigest()
    return f"ClaudeCode.ProjectMailNotify.{digest}"


def file_hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def load_projects(path: Path) -> list[Project]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("projects"), list):
        raise ValueError("Invalid project configuration")
    result = []
    seen = set()
    for item in data["projects"]:
        if not isinstance(item, dict) or not all(k in item for k in ("root", "label", "address", "enabled")):
            raise ValueError("Invalid project entry")
        root = normalize_root(item["root"])
        if root in seen or not isinstance(item["label"], str) or not isinstance(item["address"], str) or type(item["enabled"]) is not bool:
            raise ValueError("Invalid or duplicate project entry")
        seen.add(root)
        result.append(Project(root, item["label"], item["address"], item["enabled"]))
    return result


@contextmanager
def config_lock(path: Path):
    """Serialize cooperating config/credential writers across processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+b") as stream:
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b"\0")
            stream.flush()
        deadline = time.monotonic() + 10
        while True:
            try:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Project configuration is busy") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def save_projects(path: Path, projects: list[Project], expected_hash: str | None, *, _locked: bool = False) -> None:
    if not _locked:
        with config_lock(path):
            return save_projects(path, projects, expected_hash, _locked=True)
    if file_hash(path) != expected_hash:
        raise ValueError("Project configuration changed; reload before saving")
    roots = [normalize_root(p.root) for p in projects]
    if len(roots) != len(set(roots)):
        raise ValueError("Duplicate project root")
    content = json.dumps({"version": 1, "projects": [asdict(p) for p in projects]}, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".project-mail-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if file_hash(path) != expected_hash:
            raise ValueError("Project configuration changed during save")
        if expected_hash is not None:
            backup = path.with_name(path.name + ".bak")
            backup.write_bytes(path.read_bytes())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
