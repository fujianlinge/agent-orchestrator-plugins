"""Convert a matching main-session event into a completion notice."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

if __package__:
    from .project_config import Project, normalize_root
else:
    from project_config import Project, normalize_root


@dataclass(frozen=True)
class Notice:
    subject: str
    body: str


STATUS = {"Stop": "本轮回复结束", "StopFailure": "本轮异常停止"}
BEIJING_TIME = timezone(timedelta(hours=8))


def route_notice(event: object, projects: list[Project], now: datetime) -> tuple[Project, Notice] | None:
    if not isinstance(event, dict):
        return None
    name = event.get("hook_event_name")
    if not isinstance(name, str) or name not in STATUS or event.get("agent_id") or event.get("stop_hook_active"):
        return None
    session = event.get("session_id")
    if not isinstance(session, str) or not session:
        return None
    if name == "Stop":
        for key in ("background_tasks", "session_crons"):
            value = event.get(key, [])
            if not isinstance(value, list) or value:
                return None
    try:
        cwd = normalize_root(event.get("cwd"))
    except ValueError:
        return None
    matches = [p for p in projects if p.enabled and (cwd == p.root or cwd.startswith(p.root.rstrip("\\") + "\\"))]
    if not matches:
        return None
    project = max(matches, key=lambda p: len(p.root))
    status = STATUS[name]
    local_time = now.astimezone(BEIJING_TIME)
    time_label = "本轮回复结束时间" if name == "Stop" else "本轮异常停止时间"
    body = (
        f"项目：{project.label}\n"
        f"状态：{status}\n"
        f"{time_label}（北京时间）：{local_time.year}年{local_time.month}月{local_time.day}日 {local_time:%H:%M}\n"
        f"会话：{session[-8:]}\n"
    )
    if name == "Stop":
        reply = event.get("last_assistant_message")
        if not isinstance(reply, str) or not reply.strip():
            reply = "未获取到回复内容"
        body += f"\nClaude 最后回复：\n{reply}"
    return project, Notice(f"{project.label}：{status}", body)
