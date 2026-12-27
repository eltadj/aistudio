"""Signed messages, as Standard Webhooks writes them (D-04): who sent them, and when. Pure."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from collections.abc import Mapping
from datetime import datetime

from pydantic import SecretStr

from studio_core.errors import BadSignature

PREFIX = "whsec_"


def _key(secret: str) -> bytes:
    """The decoded bytes after `whsec_`; any other secret is its own text."""
    if secret.startswith(PREFIX):
        try:
            return base64.b64decode(secret.removeprefix(PREFIX), validate=True)
        except binascii.Error:
            pass
    return secret.encode()


def signature(secret: SecretStr, message_id: str, timestamp: str, body: bytes) -> str:
    signed = f"{message_id}.{timestamp}.".encode() + body
    digest = hmac.new(_key(secret.get_secret_value()), signed, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def verify(
    headers: Mapping[str, str], body: bytes, secret: SecretStr, *, now: datetime, max_age_s: float
) -> str:
    """The id of a message this service signed, lately. Anything else is refused without saying
    what was wrong with it."""
    message_id = headers.get("webhook-id", "")
    timestamp = headers.get("webhook-timestamp", "")
    given = headers.get("webhook-signature", "").split()
    if not (message_id and timestamp.isascii() and timestamp.isdigit() and given):
        raise BadSignature("The message is not signed")
    if not _key(secret.get_secret_value()):  # `whsec_` pasted alone: anybody could sign with it
        raise BadSignature("The message is not signed")
    wanted = signature(secret, message_id, timestamp, body).encode()
    # Every signature is compared, in constant time: a key being replaced signs twice.
    if not any([hmac.compare_digest(wanted, one.encode()) for one in given]):
        raise BadSignature("The message is not signed")
    if abs(now.timestamp() - int(timestamp)) > max_age_s:
        raise BadSignature("The message is not signed")
    return message_id
