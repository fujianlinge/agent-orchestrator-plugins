"""Nonblocking Claude Code Stop/StopFailure hook."""

from datetime import datetime
import json
from pathlib import Path
import sys
from typing import Callable, TextIO

if __package__:
    from .credential_store import read_password
    from .event import route_notice
    from .mailer import send_notice
    from .project_config import credential_target, load_projects
else:
    from credential_store import read_password
    from event import route_notice
    from mailer import send_notice
    from project_config import credential_target, load_projects

CONFIG_PATH = Path.home() / ".claude" / "project-mail-notify.json"
LOG_PATH = Path.home() / ".claude" / "logs" / "project-mail-notify.log"


def _log(code: str, when: datetime, path: Path, root: str | None = None) -> None:
    try:
        token = credential_target(root)[-12:] if root else "GLOBAL"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"{when:%Y-%m-%d %H:%M:%S %z} {token} {code}\n")
    except OSError:
        pass


def main(stdin: TextIO, *, config_path: Path = CONFIG_PATH, log_path: Path = LOG_PATH,
         now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
         credential_reader: Callable[[str], str | None] = read_password,
         sender: Callable = send_notice) -> int:
    try:
        event = json.load(stdin)
    except (ValueError, OSError, UnicodeError):
        _log("BAD_EVENT", now(), log_path)
        return 0
    try:
        projects = load_projects(config_path)
        routed = route_notice(event, projects, now())
    except Exception:
        _log("CONFIG_OR_ROUTE_ERROR", now(), log_path)
        return 0
    if routed is None:
        return 0
    project, notice = routed
    try:
        password = credential_reader(credential_target(project.root))
    except Exception:
        _log("CREDENTIAL_ERROR", now(), log_path, project.root)
        return 0
    if not password:
        _log("CREDENTIAL_MISSING", now(), log_path, project.root)
        return 0
    try:
        sender(notice, project.address, password)
    except Exception:
        _log("SEND_FAILED", now(), log_path, project.root)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.stdin))
