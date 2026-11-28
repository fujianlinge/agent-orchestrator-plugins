"""Strict atomic storage and recovery for project permission settings."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import shutil
import tempfile
import time

from policy import MergePlan, POLICY_VERSION


class SettingsError(RuntimeError):
    pass


class SettingsConflict(SettingsError):
    pass


@dataclass(frozen=True)
class LoadedSettings:
    path: Path
    settings: dict[str, object]
    raw: bytes
    sha256: str
    existed: bool


@dataclass(frozen=True)
class AppliedChange:
    before_hash: str
    after_hash: str
    backup_path: Path | None
    added_allow: tuple[str, ...] = ()
    added_deny: tuple[str, ...] = ()
    removed_unsafe: tuple[str, ...] = ()
    previous_default_mode_present: bool = False
    previous_default_mode: object = None
    changed_default_mode: bool = False


@dataclass(frozen=True)
class ProjectState:
    project: str
    added_allow: tuple[str, ...]
    added_deny: tuple[str, ...]
    previous_default_mode_present: bool
    previous_default_mode: object
    changed_default_mode: bool
    backup_path: str | None
    before_hash: str
    after_hash: str
    enabled_at: str | None = None
    policy_version: str | None = None

    @classmethod
    def from_applied(cls, project: str, change: AppliedChange) -> "ProjectState":
        return cls(
            project=project,
            added_allow=change.added_allow,
            added_deny=change.added_deny,
            previous_default_mode_present=change.previous_default_mode_present,
            previous_default_mode=change.previous_default_mode,
            changed_default_mode=change.changed_default_mode,
            backup_path=str(change.backup_path) if change.backup_path else None,
            before_hash=change.before_hash,
            after_hash=change.after_hash,
            enabled_at=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            policy_version=POLICY_VERSION,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "project": self.project,
            "addedAllow": list(self.added_allow),
            "addedDeny": list(self.added_deny),
            "previousDefaultModePresent": self.previous_default_mode_present,
            "previousDefaultMode": self.previous_default_mode,
            "changedDefaultMode": self.changed_default_mode,
            "backupPath": self.backup_path,
            "beforeHash": self.before_hash,
            "afterHash": self.after_hash,
            "enabledAt": self.enabled_at,
            "policyVersion": self.policy_version,
        }

    def merge_applied(self, change: AppliedChange) -> "ProjectState":
        """Extend ownership after repairing drift without losing the original undo point."""
        return ProjectState(
            project=self.project,
            added_allow=tuple(dict.fromkeys((*self.added_allow, *change.added_allow))),
            added_deny=tuple(dict.fromkeys((*self.added_deny, *change.added_deny))),
            previous_default_mode_present=self.previous_default_mode_present,
            previous_default_mode=self.previous_default_mode,
            changed_default_mode=self.changed_default_mode or change.changed_default_mode,
            backup_path=self.backup_path,
            before_hash=self.before_hash,
            after_hash=change.after_hash,
            enabled_at=self.enabled_at
            or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            policy_version=self.policy_version or POLICY_VERSION,
        )

    @classmethod
    def from_dict(cls, value: dict[str, object]) -> "ProjectState":
        try:
            return cls(
                project=str(value["project"]),
                added_allow=tuple(value.get("addedAllow", [])),
                added_deny=tuple(value.get("addedDeny", [])),
                previous_default_mode_present=bool(value.get("previousDefaultModePresent", False)),
                previous_default_mode=value.get("previousDefaultMode"),
                changed_default_mode=bool(value.get("changedDefaultMode", False)),
                backup_path=str(value["backupPath"]) if value.get("backupPath") else None,
                before_hash=str(value["beforeHash"]),
                after_hash=str(value["afterHash"]),
                enabled_at=str(value["enabledAt"]) if value.get("enabledAt") else None,
                policy_version=str(value["policyVersion"]) if value.get("policyVersion") else None,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise SettingsError("Invalid project state") from exc


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_raw(path: Path) -> tuple[bool, bytes]:
    try:
        return True, path.read_bytes()
    except FileNotFoundError:
        return False, b""


def load_settings(path: Path) -> LoadedSettings:
    path = Path(path)
    existed, raw = _read_raw(path)
    if not existed:
        return LoadedSettings(path, {}, raw, _hash(raw), False)
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SettingsError("settings.local.json is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise SettingsError("settings.local.json must contain a JSON object")
    return LoadedSettings(path, value, raw, _hash(raw), True)


@contextmanager
def _lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".agent-orchestrator.lock")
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
                    raise SettingsError("settings.local.json is busy") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


@contextmanager
def state_lock(path: Path):
    """Serialize a complete shared-ledger read/modify/write transaction."""
    with _lock(Path(path)):
        yield


def _encoded(value: dict[str, object]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _backup(path: Path, raw: bytes, existed: bool) -> Path | None:
    if not existed:
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup = path.with_name(f"{path.name}.agent-orchestrator.{stamp}.bak")
    backup.write_bytes(raw)
    return backup


def _atomic_write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".agent-orchestrator-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _assert_unchanged(path: Path, loaded: LoadedSettings) -> None:
    exists, raw = _read_raw(path)
    if exists != loaded.existed or _hash(raw) != loaded.sha256:
        raise SettingsConflict("settings.local.json changed after preview")


def apply_plan(path: Path, loaded: LoadedSettings, plan: MergePlan) -> AppliedChange:
    if plan.blocked:
        raise SettingsError(plan.status)
    path = Path(path)
    with _lock(path):
        _assert_unchanged(path, loaded)
        target = _encoded(plan.settings)
        backup = _backup(path, loaded.raw, loaded.existed)
        _atomic_write(path, target)
        after = load_settings(path)
        if after.raw != target:
            raise SettingsError("post-write verification failed")
        return AppliedChange(
            before_hash=loaded.sha256,
            after_hash=after.sha256,
            backup_path=backup,
            added_allow=plan.added_allow,
            added_deny=plan.added_deny,
            removed_unsafe=plan.removed_unsafe,
            previous_default_mode_present=plan.previous_default_mode_present,
            previous_default_mode=plan.previous_default_mode,
            changed_default_mode=plan.changed_default_mode,
        )


def disable_policy(path: Path, state: ProjectState) -> AppliedChange:
    path = Path(path)
    with _lock(path):
        loaded = load_settings(path)
        value = dict(loaded.settings)
        permissions = value.get("permissions", {})
        if not isinstance(permissions, dict):
            raise SettingsError("permissions must be an object")
        permissions = dict(permissions)
        allow = permissions.get("allow", [])
        deny = permissions.get("deny", [])
        if not isinstance(allow, list) or not isinstance(deny, list):
            raise SettingsError("permission rules must be arrays")
        permissions["allow"] = [item for item in allow if item not in state.added_allow]
        permissions["deny"] = [item for item in deny if item not in state.added_deny]
        if state.changed_default_mode and permissions.get("defaultMode") == "acceptEdits":
            if state.previous_default_mode_present:
                permissions["defaultMode"] = state.previous_default_mode
            else:
                permissions.pop("defaultMode", None)
        value["permissions"] = permissions
        target = _encoded(value)
        backup = _backup(path, loaded.raw, loaded.existed)
        _atomic_write(path, target)
        after = load_settings(path)
        return AppliedChange(loaded.sha256, after.sha256, backup)


def restore_backup(path: Path, backup: Path, expected_hash: str) -> AppliedChange:
    path = Path(path)
    backup = Path(backup)
    with _lock(path):
        loaded = load_settings(path)
        if loaded.sha256 != expected_hash:
            raise SettingsConflict("settings.local.json changed; backup restore refused")
        try:
            target = backup.read_bytes()
        except OSError as exc:
            raise SettingsError("backup is unavailable") from exc
        try:
            value = json.loads(target.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise SettingsError("backup is not valid UTF-8 JSON") from exc
        if not isinstance(value, dict):
            raise SettingsError("backup must contain a JSON object")
        safety_backup = _backup(path, loaded.raw, loaded.existed)
        _atomic_write(path, target)
        after = load_settings(path)
        return AppliedChange(loaded.sha256, after.sha256, safety_backup)


def rollback_applied(path: Path, change: AppliedChange) -> None:
    """Undo a just-applied change only while its exact bytes are still present."""
    path = Path(path)
    if change.backup_path is not None:
        restore_backup(path, change.backup_path, change.after_hash)
        return
    with _lock(path):
        loaded = load_settings(path)
        if not loaded.existed or loaded.sha256 != change.after_hash:
            raise SettingsConflict("settings.local.json changed; rollback refused")
        path.unlink()


def load_state(path: Path) -> dict[str, ProjectState]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SettingsError("state ledger is unreadable") from exc
    if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("projects"), dict):
        raise SettingsError("state ledger is invalid")
    return {key: ProjectState.from_dict(value) for key, value in raw["projects"].items() if isinstance(value, dict)}


def save_state(path: Path, projects: dict[str, ProjectState]) -> None:
    value = {"version": 1, "projects": {key: state.to_dict() for key, state in sorted(projects.items())}}
    _atomic_write(Path(path), _encoded(value))
