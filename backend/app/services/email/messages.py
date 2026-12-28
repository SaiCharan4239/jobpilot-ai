"""Account emails. These run after the response is sent, so failures are logged, not raised."""

import logging
from html import escape

from app.core.config import get_settings
from app.services.email.providers import deliver

log = logging.getLogger(__name__)


def _send(to: str, subject: str, body: str, button: str, url: str, footer: str) -> None:
    app = get_settings().app_name
    text = f"{body}\n\n{button}: {url}\n\n{footer}\n\n{app}"
    html = f"""<!doctype html><html><body style="margin:0;background:#eef2f3;padding:32px 16px;
font-family:Helvetica,Arial,sans-serif;color:#14242b">
<table role="presentation" align="center" width="100%" style="max-width:520px;background:#fff;
border-radius:8px"><tr><td style="padding:32px">
<p style="margin:0 0 20px;font-weight:bold;color:#0d5f63">{escape(app)}</p>
<h1 style="margin:0 0 12px;font-size:21px">{escape(subject)}</h1>
<p style="margin:0 0 24px;line-height:1.55">{escape(body)}</p>
<p style="margin:0 0 24px"><a href="{escape(url)}" style="background:#0d5f63;color:#fff;
padding:12px 18px;border-radius:6px;text-decoration:none;display:inline-block">
{escape(button)}</a></p>
<p style="margin:0;font-size:13px;color:#53666e;line-height:1.5">{escape(footer)}</p>
</td></tr></table></body></html>"""
    try:
        deliver(to, subject, text, html)
    except Exception:
        log.exception("Could not send the email with subject %r", subject)


def send_verification(to: str, token: str) -> None:
    s = get_settings()
    _send(
        to,
        "Confirm your email address",
        "Open the link and enter your password to finish creating your account.",
        "Confirm email",
        f"{s.frontend_url}/verify?token={token}",
        f"The link works for {s.email_verification_ttl_hours} hours. "
        "If you did not sign up, ignore this email.",
    )


def send_account_exists(to: str) -> None:
    s = get_settings()
    _send(
        to,
        "You already have an account",
        "Someone tried to sign up with this address, which already has an account. "
        "You can log in, or reset your password if you forgot it.",
        "Log in",
        f"{s.frontend_url}/login",
        "If this was not you, no action is needed.",
    )


def send_password_reset(to: str, token: str) -> None:
    s = get_settings()
    _send(
        to,
        "Reset your password",
        "Open the link to choose a new password. Doing so logs you out everywhere.",
        "Choose a new password",
        f"{s.frontend_url}/reset-password?token={token}",
        f"The link works for {s.password_reset_ttl_minutes} minutes. "
        "If you did not ask for this, ignore this email and your password stays the same.",
    )
