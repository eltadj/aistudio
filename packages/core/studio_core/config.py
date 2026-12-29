"""YAML configuration files under CONFIG_DIR (thresholds, budgets, capabilities)."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from studio_core.errors import ConfigError
from studio_core.ir.shot import Framing

Effort = Literal["low", "medium", "high", "xhigh", "max"]  # what a model spends on an answer


def load_yaml(name: str, config_dir: Path) -> dict[str, Any]:
    path = config_dir / name
    if not path.is_file():
        raise ConfigError(f"configuration file {path} is missing", path=str(path))
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must hold a mapping", path=str(path))
    return data


class LintConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    llm_min_confidence: float = Field(ge=0, le=1)
    llm_max_tokens: int = Field(gt=0)
    llm_effort: Effort = "low"
    llm_attempts: int = Field(default=2, ge=1)
    max_excerpt_chars: int = Field(gt=200)

    def with_overrides(self, overrides: Mapping[str, Any] | None) -> LintConfig:
        if not overrides:
            return self
        try:
            return LintConfig.model_validate({**self.model_dump(), **overrides})
        except ValidationError as exc:
            raise ConfigError(f"invalid lint overrides: {exc}") from exc


def load_lint_config(config_dir: Path) -> LintConfig:
    try:
        return LintConfig.model_validate(load_yaml("lint.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'lint.yaml'}: {exc}") from exc


class MediaConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ffprobe: str = "ffprobe"
    ffmpeg: str = "ffmpeg"
    # How many run together in one process: each takes memory. The others wait their turn, and
    # their time counts from there.
    quick_at_once: int = Field(default=2, ge=1)  # a probe, a thumbnail, an image, a sound
    films_at_once: int = Field(default=1, ge=1)  # a whole film
    probe_timeout_s: float = Field(default=30, gt=0)
    thumbnail_timeout_s: float = Field(default=60, gt=0)
    audio_timeout_s: float = Field(default=60, gt=0)  # decoding or encoding a sound
    render_timeout_s: float = Field(default=5400, gt=0)  # an animatic, an episode, an export
    # A clip this close to the shape of a frame fills it, its edges cut; beyond, it has bars.
    frame_gap: float = Field(default=0.03, gt=0, le=0.1)
    thumbnail_max_px: int = Field(default=480, ge=16, le=4096)
    thumbnail_jpeg_q: int = Field(default=4, ge=2, le=31)
    # Pre-flight run of the pipeline (health.check_ffmpeg): whole budget, and the time above
    # which it is reported as slow (a cold, shared CPU loads ffmpeg's libraries slowly).
    selfcheck_timeout_s: float = Field(default=60, gt=0)
    selfcheck_slow_s: float = Field(default=15, gt=0)


class AssetsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_upload_bytes: int = Field(gt=0, le=5 * 1024**3)
    media: MediaConfig = Field(default_factory=MediaConfig)


def load_assets_config(config_dir: Path) -> AssetsConfig:
    try:
        return AssetsConfig.model_validate(load_yaml("assets.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'assets.yaml'}: {exc}") from exc


class EmbeddingConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    model: str = Field(min_length=1)
    modal_app: str = Field(min_length=1)
    modal_class: str = Field(min_length=1)
    batch_size: int = Field(gt=0, le=256)
    timeout_s: float = Field(gt=0)
    usd_per_image: float = Field(ge=0)
    roles: tuple[str, ...] = Field(min_length=1)


def load_embedding_config(config_dir: Path) -> EmbeddingConfig:
    try:
        return EmbeddingConfig.model_validate(load_yaml("embeddings.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'embeddings.yaml'}: {exc}") from exc


class SpeechConfig(BaseModel):
    """Who writes down what is said in a clip."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str = Field(min_length=1, description="Its name in config/pricing.yaml")
    endpoint: str = Field(min_length=1)
    timeout_s: float = Field(gt=0)
    silence_db: float = Field(lt=0, description="Under this level there is nothing to hear")
    silence_s: float = Field(gt=0, description="The shortest silence")


class _Qc(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CutsConfig(_Qc):
    """The changes of image of a clip, and the shots they open."""

    width_px: int = Field(ge=32, le=1280)
    min_score: float = Field(gt=0, lt=1)
    min_gap_s: float = Field(ge=0)
    max_shift_s: float = Field(gt=0)
    missing_s: float = Field(gt=0)
    extra_s: float = Field(gt=0)


class SamplesConfig(_Qc):
    judge_per_s: float = Field(gt=0, le=24)
    judge_images: int = Field(ge=2, le=60)
    judge_side_px: int = Field(ge=256, le=2048)
    references: int = Field(ge=0, le=20)
    max_duration_gap_s: float = Field(gt=0)


class TrackerConfig(_Qc):
    """The figures of a clip, found on a GPU and followed here (perception/tracking.py)."""

    model: str = Field(min_length=1)
    modal_app: str = Field(min_length=1)
    modal_class: str = Field(min_length=1)
    timeout_s: float = Field(gt=0)
    usd_per_clip_s: float = Field(ge=0)
    per_s: float = Field(gt=0, le=24)
    min_score: float = Field(gt=0, lt=1)
    min_overlap: float = Field(gt=0, lt=1)
    same_figure: float = Field(gt=0, lt=1)
    lost_after_s: float = Field(gt=0)
    min_looks: int = Field(ge=1)


class IdentityConfig(_Qc):
    min_likeness: float = Field(ge=0, le=1)
    drift_below: float = Field(gt=0, le=1)
    drift_at_least_s: float = Field(gt=0)
    extra_confidence: float = Field(ge=0, le=1)
    swap_confidence: float = Field(gt=0, le=1)
    style_below: float = Field(gt=0, le=1)


class PlacesConfig(_Qc):
    """Where everybody stands when a shot opens, against its view of the stage (M9-03)."""

    opening_s: float = Field(gt=0)  # the time a shot takes to open
    off_by: float = Field(gt=0, le=1)  # of the width of the picture
    sure_per_width: float = Field(gt=0)


class JudgeConfig(_Qc):
    max_questions: int = Field(ge=1, le=100)
    cannot_tell_costs: float = Field(ge=0, lt=1)


class DialogueConfig(_Qc):
    max_distance: float = Field(gt=0, lt=1)
    readable: float = Field(gt=0, le=1)


class VerdictConfig(_Qc):
    thresholds: dict[str, float]
    weights: dict[Literal["blocker", "high", "medium", "low"], float]
    best: float = Field(gt=0, le=1)
    accept_at: float = Field(gt=0, le=1)
    audit: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _complete(self) -> VerdictConfig:
        if set(self.weights) != {"blocker", "high", "medium", "low"}:
            raise ValueError("a weight for each severity")
        if any(not 0 <= v <= 1 for v in [*self.thresholds.values(), *self.weights.values()]):
            raise ValueError("thresholds and weights go from 0 to 1")
        return self


class RepairConfig(_Qc):
    known_after: int = Field(ge=1)
    unknown_success: float = Field(gt=0, le=1)
    max_fixes: int = Field(ge=1, le=5)
    tempo: float = Field(ge=1, le=2)
    note_s: float = Field(gt=0, le=4)


class QcConfig(_Qc):
    """config/qc.yaml: what is read back from a clip, and its verdict (docs/plan.md 15)."""

    speech: SpeechConfig
    cuts: CutsConfig
    samples: SamplesConfig
    tracker: TrackerConfig
    identity: IdentityConfig
    places: PlacesConfig
    judge: JudgeConfig
    dialogue: DialogueConfig
    verdict: VerdictConfig
    repair: RepairConfig


def load_qc_config(config_dir: Path) -> QcConfig:
    try:
        return QcConfig.model_validate(load_yaml("qc.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'qc.yaml'}: {exc}") from exc


class ConfidenceConfig(BaseModel):
    """How sure to be of a clip, learned from the clips kept and refused (M9-05)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_decisions: int = Field(ge=5)
    folds: int = Field(ge=2, le=20)
    bins: int = Field(ge=2, le=50)
    prior: float = Field(ge=0)


class HeadConfig(BaseModel):
    """Telling the characters of a universe apart, learned from kept clips (M9-04)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    every_days: int = Field(ge=1)
    min_figures: int = Field(ge=4)
    max_figures: int = Field(ge=4)
    figures_per_shot: int = Field(ge=1)
    one_clip_in: int = Field(ge=2)
    kept: int = Field(ge=2)
    margin: float = Field(gt=0, lt=1)
    steps: int = Field(ge=1)
    rate: float = Field(gt=0, lt=1)
    min_gain: float = Field(ge=0)


class ReferenceScoreWeights(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    angle: float = Field(ge=0)
    approval: float = Field(ge=0)
    recency: float = Field(ge=0)


class ReferenceWay(BaseModel):
    """Another way to fill the room the hard rules leave: what it changes of `references` in
    config/lab_presets.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)  # shown in the interface (French)
    margin: int | None = Field(default=None, ge=0, le=10)
    score: ReferenceScoreWeights | None = None
    quota: dict[str, int] | None = None

    @model_validator(mode="after")
    def _changes(self) -> ReferenceWay:
        if self.margin is None and self.score is None and self.quota is None:
            raise ValueError("a way changes the margin, the score or the quota")
        return self


class ReferenceLearningConfig(BaseModel):
    """Which images to send with a clip, learned from the clips right the first time (M9-06)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    needed: int = Field(ge=1)
    trial: int = Field(ge=2)
    share: float = Field(gt=0, lt=1)
    share_after: float = Field(gt=0, lt=1)
    by_class_from: int = Field(ge=1)
    ways: dict[str, ReferenceWay]

    @model_validator(mode="after")
    def _named(self) -> ReferenceLearningConfig:
        if any(way == "rules" or not re.fullmatch(r"[a-z][a-z0-9_]*", way) for way in self.ways):
            raise ValueError("a way is a short name in lower case; « rules » is taken")
        return self


class RouterConfig(BaseModel):
    """Which video model films a clip, and how each is tried (M9-07, ADR 0020)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    needed: float = Field(gt=0)
    prior: float = Field(gt=0)
    canary_weight: float = Field(gt=0, le=1)
    min_gain: float = Field(ge=0, lt=1)
    max_cost: float = Field(ge=1)
    days: int = Field(ge=1)
    every_days: int = Field(ge=1)
    rounds: int = Field(ge=1)
    at_once: int = Field(ge=1, le=10)
    max_night_usd: float = Field(gt=0)


class LearningConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    nightly: str = Field(pattern=r"^\S+( \S+){4}$")  # cron
    confidence: ConfidenceConfig
    identity_head: HeadConfig
    references: ReferenceLearningConfig
    router: RouterConfig
    first_pass_days: int = Field(ge=1)


def load_learning_config(config_dir: Path) -> LearningConfig:
    try:
        return LearningConfig.model_validate(load_yaml("learning.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'learning.yaml'}: {exc}") from exc


class PublishingService(BaseModel):
    """A service that publishes on the networks, and how it is spoken to (ADR 0025)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)
    site: str = Field(pattern=r"^https://")
    base_url: str = Field(pattern=r"^https?://")
    uploads_url: str | None = Field(default=None, pattern=r"^https?://")
    timeout_s: float = Field(gt=0)
    upload_timeout_s: float = Field(gt=0)
    part_mb: int = Field(default=50, ge=5, le=100)
    together_s: float = Field(ge=0)


Shape = Literal["vertical", "square", "horizontal"]


class NetworkFormat(BaseModel):
    """One of the things a network makes of a video (a Short, a Reel), and what it takes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)  # shown in the interface (French)
    min_s: float = Field(ge=0)
    max_s: float = Field(gt=0)
    max_mb: int = Field(gt=0)
    shapes: frozenset[Shape] = Field(min_length=1)


class NetworkConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)
    provider: str
    formats: dict[Literal["short", "video", "reel"], NetworkFormat] = Field(min_length=1)
    unverified_max_s: float | None = Field(default=None, gt=0)
    title: int = Field(default=0, ge=0)  # characters; 0: this network has no title
    text: int = Field(gt=0)
    tags: int = Field(default=0, ge=0)  # characters of all the tags together; 0: none
    forbidden: str = ""  # characters the title and the text may not hold
    visibilities: tuple[Literal["public", "unlisted", "private", "draft"], ...] = Field(
        min_length=1
    )
    # What it takes as a thumbnail: an image, only the moment of the film to show, or nothing.
    thumbnail: Literal["image", "moment", "none"]
    asks_kids: bool = False
    category: str | None = None  # YouTube: the number of the category a film goes in
    notes: tuple[str, ...] = ()


class WideConfig(BaseModel):
    """The horizontal version of a vertical film, on a background made of itself."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    aspect: str = Field(pattern=r"^\d+:\d+$")
    short_side: int = Field(ge=360, le=2160)
    blur: int = Field(ge=1, le=100)
    dim: float = Field(gt=0, le=1)
    crf: int = Field(ge=0, le=51)
    max_kbps: int = Field(gt=0)
    preset: str


class SentFilesConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    containers: frozenset[str] = Field(min_length=1)
    video_codecs: frozenset[str] = Field(min_length=1)
    audio_codecs: frozenset[str] = Field(min_length=1)
    wide: WideConfig
    thumbnail_px: int = Field(ge=640, le=3840)


class DeliveryConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tries: int = Field(ge=1)
    retry_s: float = Field(ge=0)
    first_look_s: float = Field(ge=0)
    slowest_look_s: float = Field(gt=0)
    give_up_h: float = Field(gt=0)
    look_back_s: float = Field(ge=0)
    message_age_s: float = Field(gt=0)
    late_h: float = Field(gt=0)


class DistributionConfig(BaseModel):
    """What the networks take and who sends to them (ADR 0025)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: Literal[1]
    providers: dict[str, PublishingService]
    networks: dict[Literal["tiktok", "instagram", "youtube", "facebook", "x"], NetworkConfig]
    files: SentFilesConfig
    delivery: DeliveryConfig

    @model_validator(mode="after")
    def _served(self) -> DistributionConfig:
        unknown = {n.provider for n in self.networks.values()} - set(self.providers)
        if unknown:
            raise ValueError(f"networks served by unknown services: {sorted(unknown)}")
        return self


def load_distribution_config(config_dir: Path) -> DistributionConfig:
    try:
        return DistributionConfig.model_validate(load_yaml("distribution.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'distribution.yaml'}: {exc}") from exc


class BudgetConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    daily_cap_usd: Decimal = Field(gt=0)
    lab_daily_cap_usd: Decimal = Field(gt=0)
    day_timezone: str = "UTC"
    llm_tokens_per_episode: int = Field(gt=0)

    @field_validator("day_timezone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {value!r}") from exc
        return value

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.day_timezone)


def load_budget_config(config_dir: Path) -> BudgetConfig:
    try:
        return BudgetConfig.model_validate(load_yaml("budgets.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'budgets.yaml'}: {exc}") from exc


class MentionsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    limit: int = Field(default=20, ge=1, le=100)
    min_similarity: float = Field(default=0.6, gt=0, le=1)


class LibraryConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tag_facets: int = Field(default=50, ge=1, le=500)
    described_from: int = Field(default=3, ge=1, le=20)


class SimilarWords(BaseModel):
    """What counts between two outputs compared without their images."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entities: float = Field(default=0.6, ge=0)
    words: float = Field(default=0.3, ge=0)
    cell: float = Field(default=0.1, ge=0)


class GalleryConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    similar_pool: int = Field(default=400, ge=1, le=5000)
    similar_results: int = Field(default=60, ge=1, le=200)
    similar_words: SimilarWords = Field(default_factory=SimilarWords)


class DraftsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # Name of a draft created without one, by entity kind (ui.yaml).
    default_names: dict[str, str] = {}
    fallback_name: str = Field(default="Sans nom", min_length=1)

    def default_name(self, kind: str) -> str:
        return self.default_names.get(kind) or self.fallback_name


class ExplorationsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # Title of an exploration created without one, by kind (ui.yaml).
    default_titles: dict[str, str] = {}
    fallback_title: str = Field(default="Exploration", min_length=1)

    def default_title(self, kind: str) -> str:
        return self.default_titles.get(kind) or self.fallback_title


class StreamConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # The API ends a stream after this long and the browser reconnects: a Vercel function
    # stops at 300 s, and a stream it cuts is an error on both sides (ST-02).
    max_s: float = Field(default=240, gt=0)
    heartbeat_s: float = Field(default=15, gt=0)  # comment sent when nothing happened
    retry_ms: int = Field(default=3000, ge=0)  # delay an EventSource waits to reconnect


class JobsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # GET /jobs, read on every (re)connection: running jobs and those of the last hours.
    limit: int = Field(default=50, ge=1)
    recent_h: float = Field(default=24, gt=0)


class AutopilotConfig(BaseModel):
    """The Autopilot of the guided journeys (L2-09): its envelope when nobody changes it, and
    what it makes at each step."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    budget_usd: Decimal = Field(default=Decimal(2), gt=0)
    max_steps: int = Field(default=20, ge=1, le=200)
    stop_at: float = Field(default=0.8, gt=0, le=1)  # share of the budget that stops it
    concepts: int = Field(default=4, ge=1, le=8)
    keep: int = Field(default=2, ge=1, le=8)  # concepts Claude keeps, the first one chosen
    voices: int = Field(default=3, ge=1, le=6)
    voice_line: str = Field(default="Bonjour, je m’appelle {name}.", min_length=1)
    sheets: dict[str, tuple[str, ...]] = Field(default_factory=dict)  # sets by kind


class UiConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    confirm_above_usd: Decimal = Field(ge=0)
    default_mode: Literal["director", "copilot", "autopilot"] = "copilot"
    autopilot: AutopilotConfig = Field(default_factory=AutopilotConfig)
    mentions: MentionsConfig = Field(default_factory=MentionsConfig)
    library: LibraryConfig = Field(default_factory=LibraryConfig)
    gallery: GalleryConfig = Field(default_factory=GalleryConfig)
    drafts: DraftsConfig = Field(default_factory=DraftsConfig)
    explorations: ExplorationsConfig = Field(default_factory=ExplorationsConfig)
    stream: StreamConfig = Field(default_factory=StreamConfig)
    jobs: JobsConfig = Field(default_factory=JobsConfig)


def load_ui_config(config_dir: Path) -> UiConfig:
    try:
        return UiConfig.model_validate(load_yaml("ui.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'ui.yaml'}: {exc}") from exc


class CameraPreset(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)  # shown in the interface and the reasons (French)
    prompt: str = Field(min_length=1)  # English phrase of the reference labels
    yaw: int = Field(ge=-180, le=180)  # same sense as capsule_items.view_yaw


class LabReferencesConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    margin: int = Field(ge=0, le=10)
    near_view_deg: int = Field(ge=0, le=180)
    score: ReferenceScoreWeights
    quota: dict[str, int]  # by entity kind, when a prompt mentions several entities (L2-06)
    several_people: str = Field(pattern=r"\{names\}")
    style_images: int = Field(ge=0, le=3)
    style_prompt: str = Field(pattern=r"\{tags\}")
    start_prompt: str = Field(pattern=r"\{tag\}")
    end_prompt: str = Field(pattern=r"\{tag\}")
    # What every new video is asked (ST-39): `as_opened` when it starts from an image,
    # `one_drawing` when it is made from references.
    as_opened: str = Field(min_length=1)
    one_drawing: str = Field(min_length=1)
    sharp_set: str = Field(min_length=1)
    # The sheet sets that draw somebody in a set of the universe (ST-41).
    in_set_sheets: list[str] = []


SheetFramingName = Literal[
    "extreme_close_up", "close_up", "medium_close_up", "medium", "medium_wide", "wide", "insert"
]
_SLUG = r"^[a-z][a-z0-9_]*$"


class SheetCellPreset(BaseModel):
    """One cell of a sheet set: its own words, or a camera preset's."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    camera: str | None = None
    key: str | None = Field(default=None, pattern=_SLUG)
    label: str | None = Field(default=None, min_length=1)  # French, shown in the interface
    prompt: str | None = Field(default=None, min_length=1)  # English phrase for the model
    expression: str | None = None
    pose: str | None = None
    lighting: Literal["day", "night", "dusk", "interior", "neutral"] | None = None  # a plate's

    @model_validator(mode="after")
    def _named(self) -> SheetCellPreset:
        if self.camera is None and not (self.key and self.label and self.prompt):
            raise ValueError("a cell names a camera preset, or gives key, label and prompt")
        return self


class SheetChecksConfig(BaseModel):
    """Composition checks of a sheet image (ADR 0008), on a small grey copy of it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    side_px: int = Field(default=96, ge=24, le=512)  # the copy fits in this square
    background_delta: int = Field(default=28, ge=1, le=255)  # grey levels from the border
    occupied_min: float = Field(default=0.03, gt=0, lt=1)  # share of a column that is drawn
    gap_min: float = Field(default=0.04, gt=0, lt=1)  # empty band between two subjects
    run_min: float = Field(default=0.08, gt=0, lt=1)  # a subject is at least this wide
    extent_min: float = Field(default=0.15, gt=0, le=1)  # and spans this much of the other axis
    duplicate_colour_max: float = Field(default=8.0, ge=0)  # mean RGB gap on an 8x8 copy
    # Finer (ST-25): two expressions of one face have the same colours. On a 32x32 grey copy, a
    # real copy differs nowhere; a mouth or a raised brow changes a few cells.
    duplicate_detail_delta: int = Field(default=8, ge=0, le=255)  # grey levels of one cell
    duplicate_detail_max: float = Field(default=0.01, ge=0, le=1)  # share of cells that differ


class SheetSetPreset(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)
    hint: str | None = Field(default=None, min_length=1)  # French: what it is for
    prompt: str = Field(min_length=1)
    framing: SheetFramingName | None = None
    # The field of cells a person adds; "element" names a fixed element of a place (ST-20),
    # "motion" says what the character does (L2-08), "setting" where they are (ST-41).
    free: Literal["expression", "pose", "element", "motion", "setting"] | None = None
    # Capsule role of its images when they become references (step 10).
    role: Literal["view", "expression", "outfit", "detail", "plate", "motion"] = "view"
    # A set of clips (L2-08): one short video per cell, of `duration_s`.
    media: Literal["image", "video"] = "image"
    duration_s: int | None = Field(default=None, ge=1)
    # Images sent with each cell: the concept, then the entity's approved views.
    references: int = Field(default=1, ge=1)
    cells: list[SheetCellPreset] = Field(min_length=1, max_length=10)
    # Asked when the model takes this ratio (a place is wide); else the model's default.
    ratio: str | None = Field(default=None, pattern=r"^\d+:\d+$")
    # The approved reference carries the cell's name as a tag (a named fixed element).
    tag_cells: bool = False

    @model_validator(mode="after")
    def _clip(self) -> SheetSetPreset:
        if (self.media == "video") != (self.duration_s is not None):
            raise ValueError(f"set {self.label!r}: a video set, and only one, has a duration_s")
        if (self.media == "video") != (self.role == "motion"):
            raise ValueError(f"set {self.label!r}: a motion reference is a video")
        return self


class MotionConfig(BaseModel):
    """What a clip must be to serve as a motion reference (L2-08): what the video models take
    as an input. Its shape is that of one of their frames, within `max_ratio_gap`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_s: float = Field(default=4, gt=0)
    max_s: float = Field(default=30, gt=0)
    fps: float = Field(default=24, gt=0)
    max_ratio_gap: float = Field(default=0.01, gt=0, le=0.1)
    min_side: int = Field(default=480, ge=16)  # pixels, its shorter side


class LabPresetsConfig(BaseModel):
    """Camera presets, reference planner settings and character sheets of the Lab
    (lab_presets.yaml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    camera: dict[str, CameraPreset] = Field(min_length=1)
    default_camera: str
    references: LabReferencesConfig
    sheets: dict[str, dict[str, SheetSetPreset]] = {}  # by entity kind, then set key
    # Closes every cell's prompt: one image of one subject (ADR 0008).
    sheet_single_image: str = Field(
        default="One single image of one character only: no grid, no collage, no turnaround, "
        "no split panels, no text.",
        min_length=1,
    )
    # How a person's instruction, given while images are being made, joins their words (L2-09).
    amendment: str = Field(default="Also: {instruction}.", pattern=r"\{instruction\}")
    # Closes the prompt of a clip instead.
    sheet_single_clip: str = Field(
        default="One continuous shot of one character only, fixed camera: no cut, no split "
        "screen, no text, no speech, no music.",
        min_length=1,
    )
    motion: MotionConfig = MotionConfig()
    sheet_checks: SheetChecksConfig = SheetChecksConfig()
    # The single-image rule of another kind of entity (a place: no character in it).
    sheet_single_image_by_kind: dict[str, str] = {}

    def single_image(self, kind: str) -> str:
        return self.sheet_single_image_by_kind.get(kind, self.sheet_single_image)

    @model_validator(mode="after")
    def _known_default(self) -> LabPresetsConfig:
        if self.default_camera not in self.camera:
            raise ValueError(f"default_camera {self.default_camera!r} is not a camera preset")
        for kind, sets in self.sheets.items():
            for key, preset in sets.items():
                if not re.match(_SLUG, key):
                    raise ValueError(f"sheet set {kind}.{key}: a key is lowercase snake_case")
                for cell in preset.cells:
                    if cell.camera is not None and cell.camera not in self.camera:
                        raise ValueError(
                            f"sheet set {kind}.{key}: unknown camera preset {cell.camera!r}"
                        )
        known = {key for sets in self.sheets.values() for key in sets}
        if unknown := sorted(set(self.references.in_set_sheets) - known):
            raise ValueError(f"references.in_set_sheets: no sheet set {', '.join(unknown)}")
        return self


def load_lab_presets(config_dir: Path) -> LabPresetsConfig:
    try:
        return LabPresetsConfig.model_validate(load_yaml("lab_presets.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'lab_presets.yaml'}: {exc}") from exc


# ---------------------------------------------------------------- capsules
class CapsuleCheck(BaseModel):
    """One line of a capsule's checklist (17.7, step 12), counted on approved items only.

    `anchor`: approved anchors. Otherwise items of `role`; with `sheet_set` and `match`, the
    cells of that sheet set are the slots to fill (a view covers the cell of the nearest
    yaw within `yaw_tolerance_deg`; an expression the cell of the same expression) and
    `min` (default: every cell) of them must be covered; without, `min` items are needed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(pattern=_SLUG)
    label: str = Field(min_length=1)
    required: bool = True
    anchor: bool = False
    role: str | None = None
    sheet_set: str | None = None
    # "preset": the cell made the image (`attrs.preset`, a place's perspective).
    match: Literal["view_yaw", "expression", "pose", "preset"] | None = None
    min: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _counted(self) -> CapsuleCheck:
        if self.anchor == (self.role is not None):
            raise ValueError(f"check {self.key}: either anchor, or a role")
        if (self.sheet_set is None) != (self.match is None):
            raise ValueError(f"check {self.key}: sheet_set and match go together")
        if self.sheet_set is None and self.min is None:
            raise ValueError(f"check {self.key}: without a sheet set, say how many (min)")
        return self


class CapsulesConfig(BaseModel):
    """Checklists by entity kind, the yaw tolerance of a view, the identity threshold
    (capsules.yaml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    identity_threshold: float = Field(gt=0, lt=1)
    yaw_tolerance_deg: int = Field(ge=0, le=90)
    checklists: dict[str, list[CapsuleCheck]] = {}

    @model_validator(mode="after")
    def _unique_keys(self) -> CapsulesConfig:
        for kind, checks in self.checklists.items():
            keys = [c.key for c in checks]
            if len(keys) != len(set(keys)):
                raise ValueError(f"checklist {kind}: duplicate keys")
        return self


def load_capsules_config(
    config_dir: Path, presets: LabPresetsConfig | None = None
) -> CapsulesConfig:
    """`presets` given: every `sheet_set` must name a sheet set of that kind."""
    try:
        config = CapsulesConfig.model_validate(load_yaml("capsules.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'capsules.yaml'}: {exc}") from exc
    if presets is not None:
        for kind, checks in config.checklists.items():
            for check in checks:
                if check.sheet_set and check.sheet_set not in presets.sheets.get(kind, {}):
                    raise ConfigError(
                        f"capsules.yaml: check {kind}.{check.key} names no sheet set "
                        f"{check.sheet_set!r} of lab_presets.yaml"
                    )
    return config


class RetryConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    initial_interval_s: float = Field(gt=0)
    backoff: float = Field(ge=1)
    max_interval_s: float = Field(gt=0)
    max_attempts: int = Field(ge=1)


class LabGenerationConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    step_timeout_s: float = Field(gt=0)
    submit_timeout_s: float = Field(gt=0)
    collect_timeout_s: float = Field(gt=0)


class WorkflowsConfig(BaseModel):
    """Retry policy and activity timeouts of the Temporal workflows (workflows.yaml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    retry: RetryConfig
    lab_generation: LabGenerationConfig
    think_timeout_s: float = Field(default=600, gt=0)  # a step Claude does, its attempts included
    perceive_timeout_s: float = Field(default=3600, gt=0)  # reading and checking a finished clip
    episode_think_timeout_s: float = Field(default=1800, gt=0)  # a script, a shot list
    make_timeout_s: float = Field(default=10800, gt=0)  # an animatic, an episode, its exports
    send_timeout_s: float = Field(default=3600, gt=0)  # a video sent to a publishing service
    heartbeat_s: float = Field(default=120, ge=10)  # a long step not heard of for this long is lost
    learn_timeout_s: float = Field(default=1800, gt=0)  # what the night learns


class ReadyVoice(BaseModel):
    """A voice a provider offers, described by the studio to filter the list."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    gender: Literal["woman", "man", "neutral"]
    age: Literal["child", "young", "adult", "senior"]
    tones: list[str] = Field(default=[], max_length=4)


class VoiceLibrary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)
    voices: list[ReadyVoice] = Field(min_length=1)

    def has(self, voice_id: str) -> bool:
        return any(v.id == voice_id for v in self.voices)


class VoicesConfig(BaseModel):
    """The voice studio (voices.yaml, L2-07)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_voices: int = Field(ge=2)  # voices compared on one line
    max_lines: int = Field(ge=2)  # lines of a test dialogue
    max_line_chars: int = Field(ge=100)
    libraries: dict[str, VoiceLibrary] = Field(min_length=1)


def load_voices_config(config_dir: Path, wanted: Collection[str] = ()) -> VoicesConfig:
    """`wanted`: the libraries capabilities.yaml names, which must exist."""
    try:
        config = VoicesConfig.model_validate(load_yaml("voices.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'voices.yaml'}: {exc}") from exc
    if missing := sorted(set(wanted) - set(config.libraries)):
        raise ConfigError(f"voices.yaml has no library {', '.join(missing)}")
    return config


def load_workflows_config(config_dir: Path) -> WorkflowsConfig:
    try:
        return WorkflowsConfig.model_validate(load_yaml("workflows.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'workflows.yaml'}: {exc}") from exc


class ShotsConfig(BaseModel):
    """Lengths of the shots of a script (docs/plan.md 11, `lower_story`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tolerance_s: float = Field(ge=0, le=10)
    step_s: float = Field(gt=0, le=1)
    min_s: float = Field(gt=0.5, le=5)  # ShotIR takes more than half a second
    max_s: float = Field(ge=2, le=30)
    speech_chars_per_s: float = Field(gt=0, le=40)
    speech_margin_s: float = Field(ge=0, le=3)

    @model_validator(mode="after")
    def _ordered(self) -> ShotsConfig:
        if self.min_s > self.max_s:
            raise ValueError("shots.min_s is greater than shots.max_s")
        if any(
            abs(v / self.step_s - round(v / self.step_s)) > 1e-9 for v in (self.min_s, self.max_s)
        ):
            raise ValueError("shots.min_s and shots.max_s must be multiples of shots.step_s")
        return self


class UnitsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_shots: int = Field(ge=1, le=10)
    settle_s: float = Field(ge=0, le=3)


class UnitReferencesConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    plates: int = Field(ge=1, le=6)
    lighting: dict[Literal["dawn", "day", "dusk", "night"], str]

    @model_validator(mode="after")
    def _every_time(self) -> UnitReferencesConfig:
        if missing := {"dawn", "day", "dusk", "night"} - set(self.lighting):
            raise ValueError(f"references.lighting lacks {sorted(missing)}")
        return self


class TakesConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_per_unit: int = Field(ge=1, le=20)
    max_attempts: int = Field(ge=1, le=10)
    max_repair_depth: int = Field(ge=0, le=5)
    max_ratio_gap: float = Field(gt=0, le=0.2)  # of a video of the Lab adopted as a take


class BuildLimitsConfig(BaseModel):
    """How many things of one kind an episode makes at the same time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    images: int = Field(ge=1, le=20)
    voices: int = Field(ge=1, le=20)
    clips: int = Field(ge=1, le=20)


class StoryboardConfig(BaseModel):
    """The key images, the temporary voices and the animatic made of them (M5-07)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Ready voices (ids of config/voices.yaml) for whoever has none yet, one each in turn.
    temp_voices: list[str] = Field(min_length=1)
    short_side_px: int = Field(ge=180, le=1080, multiple_of=2)
    fps: int = Field(ge=12, le=60)
    line_gap_s: float = Field(ge=0, le=2)  # before a line, and between two of them


class WorkingConfig(BaseModel):
    """The pieces of a film between two encodings: nearly no loss, fast."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    short_side_px: int = Field(ge=180, le=2160, multiple_of=2)
    preset: str
    crf: int = Field(ge=0, le=30)


class LoudnessConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    target_lufs: float = Field(ge=-30, le=-5)
    peak_dbtp: float = Field(ge=-9, le=0)
    range_lu: float = Field(ge=1, le=50)


class SafeArea(BaseModel):
    """Margins of the subtitles, as parts of the frame: what applications draw over it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    left: float = Field(ge=0, le=0.4)
    right: float = Field(ge=0, le=0.4)
    bottom: float = Field(ge=0, le=0.6)


class CaptionsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_lines: int = Field(ge=1, le=3)
    max_chars: int = Field(ge=12, le=60)
    min_s: float = Field(ge=0, le=3)
    font: str
    size: float = Field(gt=0, le=0.2)  # of the short side
    edge: float = Field(ge=0, le=0.05)
    vertical: SafeArea
    other: SafeArea

    def margins(self, width: int, height: int) -> SafeArea:
        return self.vertical if height > width else self.other


class OpeningsConfig(BaseModel):
    """The three ways an episode may start (docs/plan.md 18)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seconds: float = Field(gt=0, le=5)
    zoom: float = Field(ge=1, le=2)


class ProfileConfig(BaseModel):
    """An export profile (docs/plan.md 18)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    short_side_px: int = Field(ge=180, le=2160, multiple_of=2)
    crf: int = Field(ge=0, le=40)
    preset: str
    audio_kbps: int = Field(ge=64, le=320)
    captions: bool


class ProfilesConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    vertical_master: ProfileConfig
    vertical_clean: ProfileConfig
    review_proxy: ProfileConfig


class MatchConfig(BaseModel):
    """Bringing the colours of a shot to those of another (TM-06): how much of it at first, and
    how far each setting may go. A night is not made into a day."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strength: float = Field(gt=0, le=1)
    exposure: float = Field(ge=0, le=1)
    contrast: float = Field(ge=0, le=1)
    saturation: float = Field(ge=0, le=1)
    warmth: float = Field(ge=0, le=1)
    tint: float = Field(ge=0, le=1)


class TableConfig(BaseModel):
    """What a person's montage is made with (ADR 0026)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_s: float = Field(gt=0, le=1800)  # the longest film
    overlap_s: float = Field(ge=0, le=2)  # the fade of a sound that goes over another image
    duck_db: float = Field(ge=-60, le=0)  # a music while somebody speaks
    duck_ramp_s: float = Field(gt=0, le=2)
    duck_gap_s: float = Field(ge=0, le=5)  # two lines closer than that: it does not come back
    match: MatchConfig


class PostConfig(BaseModel):
    """The edit, the sound, the subtitles and the files of an episode (M8)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fps: int = Field(ge=12, le=60)
    fade_ms: int = Field(ge=0, le=500)
    tail_s: float = Field(ge=0, le=2)
    hold_s: float = Field(ge=0, le=2)
    table: TableConfig
    working: WorkingConfig
    loudness: LoudnessConfig
    captions: CaptionsConfig
    openings: OpeningsConfig
    profiles: ProfilesConfig


class EnrichConfig(BaseModel):
    """What an approved episode gives back to its characters and its places (M8-05)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_identity: float = Field(ge=0, le=1)
    per_entity: int = Field(ge=0, le=6)
    character: list[Framing] = Field(min_length=1)  # the framings that show one, the best first
    place: list[Framing] = Field(min_length=1)


class StageRoomConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    width: float = Field(gt=0, le=100)
    depth: float = Field(gt=0, le=100)
    height: float = Field(gt=0, le=100)
    walls: bool


class StageConfig(BaseModel):
    """The stage of a place, in metres (M9-01, ADR 0018)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    room: StageRoomConfig  # an empty stage
    heights_m: dict[str, float]  # by kind, for whom the canon gives no height
    # The most of a body's height, over that of the picture, that still has this name.
    framings: dict[Framing, float]
    apart: float = Field(gt=0, lt=1)  # of the width of the picture

    @model_validator(mode="after")
    def _widest_first(self) -> StageConfig:
        shares = list(self.framings.values())
        if shares != sorted(shares) or not shares or shares[0] <= 0:
            raise ValueError("stage.framings go from the widest to the closest")
        return self


class SameMovesConfig(BaseModel):
    """When the same camera move again and again is worth a remark."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    least_shots: int = Field(ge=2)
    same_at_most: float = Field(gt=0, le=1)  # part of the shots with the same move


class AnswerRoomConfig(BaseModel):
    """What Claude may write when it compares images: its thinking, then a few lines per shot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tokens: int = Field(ge=4000)
    per_shot: int = Field(ge=0)


class QuietConfig(BaseModel):
    """When a film with next to nothing to hear is worth a remark."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    under_db: float = Field(lt=0)
    at_least_s: float = Field(gt=0)
    part: float = Field(gt=0, le=1)  # of the film


class FilmLookConfig(BaseModel):
    """The images of the finished film Claude looks at (ST-48)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    per_s: float = Field(gt=0, le=4)
    images: int = Field(ge=2, le=100)
    side_px: int = Field(ge=256, le=1568)
    quiet: QuietConfig


class ContinuityConfig(BaseModel):
    """What keeps an episode the same from one shot to the next (ADR 0023)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    references: int = Field(ge=0, le=20)  # official images shown with the sheet and the checks
    reference_side_px: int = Field(ge=128, le=1568)
    moves: SameMovesConfig
    companions: int = Field(ge=0, le=4)  # frames already drawn that go with a new one (ST-45)
    board_side_px: int = Field(ge=256, le=1568)  # a key image as Claude sees it (ST-46)
    answer: AnswerRoomConfig
    film: FilmLookConfig


class ProductionConfig(BaseModel):
    """How an episode is compiled and made (production.yaml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    takes: TakesConfig
    build: BuildLimitsConfig

    shots: ShotsConfig
    units: UnitsConfig
    references: UnitReferencesConfig
    storyboard: StoryboardConfig
    continuity: ContinuityConfig
    stage: StageConfig
    post: PostConfig
    enrich: EnrichConfig


def load_production_config(config_dir: Path) -> ProductionConfig:
    try:
        return ProductionConfig.model_validate(load_yaml("production.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'production.yaml'}: {exc}") from exc


class LLMPrice(BaseModel):
    """USD per million tokens of one model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input: Decimal = Field(ge=0)
    output: Decimal = Field(ge=0)
    cache_read: Decimal = Field(ge=0)
    cache_write: Decimal = Field(ge=0)


class LLMEstimateConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    chars_per_token: float = Field(gt=0)
    tokens_per_image: int = Field(ge=0)


class SchemaLimits(BaseModel):
    """The largest schema the API compiles; a larger one is written in the instructions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_fields: int = Field(gt=0)  # over all the objects of the schema
    max_optional: int = Field(ge=0)
    max_unions: int = Field(ge=0)


AssistAction = Literal[
    "structure_profile",
    "improve_prompt",
    "suggest_tags",
    "voice_brief",
    "voice_dialogue",
    "compare_identity",
    "location_directions",
    "style_directions",
    "style_guide",
    "rank_concepts",
]


class AssistActionConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: str = Field(min_length=1, description="Field of AgentModels naming the model")
    max_tokens: int = Field(gt=0)
    effort: Effort | None = None


class AssistConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_attempts: int = Field(ge=1, le=10)
    max_images: int = Field(ge=0, le=20)
    max_tags: int = Field(ge=1, le=50)
    creator_language: str = Field(min_length=2)
    bible_chars: int = Field(ge=0)
    actions: dict[AssistAction, AssistActionConfig]

    @model_validator(mode="after")
    def _every_action(self) -> AssistConfig:
        missing = set(get_args(AssistAction)) - set(self.actions)
        if missing:
            raise ValueError(f"assist.actions lacks {sorted(missing)}")
        return self


class ChatConfig(BaseModel):
    """A turn of Claude's panel (POST /chat, L1-12)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: str = Field(min_length=1, description="Field of AgentModels naming the model")
    max_tokens: int = Field(gt=0)
    effort: Effort | None = None
    history_messages: int = Field(ge=0, le=100)
    history_chars: int = Field(ge=100)
    max_message_chars: int = Field(ge=100)
    max_variants: int = Field(ge=1, le=8)
    outputs_per_variant: int = Field(ge=1, le=10)


ProductionAction = Literal[
    "write_story",
    "lower_story",
    "talk",
    "judge_clip",
    "write_continuity",
    "check_board",
    "check_film",
]


class ContextPackConfig(BaseModel):
    """What an episode's agent is told before it asks anything (docs/plan.md 14, M5-05)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    budget_tokens: int = Field(ge=200)
    full_states: int = Field(ge=0, description="A canon this small is given in full")
    threads: int = Field(ge=0)
    summaries: int = Field(ge=0)
    search: int = Field(ge=0)


class ProductionAgentsConfig(BaseModel):
    """The agents of an episode (docs/plan.md 14): one structured answer each."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_attempts: int = Field(ge=1, le=10)
    timeout_s: float = Field(gt=0, description="The longest wait for one answer")
    lint_rounds: int = Field(ge=0, le=3, description="Times a script goes back for the canon")
    history_messages: int = Field(ge=0, le=100)
    context: ContextPackConfig
    actions: dict[ProductionAction, AssistActionConfig]

    @model_validator(mode="after")
    def _every_action(self) -> ProductionAgentsConfig:
        missing = set(get_args(ProductionAction)) - set(self.actions)
        if missing:
            raise ValueError(f"production.actions lacks {sorted(missing)}")
        return self


class DistributionWordsConfig(AssistActionConfig):
    """The words of the posts, for every network in one call (D-07)."""

    story_chars: int = Field(ge=0, description="What is told of the script")
    text_chars: int = Field(ge=100, description="The longest text asked for, whatever fits")


class LLMConfig(BaseModel):
    """Prices and call limits of the studio's LLM calls (llm.yaml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pricing: dict[str, LLMPrice]
    estimate: LLMEstimateConfig
    schemas: SchemaLimits
    assist: AssistConfig
    chat: ChatConfig
    production: ProductionAgentsConfig
    distribution: DistributionWordsConfig

    def price(self, model: str) -> LLMPrice:
        try:
            return self.pricing[model]
        except KeyError:
            raise ConfigError(
                f"no price for model {model!r} in llm.yaml: its calls cannot be reserved",
                model=model,
            ) from None


def load_llm_config(config_dir: Path) -> LLMConfig:
    try:
        return LLMConfig.model_validate(load_yaml("llm.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'llm.yaml'}: {exc}") from exc
