"""What nobody expected goes to Sentry when SENTRY_DSN is set; without it, only to the logs.

    watch_crashes(settings, "worker")
    ...
    except Exception as exc:
        report_crash(exc)
        raise

Sentry is another company's server: it gets the error, where it happened in the code and the
release, and nothing else. No request, no user, no variable, no breadcrumb, no secret.
"""

from __future__ import annotations

from typing import Any

import sentry_sdk

from studio_core.logging import redact
from studio_core.settings import Settings

SENT = ("event_id", "timestamp", "platform", "level", "release", "environment", "exception", "tags")
FRAME = ("filename", "module", "function", "lineno", "in_app")


def _bare(event: Any, _hint: Any) -> Any:
    kept = {key: event[key] for key in SENT if key in event}
    kept["exception"] = {
        "values": [_bare_error(e) for e in event.get("exception", {}).get("values", [])]
    }
    return redact(kept)


def _bare_error(error: dict[str, Any]) -> dict[str, Any]:
    # A database error quotes the row it could not write: a prompt, an address.
    said = str(error.get("value") or "").split("[parameters:")[0].strip()
    frames = (error.get("stacktrace") or {}).get("frames") or []
    return {
        "type": error.get("type"),
        "module": error.get("module"),
        "value": said[:500],
        "stacktrace": {"frames": [{k: f[k] for k in FRAME if k in f} for f in frames]},
    }


def watch_crashes(settings: Settings, service: str, *, transport: Any = None) -> bool:
    """Returns whether errors are sent. `transport` is for the tests."""
    if settings.sentry_dsn is None:
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn.get_secret_value(),
        environment=settings.studio_env,
        release=settings.studio_release,
        transport=transport,
        default_integrations=False,
        auto_enabling_integrations=False,
        max_breadcrumbs=0,
        before_send=_bare,
    )
    sentry_sdk.set_tag("service", service)
    return True


def report_crash(error: BaseException) -> None:
    """Does nothing until `watch_crashes` was asked to send."""
    sentry_sdk.capture_exception(error)
