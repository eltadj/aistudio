"""Provider contract (docs/plan.md, section 10; revision 2, ADR 0004).

Every generator is an adapter behind the same interface: the rest of the code never sees a
URL, a request format or a provider field name. Adapters build from a `GenerationSpec`:
`build(spec, refs)` is pure (snapshot-tested) and checks the spec against the model's
capabilities; only `submit`, `poll`, `download` and `run` touch the network, and only
BudgetGuard calls them.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from studio_core.errors import (
    ContentPolicyViolation,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
    StudioError,
)
from studio_core.ir.base import EntityRef
from studio_core.ir.generation import Aspect, ReferenceItem, RefRole
from studio_core.ir.lab import OPERATORS, GenerationSpec, Region
from studio_core.providers.params import PARAM_NAMES, ParamSpec


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------- jobs
class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ErrorCode(StrEnum):
    """Normalised provider error codes, whatever the provider calls them."""

    CONTENT_POLICY = "content_policy"
    OVERLOADED = "overloaded"
    INVALID = "invalid"
    RATE_LIMITED = "rate_limited"
    UNKNOWN = "unknown"


class JobHandle(_Frozen):
    backend_id: str
    provider_job_id: str
    submitted_at: datetime


class ProviderBilling(_Frozen):
    """What the provider said about a call's cost (ST-12): its id of the request (fal's
    `request_id`, for the billing events), the amount it reported, if any, and the usage it
    counted (tokens of Nano Banana 3)."""

    request_id: str | None = None
    usd: float | None = Field(default=None, ge=0)
    usage: dict[str, Any] = Field(default_factory=dict)


@runtime_checkable
class ReportsBilling(Protocol):
    """A synchronous back end that keeps what the provider said about the calls it ran,
    until the caller takes it (same process, right after `run`)."""

    def pop_billing(self, request_hash: str) -> ProviderBilling | None: ...


class JobStatus(_Frozen):
    state: JobState
    error_code: ErrorCode | None = None
    error_message: str | None = None
    retryable: bool = False
    raw: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _failure_has_code(self) -> JobStatus:
        if self.state is JobState.FAILED and self.error_code is None:
            raise ValueError("a failed job needs an error_code")
        if self.state is not JobState.FAILED and self.error_code is not None:
            raise ValueError("only a failed job carries an error_code")
        return self

    @property
    def done(self) -> bool:
        return self.state in (JobState.COMPLETED, JobState.FAILED)

    def raise_for_failure(self) -> None:
        """Raise the domain exception matching a failed job; no-op otherwise."""
        if self.state is JobState.FAILED:
            assert self.error_code is not None
            raise provider_exception(
                self.error_code,
                self.error_message or f"provider job failed ({self.error_code})",
                retryable=self.retryable,
            )


# ---------------------------------------------------------------- requests
def canonical_json(body: Mapping[str, Any]) -> str:
    """JSON with sorted keys and no whitespace: the input of `request_hash`."""
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_hash(body: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


class ProviderRequest(_Frozen):
    """The exact request sent to a provider; stored in `generations.request` before submit."""

    backend_id: str
    body: dict[str, Any]
    estimated_cost_usd: float = Field(ge=0)
    request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def of(
        cls, backend_id: str, body: dict[str, Any], estimated_cost_usd: float
    ) -> ProviderRequest:
        return cls(
            backend_id=backend_id,
            body=body,
            estimated_cost_usd=estimated_cost_usd,
            request_hash=request_hash(body),
        )

    @model_validator(mode="after")
    def _hash_matches(self) -> ProviderRequest:
        if self.request_hash != request_hash(self.body):
            raise ValueError("request_hash is not the sha256 of the canonical body")
        return self


# ---------------------------------------------------------------- capabilities
class DurationRange(_Frozen):
    min: int = Field(ge=1)
    max: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> DurationRange:
        if self.min > self.max:
            raise ValueError("duration_s.min is greater than duration_s.max")
        return self

    def __contains__(self, seconds: object) -> bool:
        return isinstance(seconds, int | float) and self.min <= seconds <= self.max


class Supports(_Frozen):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    edit: bool = False
    continue_: bool = Field(default=False, alias="continue")
    first_frame_param: bool = False  # an image alone is the first frame, a field of its own
    last_frame: bool = False  # and a second one the last
    seed: bool = False
    audio_out: bool = False
    variations: bool = False
    mask_edit: bool = False  # a Region mask is sent as such; otherwise textual fallback
    upscale: bool = False
    voice_design: bool = False
    tts: bool = False  # speaks a line with a voice (a voice-design entry may not)
    # A new video takes reference videos (motion). `max_ref_videos` alone also counts the ones
    # an edit takes with its source: some routes accept them there only (ADR 0011).
    reference_videos: bool = False
    voice_clip: bool = False  # tts: the voice is an audio reference, not an id (ADR 0010)


class ImageSizeRules(_Frozen):
    """Output size constraints of an image model (sides multiple of `multiple`)."""

    multiple: int = Field(default=1, ge=1)
    min_pixels: int = Field(default=1, ge=1)
    max_pixels: int = Field(ge=1)

    def check(self, width: int, height: int) -> str | None:
        """Why `width`x`height` is refused, or None when it is allowed."""
        if width % self.multiple or height % self.multiple:
            return f"{width}x{height}: sides must be multiples of {self.multiple}"
        if not self.min_pixels <= width * height <= self.max_pixels:
            return (
                f"{width}x{height}: {width * height} pixels, "
                f"allowed {self.min_pixels}-{self.max_pixels}"
            )
        return None


BackendKind = Literal["video", "image", "voice"]
# Catalogue order of the operators (GET /capabilities).
OPERATOR_ORDER = ("generate", "edit", "continue", "variation", "upscale", "tts", "voice_design")
FAKE_ADAPTERS = "studio_core.providers.fake:"


class CostFormula(_Frozen):
    """How a model is billed: `usd_per_unit` per second, image or 1,000 characters."""

    unit: Literal["second", "image", "1k_chars"]
    usd_per_unit: float


# Output resolutions and reasoning levels of the image models framed by ratio (ST-13).
IMAGE_RESOLUTIONS = ("1K", "2K", "4K", "8K")
THINKING_LEVELS = ("minimal", "low", "medium", "high")
IMAGE_QUALITIES = ("low", "medium", "high", "xhigh", "max")
# Those of the video models that offer several, and how much one may rewrite the prompt (ADR 0024).
VIDEO_RESOLUTIONS = ("480p", "720p", "768p", "1080p", "2k", "4k")
ENHANCEMENTS = ("disabled", "turbo", "quality", "ultraquality")


class ModelCapabilities(_Frozen):
    """One entry of config/capabilities.yaml, `extends` already resolved."""

    backend_id: str
    kind: BackendKind
    adapter: str = Field(pattern=r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")  # "package.module:Class"
    model: str | None = None
    label: str | None = None  # the name people see in the model picker (ST-13)
    about: str | None = None  # what it is good at, in a few words beside its name (ST-34)
    max_ref_images: int = Field(default=0, ge=0)
    max_ref_videos: int = Field(default=0, ge=0)
    max_ref_audios: int = Field(default=0, ge=0)
    max_ref_audio_bytes: int | None = Field(default=None, gt=0)
    max_ref_seconds: float | None = Field(default=None, gt=0)  # of video, and of sound, in all
    # A clip to change whose shape is this close to one of the model's frames is cut to it before
    # it is sent: another model's frames are a hair wider (ADR 0024). None: it must be exact.
    input_gap: float | None = Field(default=None, gt=0, le=0.1)
    duration_s: DurationRange | None = None
    ratios: list[Aspect] = Field(default_factory=list)
    resolution: str | None = None
    fps: int | None = Field(default=None, gt=0)
    supports: Supports = Supports()
    image_sizes: ImageSizeRules | None = None
    max_outputs: int = Field(default=1, ge=1)
    cost_usd_per_s: float | None = Field(default=None, ge=0)
    # Some models bill the seconds they receive too, at another rate (ADR 0017).
    cost_usd_per_s_with_video: float | None = Field(default=None, ge=0)
    # A price that follows the resolution (`Rate.video`): a second alone, and from references.
    cost_usd_per_s_at: dict[str, tuple[float, float]] = Field(default_factory=dict)
    cost_usd_per_image: float | None = Field(default=None, ge=0)
    cost_usd_per_1k_chars: float | None = Field(default=None, ge=0)
    output_retention_days: int | None = Field(default=None, gt=0)
    concurrency: int = Field(default=1, ge=1)
    prompt_dialect: str | None = None
    poll_interval_s: float = Field(default=15, gt=0)
    timeout_s: float = Field(default=600, gt=0)
    # Revision 2 (M3-11): what the Lab's model picker offers, and the environment variable
    # that makes a real back end available (fakes need none).
    params: dict[str, ParamSpec] = Field(default_factory=dict)
    # A tts model's ready-made voices: a library of config/voices.yaml (ADR 0010).
    voices: str | None = None
    secret: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]*$")

    @model_validator(mode="after")
    def _complete_for_kind(self) -> ModelCapabilities:
        missing: list[str] = []
        if self.kind == "video":
            missing += [f for f in ("duration_s", "cost_usd_per_s") if getattr(self, f) is None]
        elif self.kind == "image":
            # A model sized in pixels has `image_sizes`; one framed by ratio has `ratios`.
            if self.image_sizes is None and not self.ratios:
                missing.append("image_sizes or ratios")
            if self.cost_usd_per_image is None:
                missing.append("cost_usd_per_image")
        elif self.cost_usd_per_1k_chars is None:
            missing.append("cost_usd_per_1k_chars")
        if missing:
            raise ValueError(f"a {self.kind} model needs {', '.join(missing)}")
        if not self.is_fake and self.secret is None:
            raise ValueError("a real back end names its secret (environment variable)")
        if (self.voices or self.supports.voice_clip) and not self.supports.tts:
            raise ValueError("voices and voice_clip are for a model that speaks (supports.tts)")
        if self.supports.voice_clip and self.max_ref_audios < 1:
            raise ValueError("voice_clip needs max_ref_audios: the clip is a reference")
        self._check_params()
        return self

    def _check_params(self) -> None:
        """Every parameter is one the spec knows, within what the model can do."""
        unknown = sorted(set(self.params) - PARAM_NAMES[self.kind])
        if unknown:
            raise ValueError(f"params: {', '.join(unknown)}: unknown parameter")
        for name, spec in self.params.items():
            bad = [op for op in spec.operators or [] if op not in self.operators]
            if bad:
                raise ValueError(f"params.{name}: operator {', '.join(bad)} not supported")
            if why := self._param_out_of_reach(name, spec):
                raise ValueError(f"params.{name}: {why}")

    def _param_out_of_reach(self, name: str, spec: ParamSpec) -> str | None:
        def within(low: int, high: int) -> str | None:
            if spec.type != "int":
                return "must be an int"
            if spec.min is None or spec.max is None or spec.min < low or spec.max > high:
                return f"bounds must lie within {low}-{high}"
            return None

        match name:
            case "n_outputs":
                return within(1, self.max_outputs)
            case "duration":
                assert self.duration_s is not None  # a video model has one
                return within(self.duration_s.min, self.duration_s.max)
            case "ratio":
                extra = set(spec.values or []) - set(self.ratios)
                if spec.type != "enum" or extra:
                    return f"values must be among the model's ratios {self.ratios}"
            case "size":
                if self.image_sizes is None:
                    return "the model is framed by ratio, not by size"
                if spec.type != "enum":
                    return "must be an enum of WIDTHxHEIGHT sizes"
                for value in spec.values or []:
                    width, _, height = value.partition("x")
                    if not (width.isdigit() and height.isdigit()):
                        return f"{value} is not WIDTHxHEIGHT"
                    if why := self.image_sizes.check(int(width), int(height)):
                        return why
            case "resolution":
                known = VIDEO_RESOLUTIONS if self.kind == "video" else IMAGE_RESOLUTIONS
                if spec.type != "enum" or set(spec.values or []) - set(known):
                    return f"must be an enum among {', '.join(known)}"
                if self.cost_usd_per_s_at and set(spec.values or []) - set(self.cost_usd_per_s_at):
                    return "a resolution has no price"
            case "enhancement":
                if spec.type != "enum" or set(spec.values or []) - set(ENHANCEMENTS):
                    return f"must be an enum among {', '.join(ENHANCEMENTS)}"
            case "thinking":
                if spec.type != "enum" or set(spec.values or []) - set(THINKING_LEVELS):
                    return f"must be an enum among {', '.join(THINKING_LEVELS)}"
            case "quality":
                if spec.type != "enum" or set(spec.values or []) - set(IMAGE_QUALITIES):
                    return f"must be an enum among {', '.join(IMAGE_QUALITIES)}"
            case "seed":
                if not self.supports.seed:
                    return "the model takes no seed"
                if spec.type != "int":
                    return "must be an int"
        return None

    @property
    def is_fake(self) -> bool:
        return self.adapter.startswith(FAKE_ADAPTERS)

    @property
    def media(self) -> str:
        return _MEDIA_OF_KIND[self.kind]

    @property
    def operators(self) -> list[str]:
        """What the model can do, in catalogue order."""
        allowed = OPERATORS[self.media]
        return [op for op in OPERATOR_ORDER if op in allowed and _operator_supported(self, op)]

    @property
    def cost(self) -> CostFormula:
        if self.kind == "video":
            return CostFormula(unit="second", usd_per_unit=self.cost_usd_per_s or 0.0)
        if self.kind == "image":
            return CostFormula(unit="image", usd_per_unit=self.cost_usd_per_image or 0.0)
        return CostFormula(unit="1k_chars", usd_per_unit=self.cost_usd_per_1k_chars or 0.0)

    def video_cost(self, duration_s: float) -> float:
        if self.cost_usd_per_s is None:
            raise ProviderError(f"{self.backend_id} has no per-second price")
        return round(self.cost_usd_per_s * duration_s, 4)

    def image_cost(self, n: int) -> float:
        if self.cost_usd_per_image is None:
            raise ProviderError(f"{self.backend_id} has no per-image price")
        return round(self.cost_usd_per_image * n, 4)

    def voice_cost(self, chars: int) -> float:
        if self.cost_usd_per_1k_chars is None:
            raise ProviderError(f"{self.backend_id} has no per-character price")
        return round(self.cost_usd_per_1k_chars * chars / 1000, 4)


# ---------------------------------------------------------------- resolved references
_TAG_PREFIX = {"image": "Image", "video": "Video", "audio": "Audio"}


class ResolvedReference(_Frozen):
    """A ReferenceItem plus where the provider can fetch it (presigned or data URL)."""

    item: ReferenceItem
    url: str = Field(min_length=1)
    duration_s: float | None = Field(default=None, gt=0)  # a video or a sound, when probed


class ResolvedVideo(_Frozen):
    """A video passed to a provider: the source of an edit or the clip to continue."""

    media: Literal["video"] = "video"
    asset_id: UUID
    sha256: str
    url: str = Field(min_length=1)
    duration_s: float = Field(gt=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: float = Field(gt=0)


class ResolvedImage(_Frozen):
    """An image passed to a provider: the source of an edit or a variation, or a mask."""

    media: Literal["image"] = "image"
    asset_id: UUID
    sha256: str
    url: str = Field(min_length=1)
    width: int = Field(gt=0)
    height: int = Field(gt=0)


ResolvedSource = Annotated[ResolvedVideo | ResolvedImage, Field(discriminator="media")]


class ResolvedReferences(_Frozen):
    """What a spec points at, with URLs the provider can fetch (presigned or data URLs).

    `items` are the spec's references, same order. Tags are numbered per media, in array
    order: the first image is @Image1, the first video @Video1, the first audio @Audio1.
    `source` is the spec's `source_asset_id` resolved, `mask` its region mask."""

    items: list[ResolvedReference] = Field(default_factory=list)
    source: ResolvedSource | None = None
    mask: ResolvedImage | None = None

    def of_media(self, media: Literal["image", "video", "audio"]) -> list[ResolvedReference]:
        return [r for r in self.items if r.item.media == media]

    def tag(self, ref: ResolvedReference) -> str:
        same = self.of_media(ref.item.media)
        return f"@{_TAG_PREFIX[ref.item.media]}{same.index(ref) + 1}"

    def tags(self) -> list[str]:
        return [self.tag(r) for r in self.items]

    def _where(self, *, entity: EntityRef | None = None, role: RefRole | None = None) -> str:
        found = [
            self.tag(r)
            for r in self.items
            if r.item.media != "audio"
            and (entity is None or r.item.entity == entity)
            and (role is None or r.item.role == role)
        ]
        return " ".join(found)

    def tags_for(self, entity: EntityRef) -> str:
        """Image and video tags showing `entity` ("@Image1 @Image3"), empty if none."""
        return self._where(entity=entity)

    def tags_for_role(self, role: RefRole | str) -> str:
        return self._where(role=RefRole(role))

    @property
    def whole_pictures(self) -> bool:
        """Only images a shot starts from, where everything is drawn: nothing to put together."""
        seen = {r.item.role for r in self.items if r.item.media != "audio"}
        return bool(seen) and seen <= {RefRole.KEYFRAME, RefRole.CONTINUITY}

    def voice_tag(self, entity: EntityRef) -> str:
        for r in self.of_media("audio"):
            if r.item.role is RefRole.VOICE and r.item.entity == entity:
                return self.tag(r)
        return ""


def only_frames(caps: ModelCapabilities, items: Sequence[ReferenceItem]) -> bool:
    """The images a new clip starts from (and ends on, for a model that can) and nothing else: the
    model is then given its first image as such, instead of references it draws from (ST-37)."""
    most = 2 if caps.supports.last_frame else 1
    return (
        caps.supports.first_frame_param
        and 1 <= len(items) <= most
        and all(i.role is RefRole.KEYFRAME for i in items)
    )


# ---------------------------------------------------------------- back ends
@runtime_checkable
class VideoBackend(Protocol):
    """Asynchronous jobs: generate, edit, continue."""

    backend_id: str

    def capabilities(self) -> ModelCapabilities: ...

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest: ...

    async def submit(self, req: ProviderRequest) -> JobHandle: ...

    async def poll(self, handle: JobHandle) -> JobStatus: ...

    async def download(self, handle: JobHandle, dest: Path) -> Path: ...


@runtime_checkable
class ImageBackend(Protocol):
    """Synchronous calls: generate (1 to 10 outputs), edit, variation."""

    backend_id: str

    def capabilities(self) -> ModelCapabilities: ...

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest: ...

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]: ...


@runtime_checkable
class AudioBackend(Protocol):
    """Synchronous calls: tts, voice_design (N previews)."""

    backend_id: str

    def capabilities(self) -> ModelCapabilities: ...

    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest: ...

    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]: ...


# ---------------------------------------------------------------- error normalisation
def provider_exception(
    code: ErrorCode, detail: str, *, retryable: bool | None = None, **extra: Any
) -> StudioError:
    """The domain exception for a normalised error code.

    A content-policy refusal is never retried as is (it becomes a visible defect); an
    invalid request is the caller's bug. `retryable` only matters for `unknown`."""
    extra = {"provider_code": str(code), **extra}
    match code:
        case ErrorCode.CONTENT_POLICY:
            return ContentPolicyViolation(detail, **extra)
        case ErrorCode.RATE_LIMITED:
            return RateLimited(detail, retryable=True, **extra)
        case ErrorCode.OVERLOADED:
            return ProviderUnavailable(detail, retryable=True, **extra)
        case ErrorCode.INVALID:
            return ProviderError(detail, retryable=False, **extra)
        case _:
            return ProviderError(detail, retryable=bool(retryable), **extra)


def code_from_http(status: int) -> ErrorCode:
    """Fallback mapping when a provider error body names nothing we recognise."""
    if status == 429:
        return ErrorCode.RATE_LIMITED
    if status in (502, 503, 504, 529):
        return ErrorCode.OVERLOADED
    if 400 <= status < 500:
        return ErrorCode.INVALID
    return ErrorCode.UNKNOWN


def is_retryable(exc: BaseException) -> bool:
    """Whether a provider call that raised `exc` may be tried again unchanged."""
    if isinstance(exc, ProviderError):
        return exc.is_retryable
    if isinstance(exc, StudioError):
        return exc.retryable
    return False


# ---------------------------------------------------------------- shared checks
# Output frame sizes by ratio. Input videos must match one exactly (9:16 = 720x1280).
OUTPUT_SIZES: dict[str, dict[str, tuple[int, int]]] = {
    "720p": {
        "9:16": (720, 1280),
        "16:9": (1280, 720),
        "1:1": (720, 720),
        "4:3": (960, 720),
        "3:4": (720, 960),
        "21:9": (1680, 720),
    },
    # HeyGen Video 1, as measured on the clips fal shows: sides are multiples of 64, so a
    # vertical clip is 4:7, a hair wider than 9:16.
    "768p": {
        "9:16": (768, 1344),
        "16:9": (1344, 768),
        "1:1": (768, 768),
        "4:3": (1024, 768),
        "3:4": (768, 1024),
        "21:9": (1792, 768),
    },
}


def output_size(ratio: str, resolution: str | None = "720p") -> tuple[int, int]:
    try:
        return OUTPUT_SIZES[resolution or "720p"][ratio]
    except KeyError:
        raise provider_exception(
            ErrorCode.INVALID, f"no output size for ratio {ratio} at {resolution}"
        ) from None


def parse_size(size: str) -> tuple[int, int]:
    """ "720x1280" -> (720, 1280)."""
    width, sep, height = size.lower().partition("x")
    if not sep or not width.isdigit() or not height.isdigit():
        raise provider_exception(ErrorCode.INVALID, f"size {size!r} is not WIDTHxHEIGHT")
    return int(width), int(height)


def check_references(caps: ModelCapabilities, refs: ResolvedReferences) -> None:
    """Refuse, before any network call, more references than the model accepts."""
    for media, limit in (
        ("image", caps.max_ref_images),
        ("video", caps.max_ref_videos),
        ("audio", caps.max_ref_audios),
    ):
        count = len(refs.of_media(media))  # type: ignore[arg-type]
        if count > limit:
            raise provider_exception(
                ErrorCode.INVALID,
                f"{caps.backend_id} accepts {limit} reference {media}(s), got {count}",
            )


def check_unit(caps: ModelCapabilities, duration_s: int, ratio: str) -> None:
    if caps.duration_s is None or duration_s not in caps.duration_s:
        raise provider_exception(
            ErrorCode.INVALID, f"{caps.backend_id}: duration {duration_s}s out of range"
        )
    if caps.ratios and ratio not in caps.ratios:
        raise provider_exception(ErrorCode.INVALID, f"{caps.backend_id}: ratio {ratio} refused")


def check_image_request(
    caps: ModelCapabilities, refs: ResolvedReferences, n: int, size: str
) -> tuple[int, int]:
    width, height = parse_size(size)
    if caps.image_sizes is not None and (why := caps.image_sizes.check(width, height)):
        raise provider_exception(ErrorCode.INVALID, f"{caps.backend_id}: {why}")
    if not 1 <= n <= caps.max_outputs:
        raise provider_exception(
            ErrorCode.INVALID, f"{caps.backend_id}: {n} outputs, allowed 1-{caps.max_outputs}"
        )
    check_references(caps, refs)
    return width, height


# ---------------------------------------------------------------- spec checks (revision 2)
TAG_PATTERN = re.compile(r"@(Image|Video|Audio)(\d+)\b")
_MEDIA_OF_KIND: dict[str, str] = {"video": "video", "image": "image", "voice": "audio"}


def spec_hash(spec: GenerationSpec) -> str:
    """sha256 of the spec's canonical JSON (fakes print its first characters in the media)."""
    return request_hash(spec.model_dump(mode="json"))


def check_tags(text: str, refs: ResolvedReferences) -> None:
    """Every @ImageN / @VideoN / @AudioN in `text` must have its N-th media."""
    for kind, number in TAG_PATTERN.findall(text):
        available = len(refs.of_media(kind.lower()))
        if not 1 <= int(number) <= available:
            raise provider_exception(
                ErrorCode.INVALID,
                f"prompt tag @{kind}{number} has no media ({available} {kind.lower()}(s) given)",
            )


def _operator_supported(caps: ModelCapabilities, operator: str) -> bool:
    match operator:
        case "generate":
            return True
        case "tts":
            return caps.supports.tts
        case "continue":
            return caps.supports.continue_
        case "variation":
            return caps.supports.variations
        case "upscale":
            return caps.supports.upscale
        case "voice_design":
            return caps.supports.voice_design
        case _:
            return bool(getattr(caps.supports, operator, False))


def check_spec(caps: ModelCapabilities, spec: GenerationSpec, refs: ResolvedReferences) -> None:
    """What every `build` checks before writing a request: the spec is for this model, the
    model can do it, and `refs` resolve exactly the spec's references, source and mask."""

    def refuse(why: str) -> StudioError:
        return provider_exception(ErrorCode.INVALID, f"{caps.backend_id}: {why}")

    if spec.backend_id != caps.backend_id:
        raise refuse(f"spec is for {spec.backend_id}")
    if spec.media != _MEDIA_OF_KIND[caps.kind]:
        raise refuse(f"a {caps.kind} model cannot produce {spec.media}")
    if not _operator_supported(caps, spec.operator):
        raise refuse(f"operator {spec.operator} not supported")
    if spec.n_outputs > caps.max_outputs:
        raise refuse(f"{spec.n_outputs} outputs, allowed 1-{caps.max_outputs}")
    resolved = [(r.item.asset_id, r.item.sha256) for r in refs.items]
    wanted = [(r.item.asset_id, r.item.sha256) for r in spec.references]
    if resolved != wanted:
        raise refuse("resolved references differ from the spec's references")
    source = refs.source
    if spec.source_asset_id is None:
        if source is not None:
            raise refuse("a source was resolved for a spec without source_asset_id")
    else:
        if source is None or source.asset_id != spec.source_asset_id:
            raise refuse(f"source {spec.source_asset_id} is not resolved")
        expected = "image" if spec.media == "image" else "video"
        if source.media != expected:
            raise refuse(f"{spec.operator} of {spec.media} needs a {expected} source")
    mask_id = spec.region.mask_asset_id if spec.region is not None else None
    if mask_id is not None:
        if not caps.supports.mask_edit:
            raise refuse("mask edits not supported: send the textual fallback")
        if refs.mask is None or refs.mask.asset_id != mask_id:
            raise refuse(f"mask {mask_id} is not resolved")
    elif refs.mask is not None:
        raise refuse("a mask was resolved for a spec without a region mask")
    check_references(caps, refs)
    check_tags(spec.prompt, refs)
    check_tags(spec.instruction, refs)


def input_frame(caps: ModelCapabilities, width: int, height: int) -> tuple[int, int] | None:
    """The frame of the model a clip of this size is sent in: the closest of its frames, when the
    shape is within `input_gap`; None when the model would refuse it whatever is cut."""
    sizes = OUTPUT_SIZES.get(caps.resolution or "720p", {})
    frames = [sizes[r] for r in caps.ratios if r in sizes]
    if (width, height) in frames:
        return width, height
    if caps.input_gap is None or not frames:
        return None

    def gap(frame: tuple[int, int]) -> float:
        return abs((width * frame[1]) / (height * frame[0]) - 1)

    best = min(frames, key=gap)
    return best if gap(best) <= caps.input_gap else None


def ratio_of(width: int, height: int, resolution: str | None = "720p") -> str:
    """The output ratio whose frame is exactly `width`x`height` (input videos must match)."""
    for ratio, size in OUTPUT_SIZES.get(resolution or "720p", {}).items():
        if size == (width, height):
            return ratio
    raise provider_exception(
        ErrorCode.INVALID, f"{width}x{height} is not an output size; normalise the video first"
    )


def _int_param(spec: GenerationSpec, name: str) -> int:
    value = spec.params.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise provider_exception(ErrorCode.INVALID, f"params.{name} must be an integer")
    return value


def video_params(
    caps: ModelCapabilities, spec: GenerationSpec, refs: ResolvedReferences
) -> tuple[int, str]:
    """(duration in seconds, ratio) of the clip to produce. An edit keeps the source's
    length and frame; a generation or a continuation reads `params.duration` and
    `params.ratio` (a continuation defaults to the frame of the clip it continues)."""
    source = refs.source
    ratio: object
    if spec.operator in ("edit", "upscale"):
        assert isinstance(source, ResolvedVideo)  # check_spec ran first
        duration = round(source.duration_s)
        ratio = ratio_of(source.width, source.height, caps.resolution)
    else:
        duration = _int_param(spec, "duration")
        ratio = spec.params.get("ratio")
        if ratio is None and isinstance(source, ResolvedVideo):
            ratio = ratio_of(source.width, source.height, caps.resolution)
    if not isinstance(ratio, str):
        raise provider_exception(ErrorCode.INVALID, "params.ratio is required")
    check_unit(caps, duration, ratio)
    return duration, ratio


def billed_seconds(
    caps: ModelCapabilities, spec: GenerationSpec, refs: ResolvedReferences
) -> tuple[float, bool]:
    """(seconds billed, whether a video was sent) for a video call. A model with
    `cost_usd_per_s_with_video` counts what it receives with what it makes (ADR 0017)."""
    made, _ = video_params(caps, spec, refs)
    videos = refs.of_media("video")
    source = refs.source if isinstance(refs.source, ResolvedVideo) else None
    if caps.cost_usd_per_s_with_video is None or not (videos or source):
        return made, False
    sent = source.duration_s if source is not None else 0.0
    for ref in videos:
        if ref.duration_s is None:
            raise provider_exception(
                ErrorCode.INVALID, f"{caps.backend_id}: the length of a reference video is unknown"
            )
        sent += ref.duration_s
    return round(made + sent, 3), True


def image_params(
    caps: ModelCapabilities, spec: GenerationSpec, refs: ResolvedReferences
) -> tuple[int, int]:
    """(width, height) of the images to produce: `params.size`, or the source's size."""
    size = spec.params.get("size")
    if size is None and isinstance(refs.source, ResolvedImage):
        size = f"{refs.source.width}x{refs.source.height}"
    if not isinstance(size, str):
        raise provider_exception(ErrorCode.INVALID, "params.size is required")
    width, height = parse_size(size)
    if caps.image_sizes is not None and (why := caps.image_sizes.check(width, height)):
        raise provider_exception(ErrorCode.INVALID, f"{caps.backend_id}: {why}")
    return width, height


# ---------------------------------------------------------------- regions
def region_hint(region: Region | None) -> str:
    """A region as words, for a model that takes no mask (box in percent, time in seconds)."""
    if region is None:
        return ""
    parts = []
    if region.box is not None:
        x, y, w, h = (round(v * 100) for v in region.box)
        parts.append(
            f"Change only the area {x}% from the left and {y}% from the top, "
            f"{w}% wide and {h}% high."
        )
    if region.t_start_ms is not None and region.t_end_ms is not None:
        parts.append(f"Change only {region.t_start_ms / 1000:g}-{region.t_end_ms / 1000:g}s.")
    return " ".join(parts) + " Keep everything else identical." if parts else ""


def region_fallback(caps: ModelCapabilities, spec: GenerationSpec) -> GenerationSpec:
    """The spec as this model can take it (docs/plan.md, section 10, revision 2).

    A mask goes as such when `supports.mask_edit`; otherwise the box and time range move into
    `instruction` as words and the region is dropped, so the fallback is noted in the spec the
    caller stores. Adapters apply it in `build` (idempotent). A mask with no box cannot be
    worded here: Claude writes the localised instruction (L2-03) and the spec drops the mask.
    """
    region = spec.region
    if region is None or (region.mask_asset_id is not None and caps.supports.mask_edit):
        return spec
    hint = region_hint(region)
    if not hint:
        raise provider_exception(
            ErrorCode.INVALID,
            f"{caps.backend_id}: mask edits not supported; word the zone in the instruction",
        )
    instruction = " ".join(t for t in (spec.instruction.strip(), hint) if t)
    data = spec.model_dump(mode="json")
    data.update(instruction=instruction, region=None)
    return GenerationSpec.model_validate(data)
