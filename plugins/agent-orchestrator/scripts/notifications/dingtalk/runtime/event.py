"""Filter Claude Code events and build privacy-bounded DingTalk Markdown."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import html
import re
from typing import Callable
import unicodedata

if __package__:
    from .project_config import Config, Project, project_token, resolve_project, resolve_user_id
else:
    from project_config import Config, Project, project_token, resolve_project, resolve_user_id


BEIJING_TIME = timezone(timedelta(hours=8))
MAX_REPLY_CHARS = 1500
TRUNCATION_NOTE = "（回复内容超过 1500 字，已截断）"


@dataclass(frozen=True)
class Notice:
    markdown: str
    project_token: str


def _opening_fence(stripped: str) -> tuple[str, int] | None:
    fence = re.match(r"^(`{3,}|~{3,})", stripped)
    if fence is None:
        return None
    marker = fence.group(1)
    if marker[0] in stripped[len(marker) :]:
        return None
    return marker[0], len(marker)


def _closing_fence(stripped: str, fence: tuple[str, int]) -> bool:
    marker, minimum_length = fence
    return re.fullmatch(re.escape(marker) + "{" + str(minimum_length) + ",}\\s*", stripped) is not None


def _protect_multiline_urls_and_code_spans(text: str, protect: Callable[[str], str]) -> str:
    output: list[str] = []
    cursor = 0
    while cursor < len(text):
        url = re.search(r"https?://\S+", text[cursor:])
        url_start = cursor + url.start() if url is not None else -1
        opening = text.find("`", cursor)
        if url_start >= 0 and (opening < 0 or url_start < opening):
            url_end = cursor + url.end()
            output.append(text[cursor:url_start])
            output.append(protect(text[url_start:url_end]))
            cursor = url_end
            continue
        if opening < 0:
            output.append(text[cursor:])
            break
        output.append(text[cursor:opening])
        opening_end = opening
        while opening_end < len(text) and text[opening_end] == "`":
            opening_end += 1
        marker_length = opening_end - opening
        search = opening_end
        closing = -1
        closing_end = -1
        while search < len(text):
            candidate = text.find("`", search)
            if candidate < 0:
                break
            candidate_end = candidate
            while candidate_end < len(text) and text[candidate_end] == "`":
                candidate_end += 1
            if candidate_end - candidate == marker_length:
                closing = candidate
                closing_end = candidate_end
                break
            search = candidate_end
        if closing < 0:
            output.append(text[opening:opening_end])
            cursor = opening_end
            continue
        value = text[opening_end:closing]
        if "\n" in value:
            output.append(protect(value))
        else:
            output.append(text[opening:closing_end])
        cursor = closing_end
    return "".join(output)


def _protect_multiline_inline_code(text: str) -> tuple[str, list[str]]:
    protected: list[str] = []

    def protect(value: str) -> str:
        protected.append(value)
        return f"\ue100{len(protected) - 1}\ue101"

    output: list[str] = []
    outside_fence: list[str] = []
    fence: tuple[str, int] | None = None

    def flush_outside() -> None:
        if outside_fence:
            output.append(_protect_multiline_urls_and_code_spans("".join(outside_fence), protect))
            outside_fence.clear()

    for source_line in text.splitlines(keepends=True):
        stripped = source_line.rstrip("\n").strip()
        if fence is None:
            opening = _opening_fence(stripped)
            if opening is None:
                outside_fence.append(source_line)
            else:
                flush_outside()
                output.append(source_line)
                fence = opening
        else:
            output.append(source_line)
            if _closing_fence(stripped, fence):
                fence = None
    flush_outside()
    return "".join(output), protected


def _protect_urls_and_code_spans(line: str, protect: Callable[[str], str]) -> str:
    output: list[str] = []
    cursor = 0
    while cursor < len(line):
        url = re.search(r"https?://\S+", line[cursor:])
        url_start = cursor + url.start() if url is not None else -1
        opening = line.find("`", cursor)
        if url_start >= 0 and (opening < 0 or url_start < opening):
            url_end = cursor + url.end()
            output.append(line[cursor:url_start])
            output.append(protect(line[url_start:url_end]))
            cursor = url_end
            continue
        if opening < 0:
            output.append(line[cursor:])
            break
        output.append(line[cursor:opening])
        opening_end = opening
        while opening_end < len(line) and line[opening_end] == "`":
            opening_end += 1
        marker_length = opening_end - opening
        search = opening_end
        closing = -1
        closing_end = -1
        while search < len(line):
            candidate = line.find("`", search)
            if candidate < 0:
                break
            candidate_end = candidate
            while candidate_end < len(line) and line[candidate_end] == "`":
                candidate_end += 1
            if candidate_end - candidate == marker_length:
                closing = candidate
                closing_end = candidate_end
                break
            search = candidate_end
        if closing < 0:
            output.append(line[opening:opening_end])
            cursor = opening_end
            continue
        output.append(protect(line[opening_end:closing]))
        cursor = closing_end
    return "".join(output)


def _strip_inline_markdown(line: str) -> str:
    protected: list[str] = []

    def protect(value: str) -> str:
        protected.append(value)
        return f"\ue000{len(protected) - 1}\ue001"

    # Protect technical content before interpreting any display-oriented Markdown.
    line = _protect_urls_and_code_spans(line, protect)
    line = re.sub(r"(?i)&(?:#x20|#32|nbsp);", " ", line)
    line = re.sub(
        r"(?<!\S)(?:\S*[\\/]\S*|\S*\.[A-Za-z0-9][A-Za-z0-9._-]*[,.;:!?，。；：！？)\]}'\"]*)(?!\S)",
        lambda match: protect(match.group(0)),
        line,
    )
    line = re.sub(
        r"(?<!\w)__[A-Za-z_][A-Za-z0-9_]*__(?!\w)",
        lambda match: protect(match.group(0)),
        line,
    )

    line = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"\1 (\2)", line)
    line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", line)
    line = html.unescape(line)
    line = re.sub(r"(?<!\*)\*\*(?!\s)(.+?)(?<!\s)\*\*(?!\*)", r"\1", line)
    line = re.sub(r"(?<!_)__(?!\s)(.+?)(?<!\s)__(?!_)", r"\1", line)
    line = re.sub(r"(?<!~)~~(?!\s)(.+?)(?<!\s)~~(?!~)", r"\1", line)
    line = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])", r"\1", line)
    line = re.sub(r"(?<![\w_])_(?!\s)([^_\n]+?)(?<!\s)_(?![\w_])", r"\1", line)
    for index in range(len(protected) - 1, -1, -1):
        line = line.replace(f"\ue000{index}\ue001", protected[index])
    return line


def _to_plain_text(raw: object) -> str:
    if not isinstance(raw, str):
        return "未获取到回复内容"
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    normalized = "".join(
        char for char in normalized if char in ("\n", "\t") or not unicodedata.category(char).startswith("C")
    )
    normalized, multiline_code = _protect_multiline_inline_code(normalized)
    output: list[str] = []
    fence_marker: tuple[str, int] | None = None
    for source_line in normalized.split("\n"):
        stripped = source_line.strip()
        if fence_marker is None:
            opening = _opening_fence(stripped)
            if opening is not None:
                fence_marker = opening
                continue
        else:
            if _closing_fence(stripped, fence_marker):
                fence_marker = None
                continue

        if fence_marker is not None:
            line = source_line.rstrip()
        else:
            line = re.sub(r"^\s{0,3}#{1,6}\s+", "", source_line)
            line = re.sub(r"^\s*>\s?", "", line)
            line = re.sub(r"^\s*[-*+]\s+", "• ", line)
            line = _strip_inline_markdown(line)
            line = line.rstrip()
            if line.strip() == "\\":
                line = ""

        if not line and output and not output[-1]:
            continue
        output.append(line)

    cleaned = "\n".join(output).strip()
    for index in range(len(multiline_code) - 1, -1, -1):
        cleaned = cleaned.replace(f"\ue100{index}\ue101", multiline_code[index])
    return cleaned or "未获取到回复内容"


def build_delivery(event: object, config: Config, now: datetime) -> tuple[Project, str, Notice] | None:
    if not isinstance(event, dict):
        return None
    event_name = event.get("hook_event_name")
    if event_name not in ("Stop", "StopFailure") or event.get("agent_id") or event.get("stop_hook_active"):
        return None
    session_id = event.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return None
    if event_name == "Stop":
        for field in ("background_tasks", "session_crons"):
            value = event.get(field, [])
            if not isinstance(value, list) or value:
                return None
    cwd = event.get("cwd")
    if not isinstance(cwd, str):
        return None
    project = resolve_project(cwd, config.projects)
    if project is None:
        return None
    user_id = resolve_user_id(project, config)
    if user_id is None:
        return None
    local_time = now.astimezone(BEIJING_TIME)
    time_text = f"{local_time.year}年{local_time.month}月{local_time.day}日 {local_time:%H:%M}"
    if event_name == "Stop":
        heading = "Claude Code 任务完成"
        status = "本轮回复结束"
        time_label = "完成时间"
    else:
        heading = "⚠️ Claude Code 异常停止"
        status = "本轮异常停止"
        time_label = "异常停止时间"
    message = (
        f"{heading}\n\n"
        f"项目：{project.label}\n"
        f"状态：{status}\n"
        f"{time_label}（北京时间）：{time_text}\n"
        f"会话：{session_id[-8:]}"
    )
    if event_name == "Stop":
        reply = _to_plain_text(event.get("last_assistant_message"))
        truncated = len(reply) > MAX_REPLY_CHARS
        reply = reply[:MAX_REPLY_CHARS]
        message += f"\n\nClaude 最后回复\n\n{reply}"
        if truncated:
            message += f"\n\n{TRUNCATION_NOTE}"
    return project, user_id, Notice(message, project_token(project.root))
