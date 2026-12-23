"""HTTP plumbing shared by the provider adapters (docs/plan.md, section 10): errors normalised
to the provider error codes, downloads streamed through a temporary file, outputs written
under the request's hash."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from studio_core.errors import ProviderError, StudioError
from studio_core.providers.base import (
    ErrorCode,
    ModelCapabilities,
    ProviderRequest,
    code_from_http,
    provider_exception,
)
from studio_core.providers.pricing import PriceBook


def image_extension(head: bytes) -> str:
    """File extension of image bytes (PNG, JPEG or WebP), from their signature."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    raise ProviderError("the provider returned something that is not a PNG, JPEG or WebP image")


def _head(path: Path, size: int = 12) -> bytes:
    with path.open("rb") as file:
        return file.read(size)


def output_stem(req: ProviderRequest, index: int) -> str:
    """Name of the `index`-th output of a request (as the fakes name theirs)."""
    return f"{req.request_hash[:16]}-{index + 1:02d}"


ErrorInfo = tuple[str | None, str | None, bool | None]  # provider code, message, retryable


class HttpBackend:
    """HTTP plumbing of a job-based adapter. Subclasses name their error codes (`codes`)
    and say how to read an error body (`error_info`)."""

    backend_id: str
    caps: ModelCapabilities
    codes: Mapping[str, ErrorCode] = {}

    def __init__(
        self,
        client: httpx.AsyncClient | None,
        timeout_s: float,
        prices: PriceBook | None = None,
    ) -> None:
        self._client = client or httpx.AsyncClient(timeout=timeout_s)
        self.prices = prices

    def estimate_units(self, quantity: float, *, with_video: bool = False) -> float:
        """The estimate of a call billed per second, image or character (`quantity` as
        counted: seconds, images, characters), from the price book (config/pricing.yaml), or
        the catalogue's per-unit cost when the adapter was built without one."""
        if self.prices is not None and self.backend_id in self.prices:
            quote = self.prices.quote_units(self.backend_id, quantity, with_video=with_video)
            return float(quote.usd)
        per = self.caps.cost.usd_per_unit
        if with_video and self.caps.cost_usd_per_s_with_video is not None:
            per = self.caps.cost_usd_per_s_with_video
        billed = quantity / 1000 if self.caps.cost.unit == "1k_chars" else quantity
        return round(per * billed, 4)

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def error_info(payload: Any) -> ErrorInfo:
        raise NotImplementedError

    def http_error(self, response: httpx.Response, what: str) -> StudioError:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        code_name, message, retryable = self.error_info(payload)
        code = self.codes.get(code_name or "", code_from_http(response.status_code))
        if retryable is None:
            retryable = response.status_code >= 500
        detail = f"{self.backend_id}: {what} -> {response.status_code}"
        # The provider's own code is stable, its sentence is not: `explain` reads both.
        if reason := ": ".join(part for part in (code_name, message) if part):
            detail += f": {reason}"
        extra: dict[str, Any] = {"http_status": response.status_code}
        if retry_after := response.headers.get("retry-after"):
            extra["retry_after"] = retry_after
        return provider_exception(code, detail, retryable=retryable, **extra)

    async def send(
        self, method: str, url: str, headers: Mapping[str, str], **kwargs: Any
    ) -> httpx.Response:
        what = f"{method} {httpx.URL(url).path}"
        try:
            response = await self._client.request(method, url, headers=dict(headers), **kwargs)
        except httpx.TimeoutException as exc:
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.backend_id}: {what} timed out"
            ) from exc
        except httpx.TransportError as exc:
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.backend_id}: {what} failed: {exc}"
            ) from exc
        if response.status_code >= 400:
            raise self.http_error(response, what)
        return response

    async def stream_to(self, url: str, dest: Path, headers: Mapping[str, str]) -> Path:
        """Stream `url` to `dest` through a temporary file, so a cut download leaves
        nothing behind."""
        what = f"GET {httpx.URL(url).path}"
        tmp = dest.with_name(f".{dest.name}.part")
        await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
        try:
            async with self._client.stream(
                "GET", url, headers=dict(headers), follow_redirects=True
            ) as response:
                if response.status_code >= 400:
                    await response.aread()
                    raise self.http_error(response, what)
                size = 0
                with tmp.open("wb") as out:
                    async for chunk in response.aiter_bytes():
                        out.write(chunk)
                        size += len(chunk)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            await asyncio.to_thread(tmp.unlink, missing_ok=True)
            raise provider_exception(
                ErrorCode.OVERLOADED, f"{self.backend_id}: download failed: {exc}"
            ) from exc
        except BaseException:
            await asyncio.to_thread(tmp.unlink, missing_ok=True)
            raise
        if size == 0:
            await asyncio.to_thread(tmp.unlink, missing_ok=True)
            raise ProviderError(f"{self.backend_id}: empty download from {what}")
        await asyncio.to_thread(tmp.replace, dest)
        return dest

    async def save_file(self, data: bytes, path: Path) -> Path:
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)
        return path

    async def save_image(self, data: bytes, dest_dir: Path, stem: str) -> Path:
        """Write returned image bytes as `stem` + their real extension."""
        if not data:
            raise ProviderError(f"{self.backend_id}: empty image")
        return await self.save_file(data, dest_dir / f"{stem}{image_extension(data[:12])}")

    async def save_audio(self, wav: bytes, dest_dir: Path, stem: str) -> Path:
        """Write a WAV output as `stem`.wav."""
        if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            raise ProviderError(f"{self.backend_id}: not a WAV file")
        return await self.save_file(wav, dest_dir / f"{stem}.wav")

    async def fetch_image(self, url: str, dest_dir: Path, stem: str) -> Path:
        """Stream an output URL (a CDN: no provider key sent) to `stem` + its extension."""
        raw = await self.stream_to(url, dest_dir / f"{stem}.download", {})
        try:
            ext = image_extension(await asyncio.to_thread(_head, raw))
        except ProviderError:
            await asyncio.to_thread(raw.unlink, missing_ok=True)
            raise
        path = raw.with_suffix(ext)
        await asyncio.to_thread(raw.replace, path)
        return path
