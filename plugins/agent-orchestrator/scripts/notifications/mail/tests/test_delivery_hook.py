import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from project_config import Project, credential_target, save_projects
from event import Notice
from hook import main
from mailer import send_notice


NOW = datetime(2026, 10, 4, 12, 0, tzinfo=timezone.utc)


class DeliveryTests(unittest.TestCase):
    def test_delivery_uses_selected_project_only(self):
        with tempfile.TemporaryDirectory() as td:
            config = Path(td) / "projects.json"
            a = Project(r"d:\one", "Same", "one@example.com", True)
            b = Project(r"d:\two", "Same", "two@example.com", True)
            save_projects(config, [a, b], None)
            reads, sends = [], []
            def read(target):
                reads.append(target)
                return "secret-for-two"
            def send(notice, address, password):
                sends.append((notice, address, password))
            event = {"hook_event_name": "Stop", "cwd": r"D:\Two\src", "session_id": "123456789"}
            self.assertEqual(main(io.StringIO(json.dumps(event)), config_path=config, now=lambda: NOW, credential_reader=read, sender=send), 0)
            self.assertEqual(reads, [credential_target(b.root)])
            self.assertEqual(sends[0][1:], (b.address, "secret-for-two"))

    def test_unconfigured_event_never_reads_secret(self):
        with tempfile.TemporaryDirectory() as td:
            config = Path(td) / "projects.json"
            save_projects(config, [], None)
            def forbidden(*args):
                self.fail("Credential or network access on unmatched event")
            event = {"hook_event_name": "Stop", "cwd": r"D:\other", "session_id": "abc"}
            self.assertEqual(main(io.StringIO(json.dumps(event)), config_path=config, now=lambda: NOW, credential_reader=forbidden, sender=forbidden), 0)

    def test_transport_uses_verified_ssl(self):
        calls = []
        class SMTP:
            def __init__(self, host, port, *, context, timeout):
                calls.append((host, port, context.verify_mode, context.check_hostname, timeout))
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def login(self, address, password): calls.append((address, password))
            def send_message(self, message): calls.append((message["From"], message["To"]))
        send_notice(Notice("test", "test"), "a@example.com", "secret", smtp_factory=SMTP)
        self.assertEqual(calls[0][:2], ("smtp.mxhichina.com", 465))
        self.assertTrue(calls[0][3])
        self.assertEqual(calls[0][4], 10)
        self.assertEqual(calls[-1], ("a@example.com", "a@example.com"))

    def test_hook_errors_are_sanitized_and_exit_zero(self):
        with tempfile.TemporaryDirectory() as td:
            config = Path(td) / "projects.json"
            log = Path(td) / "log"
            save_projects(config, [Project(r"d:\one", "One", "one@example.com", True)], None)
            event = {"hook_event_name": "Stop", "cwd": r"D:\one", "session_id": "abc"}
            def fail(*args): raise RuntimeError("sensitive credential or SMTP detail")
            self.assertEqual(main(io.StringIO(json.dumps(event)), config_path=config, log_path=log, now=lambda: NOW, credential_reader=lambda _: "secret", sender=fail), 0)
            self.assertIn("SEND_FAILED", log.read_text())
            self.assertNotIn("sensitive", log.read_text())


if __name__ == "__main__": unittest.main()
