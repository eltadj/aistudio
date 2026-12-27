"""What a long task needs beyond the provider calls of the Lab: Claude and the configuration
its decisions read. Built once per process (the worker), or per test."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.prompts import PromptLibrary
from studio_core.assets import AssetService, ImageEmbedder
from studio_core.config import (
    CapsulesConfig,
    LabPresetsConfig,
    LearningConfig,
    LintConfig,
    LLMConfig,
    ProductionConfig,
    QcConfig,
    UiConfig,
    VoicesConfig,
)
from studio_core.distribution.accounts import Accounts
from studio_core.distribution.files import EpisodeFiles
from studio_core.distribution.publications import Publications
from studio_core.distribution.publishers import Publishers
from studio_core.distribution.sending import Sending
from studio_core.distribution.words import Words
from studio_core.errors import ConfigError
from studio_core.lab.assist import AssistService
from studio_core.lab.generations import GenerationService
from studio_core.lab.runner import LabDeps
from studio_core.lab.voices import VoiceStudio
from studio_core.learning.canaries import Canaries, ModelTrials
from studio_core.learning.service import LearningService
from studio_core.perception.identity import Tracker
from studio_core.perception.speech import Transcriber
from studio_core.production.adoption import Adoption
from studio_core.production.compile import EpisodeCompiler
from studio_core.production.continuity import ContinuityService
from studio_core.production.enrich import Enrichment
from studio_core.production.film import FilmCheck
from studio_core.production.montage import MontageService
from studio_core.production.notes import TakeNotes
from studio_core.production.perceive import Perception
from studio_core.production.quality import QualityControl
from studio_core.production.repairs import Repairs
from studio_core.production.script import ScriptService
from studio_core.production.shotlist import ShotListService
from studio_core.production.storyboard import StoryboardService
from studio_core.production.takes import TakeService
from studio_core.providers.llm import LLMClient
from studio_core.settings import AgentModels


@dataclass
class StudioDeps(LabDeps):
    llm: LLMClient | None = None  # None: ANTHROPIC_API_KEY is not set, or tests without Claude
    llm_config: LLMConfig | None = None
    agent_models: AgentModels = field(default_factory=AgentModels)
    prompts: PromptLibrary | None = None
    presets: LabPresetsConfig | None = None
    ui: UiConfig | None = None
    capsules: CapsulesConfig | None = None
    embedder: ImageEmbedder | None = None
    production: ProductionConfig | None = None
    lint: LintConfig | None = None
    voices: VoicesConfig | None = None
    qc: QcConfig | None = None
    learning: LearningConfig | None = None
    transcriber: Transcriber | None = None
    canaries: Canaries | None = None  # the shots every video model is tried on (M9-07)
    tracker: Tracker | None = None  # figures followed on a GPU (infra/modal/track.py)
    publishers: Publishers | None = None  # who sends to the networks (ADR 0025)
    agent_max_turns: int = 12

    def assets(self, session: AsyncSession) -> AssetService:
        return AssetService(
            session,
            self.store,
            self.assets_config,
            presign_ttl_s=self.presign_ttl_s,
            media=self.media,
        )

    def generations(self, session: AsyncSession) -> GenerationService:
        return GenerationService(
            session, self.store, self.backends, presign_ttl_s=self.presign_ttl_s
        )

    def assist(self, session: AsyncSession) -> AssistService:
        if self.llm_config is None or self.prompts is None:
            raise ConfigError("Claude's configuration was not given to this process")
        return AssistService(
            session,
            llm=self.llm,
            budget=self.guard,
            config=self.llm_config,
            models_=self.agent_models,
            prompts=self.prompts,
            store=self.store,
        )

    def compiler(self, session: AsyncSession) -> EpisodeCompiler:
        if self.presets is None or self.production is None:
            raise ConfigError("the production's configuration was not given to this process")
        return EpisodeCompiler(
            session,
            assets=self.assets(session),
            backends=self.backends,
            lab=self.presets.references,
            production=self.production,
            amendment=self.presets.amendment,
            learning=self.learning,
        )

    def voice_studio(self, session: AsyncSession) -> VoiceStudio:
        if self.voices is None:
            raise ConfigError("the voices' configuration was not given to this process")
        return VoiceStudio(session, self.generations(session), self.voices)

    def scripts(self) -> ScriptService:
        return ScriptService(self)

    def shot_lists(self) -> ShotListService:
        return ShotListService(self)

    def continuity(self) -> ContinuityService:
        return ContinuityService(self)

    def storyboards(self, session: AsyncSession) -> StoryboardService:
        return StoryboardService(session, self)

    def takes(self, session: AsyncSession) -> TakeService:
        if self.production is None:
            raise ConfigError("the production's configuration was not given to this process")
        return TakeService(
            session,
            assets=self.assets(session),
            generations=self.generations(session),
            compiler=self.compiler(session),
            config=self.production.takes,
            media=self.media,
            transcriber=self.transcriber,
            verdict=self.qc.verdict if self.qc else None,
            judging=lambda s: self.quality().price(s) if self.qc else Decimal(0),
        )

    def enrichment(self) -> Enrichment:
        return Enrichment(self)

    def film_check(self) -> FilmCheck:
        return FilmCheck(self)

    def montage(self) -> MontageService:
        return MontageService(self)

    def quality(self) -> QualityControl:
        return QualityControl(self)

    def repairs(self) -> Repairs:
        return Repairs(self)

    def notes(self, session: AsyncSession) -> TakeNotes:
        if self.qc is None:
            raise ConfigError("the configuration of the checks was not given to this process")
        return TakeNotes(session, self.takes(session), self.qc.repair)

    def learn(self, session: AsyncSession) -> LearningService:
        if self.learning is None:
            raise ConfigError("the configuration of the learning was not given to this process")
        return LearningService(session, self.learning)

    def trials(self) -> ModelTrials:
        return ModelTrials(self)

    def adoption(self, session: AsyncSession) -> Adoption:
        return Adoption(session, self)

    def perception(self) -> Perception:
        return Perception(self)

    def episode_files(self) -> EpisodeFiles:
        return EpisodeFiles(self)

    def accounts(self) -> Accounts:
        return Accounts(self)

    def publications(self) -> Publications:
        return Publications(self)

    def sending(self) -> Sending:
        return Sending(self)

    def words(self) -> Words:
        return Words(self)
