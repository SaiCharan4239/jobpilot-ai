"""Email delivery. Add a provider by writing a `send` function and listing it in PROVIDERS."""

import logging
import smtplib
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings

log = logging.getLogger(__name__)
PASSED_ON = ("List-Unsubscribe", "List-Unsubscribe-Post", "Message-ID")


class EmailError(Exception):
    """`permanent`: trying again cannot help. `unclear`: the email may have been accepted."""

    def __init__(self, message: str, permanent: bool = False, unclear: bool = False) -> None:
        super().__init__(message)
        self.permanent, self.unclear = permanent, unclear


@dataclass(frozen=True)
class Sent:
    provider: str
    message_id: str | None


def _bodies(msg: EmailMessage) -> tuple[str, str]:
    text, html = msg.get_body(("plain",)), msg.get_body(("html",))
    return text.get_content() if text else "", html.get_content() if html else ""


def _extra(msg: EmailMessage) -> dict[str, str]:
    return {name: msg[name] for name in PASSED_ON if msg[name]}


def _post(url: str, key: str, body: dict, headers: dict[str, str]) -> httpx.Response:
    try:
        response = httpx.post(
            url, headers={"Authorization": f"Bearer {key}", **headers}, json=body, timeout=15
        )
    except httpx.ConnectError as exc:
        raise EmailError("The email service could not be reached.") from exc
    except httpx.HTTPError as exc:
        raise EmailError("The email service did not answer in time.", unclear=True) from exc
    if response.is_success:
        return response
    # 401 and 403 are wrong settings, which someone may correct before the next attempt.
    permanent = response.status_code in (400, 413, 422)
    raise EmailError(
        f"The email service answered with error {response.status_code}.",
        permanent=permanent,
        unclear=response.status_code >= 500,
    )


def _send_smtp(msg: EmailMessage, _key: str | None) -> str | None:
    s = get_settings()
    assert s.smtp_host  # enforced by Settings
    sending = False
    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as client:
            if s.smtp_starttls:
                client.starttls()
            if s.smtp_username and s.smtp_password:
                client.login(s.smtp_username, s.smtp_password.get_secret_value())
            sending = True
            client.send_message(msg)
            sending = False  # accepted; a failure while saying goodbye does not matter
    except smtplib.SMTPRecipientsRefused as exc:
        code = next(iter(exc.recipients.values()))[0]
        raise EmailError(f"The mail server refused the address ({code}).", code >= 500) from exc
    except smtplib.SMTPResponseException as exc:
        raise EmailError(
            f"The mail server answered with error {exc.smtp_code}.",
            permanent=sending and exc.smtp_code >= 500,
        ) from exc
    except (OSError, smtplib.SMTPException) as exc:
        if not sending:
            raise EmailError("The mail server could not be reached.") from exc
        raise EmailError("The connection to the mail server was lost.", unclear=True) from exc
    return None


def _send_resend(msg: EmailMessage, key: str | None) -> str | None:
    s = get_settings()
    assert s.resend_api_key  # enforced by Settings
    text, html = _bodies(msg)
    body = {
        "from": msg["From"],
        "to": [msg["To"]],
        "subject": msg["Subject"],
        "text": text,
        "html": html,
        "headers": _extra(msg),
    }
    if key:
        body["tags"] = [{"name": "delivery", "value": key}]
    response = _post(
        "https://api.resend.com/emails",
        s.resend_api_key.get_secret_value(),
        body,
        {"Idempotency-Key": key} if key else {},
    )
    return response.json().get("id")


def _send_sendgrid(msg: EmailMessage, _key: str | None) -> str | None:
    s = get_settings()
    assert s.sendgrid_api_key  # enforced by Settings
    name, address = parseaddr(msg["From"])
    text, html = _bodies(msg)
    response = _post(
        "https://api.sendgrid.com/v3/mail/send",
        s.sendgrid_api_key.get_secret_value(),
        {
            "personalizations": [{"to": [{"email": msg["To"]}]}],
            "from": {"email": address, "name": name},
            "subject": msg["Subject"],
            "content": [
                {"type": "text/plain", "value": text},
                {"type": "text/html", "value": html},
            ],
            "headers": _extra(msg),
            # Links go straight to the job, not through a tracking address.
            "tracking_settings": {"click_tracking": {"enable": False, "enable_text": False}},
        },
        {},
    )
    return response.headers.get("X-Message-Id")


def _send_ses(msg: EmailMessage, _key: str | None) -> str | None:
    # No retries by the library: the queue decides about those.
    config = Config(retries={"total_max_attempts": 1}, connect_timeout=10, read_timeout=15)
    client = boto3.client("sesv2", region_name=get_settings().ses_region, config=config)
    try:
        answer = client.send_email(
            FromEmailAddress=msg["From"],
            Destination={"ToAddresses": [msg["To"]]},
            Content={"Raw": {"Data": bytes(msg)}},
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        raise EmailError(
            f"Amazon SES answered with {code or 'an error'}.", code == "MessageRejected"
        ) from exc
    except BotoCoreError as exc:
        raise EmailError("Amazon SES could not be reached.", unclear=True) from exc
    return answer.get("MessageId")


def _send_file(msg: EmailMessage, _key: str | None) -> str | None:
    """Development only: write the message to disk instead of sending it."""
    folder = Path(get_settings().email_outbox_path)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{time.time_ns()}-{uuid.uuid4().hex[:6]}.eml").write_bytes(bytes(msg))
    return None


PROVIDERS: dict[str, Callable[[EmailMessage, str | None], str | None]] = {
    "smtp": _send_smtp,
    "resend": _send_resend,
    "sendgrid": _send_sendgrid,
    "ses": _send_ses,
    "file": _send_file,
}


def deliver(
    to: str,
    subject: str,
    text: str,
    html: str,
    headers: dict[str, str] | None = None,
    key: str | None = None,
) -> Sent:
    """`key` names this email, so that a provider that can will not send it twice."""
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.email_from
    msg["To"] = to
    msg["Subject"] = subject
    if key:
        domain = parseaddr(s.email_from)[1].rpartition("@")[2] or "localhost"
        msg["Message-ID"] = f"<{key}@{domain}>"
    for name, value in (headers or {}).items():
        msg[name] = value
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    try:
        return Sent(s.email_provider, PROVIDERS[s.email_provider](msg, key))
    except EmailError as exc:
        # Not when the email may have gone out after all: that would send it twice.
        if not s.email_smtp_fallback or s.email_provider == "smtp" or exc.unclear:
            raise
        log.warning("%s failed (%s). Using SMTP.", s.email_provider, exc)
        return Sent("smtp", _send_smtp(msg, key))
