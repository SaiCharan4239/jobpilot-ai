"""Delivery reports from Resend, signed as described by Svix."""

import base64
import hashlib
import hmac
import json
import time
import uuid

from app.core.config import get_settings
from app.core.errors import ApiError

TOLERANCE_SECONDS = 300
EVENTS = {
    "email.delivered": "delivered",
    "email.bounced": "bounced",
    "email.suppressed": "bounced",
    "email.complained": "complained",
    "email.failed": "failed",
}


def _verify(body: bytes, message_id: str, timestamp: str, signatures: str) -> None:
    secret = get_settings().resend_webhook_secret
    if secret is None:
        raise ApiError(404, "not_found", "Not found.")
    refused = ApiError(401, "bad_signature", "The signature is not valid.")
    if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > TOLERANCE_SECONDS:
        raise refused
    key = base64.b64decode(secret.get_secret_value().removeprefix("whsec_"))
    signed = f"{message_id}.{timestamp}.".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    given = [s.removeprefix("v1,") for s in signatures.split() if s.startswith("v1,")]
    if not any(hmac.compare_digest(expected.encode(), g.encode()) for g in given):
        raise refused


def read(
    body: bytes, message_id: str, timestamp: str, signatures: str
) -> tuple[uuid.UUID | None, str, str] | None:
    """Our id, the provider's id and the event; nothing for events that do not matter."""
    _verify(body, message_id, timestamp, signatures)
    try:
        message = json.loads(body)
        kind, data = message["type"], message["data"]
        provider_id = str(data["email_id"])
        tags = data.get("tags") or {}
        if isinstance(tags, list):
            tags = {t["name"]: t["value"] for t in tags}
        own = uuid.UUID(tags["delivery"]) if "delivery" in tags else None
        event = EVENTS.get(kind)
        # A full mailbox and the like: the provider goes on trying, or it is over for this one.
        if kind == "email.bounced" and (data.get("bounce") or {}).get("type") != "Permanent":
            event = "failed"
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ApiError(400, "bad_event", "This event could not be read.") from exc
    return (own, provider_id, event) if event else None
