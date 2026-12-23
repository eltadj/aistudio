"""Structured JSON logs (structlog), correlated by episode_id / unit_id / take_id.

    configure_logging("INFO", secrets=settings.secret_values())
    with log_context(episode_id=str(episode.id)):
        log.info("take.submitted", take_id=str(take.id))

Secrets never reach the output: values of sensitive keys are masked, and every known
secret value (from settings) is masked wherever it appears in a string.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterable, Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from typing import Any

import structlog
from structlog.typing import EventDict, WrappedLogger

REDACTED = "[REDACTED]"
_SENSITIVE_KEY = re.compile(
    r"(api[_-]?key|secret|password|passwd|token|authorization|cookie|dsn|credential)", re.I
)


def _is_count(key: str, value: Any) -> bool:
    """`input_tokens=1200` is what a call used, not a credential (ST-24)."""
    return key.lower().endswith("tokens") and isinstance(value, int | float)


class SecretRedactor:
    """structlog processor masking sensitive keys and known secret values."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._secrets: list[str] = []
        self.set_secrets(secrets)

    def set_secrets(self, secrets: Iterable[str]) -> None:
        # Longest first so that a secret containing another one is masked whole.
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def _clean(self, value: Any, key: str | None = None) -> Any:
        if key is not None and _SENSITIVE_KEY.search(key) and not _is_count(key, value):
            return REDACTED
        if isinstance(value, str):
            for secret in self._secrets:
                if secret in value:
                    value = value.replace(secret, REDACTED)
            return value
        if isinstance(value, Mapping):
            return {k: self._clean(v, str(k)) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return type(value)(self._clean(v) for v in value)
        return value

    def __call__(self, _logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
        return {k: self._clean(v, k if k != "event" else None) for k, v in event_dict.items()}


_redactor = SecretRedactor()


def redact(value: Any) -> Any:
    """The same value without the known secrets nor what sensitive keys hold."""
    return _redactor._clean(value)


def configure_logging(
    level: str = "INFO", *, json: bool = True, secrets: Iterable[str] = (), stream: Any = None
) -> None:
    """Configure structlog and route the standard library's logging through it."""
    _redactor.set_secrets(secrets)
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        _redactor,
    ]
    renderer: Any = (
        structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
    )
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    for noisy in ("uvicorn.access", "botocore", "urllib3", "httpx"):
        logging.getLogger(noisy).setLevel(max(logging.WARNING, root.level))


def get_logger(name: str | None = None, **initial: Any) -> structlog.stdlib.BoundLogger:
    logger: structlog.stdlib.BoundLogger = structlog.stdlib.get_logger(name)
    return logger.bind(**initial) if initial else logger


@contextmanager
def log_context(**ids: Any) -> Iterator[None]:
    """Bind correlation ids (episode_id, unit_id, take_id…) for the enclosed code."""
    clean = {k: str(v) for k, v in ids.items() if v is not None}
    tokens = structlog.contextvars.bind_contextvars(**clean)
    try:
        yield
    finally:
        structlog.contextvars.reset_contextvars(**tokens)


def bound_context() -> MutableMapping[str, Any]:
    return structlog.contextvars.get_contextvars()
