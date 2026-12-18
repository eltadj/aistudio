"""Cursor pagination (docs/plan.md, section 16): `cursor`, `limit` ≤ 200, `next_cursor`."""

from __future__ import annotations

import base64
import binascii
import json
from typing import Annotated, Any

from fastapi import Query
from pydantic import BaseModel

from studio_core.errors import InvalidInput

MAX_LIMIT = 200  # API contract (section 16)
DEFAULT_LIMIT = 50

LimitQuery = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Page size (≤ 200)")]
CursorQuery = Annotated[
    str | None, Query(description="Opaque cursor from the previous page's next_cursor")
]


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None


def encode_cursor(*values: Any) -> str:
    raw = json.dumps(list(values), default=str, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None, arity: int) -> list[Any] | None:
    if cursor is None:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise InvalidInput("malformed cursor") from exc
    if not isinstance(values, list) or len(values) != arity:
        raise InvalidInput("malformed cursor")
    return values
