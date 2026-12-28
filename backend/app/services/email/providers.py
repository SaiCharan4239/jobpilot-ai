"""Email delivery. Add a provider by writing a `send` function and listing it in PROVIDERS."""

import smtplib
import time
import uuid
from collections.abc import Callable
from email.message import EmailMessage
from pathlib import Path

import httpx

from app.core.config import get_settings


def _send_smtp(msg: EmailMessage) -> None:
    s = get_settings()
    assert s.smtp_host  # enforced by Settings
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as client:
        if s.smtp_starttls:
            client.starttls()
        if s.smtp_username and s.smtp_password:
            client.login(s.smtp_username, s.smtp_password.get_secret_value())
        client.send_message(msg)


def _send_resend(msg: EmailMessage) -> None:
    s = get_settings()
    assert s.resend_api_key  # enforced by Settings
    text = msg.get_body(("plain",))
    html = msg.get_body(("html",))
    response = httpx.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {s.resend_api_key.get_secret_value()}"},
        json={
            "from": msg["From"],
            "to": [msg["To"]],
            "subject": msg["Subject"],
            "text": text.get_content() if text else "",
            "html": html.get_content() if html else "",
        },
        timeout=15,
    )
    response.raise_for_status()


def _send_file(msg: EmailMessage) -> None:
    """Development only: write the message to disk instead of sending it."""
    folder = Path(get_settings().email_outbox_path)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{time.time_ns()}-{uuid.uuid4().hex[:6]}.eml").write_bytes(bytes(msg))


PROVIDERS: dict[str, Callable[[EmailMessage], None]] = {
    "smtp": _send_smtp,
    "resend": _send_resend,
    "file": _send_file,
}


def deliver(to: str, subject: str, text: str, html: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    PROVIDERS[s.email_provider](msg)
