"""Verified Alibaba enterprise-mail SMTP transport."""

from email.headerregistry import Address
from email.message import EmailMessage
import smtplib
import ssl
from typing import Callable

if __package__:
    from .event import Notice
else:
    from event import Notice

SMTP_HOST = "smtp.mxhichina.com"
SMTP_PORT = 465
SMTP_TIMEOUT = 10


def is_single_address(value: object) -> bool:
    if not isinstance(value, str) or not value or any(c.isspace() for c in value):
        return False
    try:
        parsed = Address(addr_spec=value)
    except ValueError:
        return False
    return bool(parsed.username and parsed.domain and parsed.addr_spec == value)


def send_notice(notice: Notice, address: str, password: str, *, smtp_factory: Callable = smtplib.SMTP_SSL) -> None:
    if not is_single_address(address):
        raise ValueError("A single email address is required")
    message = EmailMessage()
    message["From"] = address
    message["To"] = address
    message["Subject"] = notice.subject
    message.set_content(notice.body)
    with smtp_factory(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(), timeout=SMTP_TIMEOUT) as smtp:
        smtp.login(address, password)
        smtp.send_message(message)
