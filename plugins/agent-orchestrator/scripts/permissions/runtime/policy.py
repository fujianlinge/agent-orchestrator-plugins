"""Pure merge policy for project-scoped Claude Code permissions."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Mapping


POLICY_VERSION = "1"

SAFE_ALLOW_RULES = (
    "Bash(git status *)",
    "Bash(git diff *)",
    "Bash(git add *)",
    "Bash(git commit *)",
    "Bash(git log *)",
    "Bash(git show *)",
    "Bash(git rev-parse *)",
)

SAFE_DENY_RULES = (
    "Bash(git push *)",
    "Bash(git reset --hard *)",
    "Bash(git clean *)",
    "Bash(git checkout -- *)",
    "Bash(git restore .)",
    "Bash(git restore --staged .)",
)

_UNSAFE_ALLOW_RULES = ("Bash", "Bash(*)")


@dataclass(frozen=True)
class MergePlan:
    settings: dict[str, object]
    status: str
    blocked: bool
    unsafe: tuple[str, ...]
    added_allow: tuple[str, ...]
    added_deny: tuple[str, ...]
    removed_unsafe: tuple[str, ...]
    previous_default_mode_present: bool
    previous_default_mode: object
    changed_default_mode: bool


def _permissions(settings: Mapping[str, object]) -> dict[str, object]:
    raw = settings.get("permissions", {})
    if not isinstance(raw, dict):
        raise ValueError("permissions must be an object")
    result = deepcopy(raw)
    for field in ("allow", "deny"):
        value = result.get(field, [])
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"permissions.{field} must be a string array")
    return result


def _deduplicated(items: list[str]) -> list[str]:
    seen: set[str] = set()
    return [item for item in items if not (item in seen or seen.add(item))]


def detect_unsafe_permissions(settings: Mapping[str, object]) -> tuple[str, ...]:
    permissions = _permissions(settings)
    allow = permissions.get("allow", [])
    findings = [rule for rule in _UNSAFE_ALLOW_RULES if rule in allow]
    if permissions.get("defaultMode") == "bypassPermissions":
        findings.append("defaultMode:bypassPermissions")
    return tuple(findings)


def build_merge_plan(settings: Mapping[str, object], remove_unsafe: bool) -> MergePlan:
    if not isinstance(settings, Mapping):
        raise ValueError("settings must be an object")
    merged = deepcopy(dict(settings))
    permissions = _permissions(settings)
    unsafe = detect_unsafe_permissions(settings)
    previous_present = "defaultMode" in permissions
    previous_mode = deepcopy(permissions.get("defaultMode"))

    if unsafe and not remove_unsafe:
        return MergePlan(
            settings=merged,
            status="UNSAFE_EXISTING_ALLOW",
            blocked=True,
            unsafe=unsafe,
            added_allow=(),
            added_deny=(),
            removed_unsafe=(),
            previous_default_mode_present=previous_present,
            previous_default_mode=previous_mode,
            changed_default_mode=False,
        )

    allow = _deduplicated(list(permissions.get("allow", [])))
    removed = tuple(rule for rule in _UNSAFE_ALLOW_RULES if rule in allow)
    if remove_unsafe:
        allow = [item for item in allow if item not in _UNSAFE_ALLOW_RULES]
    deny = _deduplicated(list(permissions.get("deny", [])))

    added_allow = tuple(rule for rule in SAFE_ALLOW_RULES if rule not in allow)
    added_deny = tuple(rule for rule in SAFE_DENY_RULES if rule not in deny)
    allow.extend(added_allow)
    deny.extend(added_deny)
    permissions["allow"] = allow
    permissions["deny"] = deny
    permissions["defaultMode"] = "acceptEdits"
    merged["permissions"] = permissions
    return MergePlan(
        settings=merged,
        status="ENABLED",
        blocked=False,
        unsafe=unsafe,
        added_allow=added_allow,
        added_deny=added_deny,
        removed_unsafe=removed,
        previous_default_mode_present=previous_present,
        previous_default_mode=previous_mode,
        changed_default_mode=previous_mode != "acceptEdits",
    )

