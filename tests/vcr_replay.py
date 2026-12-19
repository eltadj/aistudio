"""Replay-only vcrpy for provider adapters: hand-written cassettes, never recorded.

record_mode="none": a request with no matching interaction fails the test, so no request can
reach a paid API. Requests are matched on method and path, and what the adapter actually sent
is captured (headers included: the keys used in tests are fakes and nothing is ever written).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import vcr

CASSETTES = Path(__file__).parent / "cassettes"


class Recorder:
    """vcrpy configured to replay only, capturing the live requests.

    vcrpy also passes the cassette's own requests through the hook when it loads a file;
    those have no headers, live ones carry the client's user agent. A live request can be
    captured more than once (vcrpy calls the hook when matching and when playing)."""

    def __init__(self, folder: str) -> None:
        self.sent: list[Any] = []
        self.vcr = vcr.VCR(
            cassette_library_dir=str(CASSETTES / folder),
            record_mode="none",
            match_on=["method", "path"],
            before_record_request=self._capture,
        )

    def _capture(self, request: Any) -> Any:
        if request.headers:  # a live request, not one loaded from the cassette
            self.sent.append(request)
        return request

    def cassette(self, name: str) -> Any:
        return self.vcr.use_cassette(f"{name}.yaml", allow_playback_repeats=False)


def header(request: Any, name: str) -> str | None:
    """A captured request's header, whatever its case."""
    for key, value in request.headers.items():
        if key.lower() == name.lower():
            return str(value)
    return None
