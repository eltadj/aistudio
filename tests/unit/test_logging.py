from __future__ import annotations

import io
import json
import logging

from studio_core.logging import REDACTED, configure_logging, get_logger, log_context


def _lines(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


def test_json_logs_with_bound_ids_and_redaction() -> None:
    stream = io.StringIO()
    configure_logging("INFO", secrets=["sk-very-secret-value"], stream=stream)
    log = get_logger("test")
    with log_context(episode_id="ep-1", take_id=None):
        log.info(
            "take.submitted",
            take_id="t-9",
            api_key="abc",
            request={"headers": {"Authorization": "Bearer xyz"}, "prompt": "hello"},
            note="used sk-very-secret-value here",
        )
    log.info("after")
    first, second = _lines(stream)
    assert first["event"] == "take.submitted"
    assert first["episode_id"] == "ep-1"
    assert first["take_id"] == "t-9"
    assert first["level"] == "info"
    assert "timestamp" in first
    assert first["api_key"] == REDACTED
    assert first["request"] == {"headers": {"Authorization": REDACTED}, "prompt": "hello"}
    assert first["note"] == f"used {REDACTED} here"
    assert "episode_id" not in second  # context is unbound on exit


def test_token_counts_are_readable_and_tokens_are_not() -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)
    get_logger("t").info(
        "llm.answered", input_tokens=1200, output_tokens=80, token="abc", tokens="x"
    )
    (line,) = _lines(stream)
    assert (line["input_tokens"], line["output_tokens"]) == (1200, 80)
    assert (line["token"], line["tokens"]) == (REDACTED, REDACTED)


def test_stdlib_logging_is_rendered_as_json() -> None:
    stream = io.StringIO()
    configure_logging("INFO", secrets=["pw-123456"], stream=stream)
    logging.getLogger("sqlalchemy.engine").warning("connect failed with pw-123456")
    (line,) = _lines(stream)
    assert line["logger"] == "sqlalchemy.engine"
    assert line["event"] == f"connect failed with {REDACTED}"
