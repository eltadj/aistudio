"""Clients of paid services built from the settings: the same for the API and the worker."""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from studio_core.assets import ImageEmbedder, ModalEmbedder
from studio_core.config import (
    DistributionConfig,
    EmbeddingConfig,
    LLMConfig,
    SpeechConfig,
    TrackerConfig,
)
from studio_core.distribution.buffer import BufferMemory, BufferPublisher
from studio_core.distribution.fake import FakeNetworks
from studio_core.distribution.publishers import Opener, Publishers
from studio_core.distribution.zernio import ZernioPublisher
from studio_core.media import MediaTools
from studio_core.perception.identity import Tracker
from studio_core.perception.speech import FakeTranscriber, FalTranscriber, Transcriber
from studio_core.perception.tracking import ModalTracker
from studio_core.providers.anthropic_llm import AnthropicLLM
from studio_core.providers.llm import LLMClient
from studio_core.providers.pricing import load_prices
from studio_core.providers.tracing import LangfuseTracer, LLMTracer, NullTracer, TracedLLM
from studio_core.settings import Settings


def claude_client(s: Settings, config: LLMConfig) -> LLMClient | None:
    """Claude behind its traces, when a key is set. Never in tests (rule 1): there, an
    assist action without an injected client answers 503."""
    key = s.anthropic_api_key
    if key is None or s.studio_env == "test":
        return None
    tracer: LLMTracer = NullTracer()
    if s.langfuse_host and s.langfuse_public_key and s.langfuse_secret_key:
        tracer = LangfuseTracer(
            s.langfuse_host, s.langfuse_public_key, s.langfuse_secret_key.get_secret_value()
        )
    return TracedLLM(AnthropicLLM.from_api_key(key.get_secret_value(), config), tracer)


def modal_embedder(s: Settings, config: EmbeddingConfig) -> ImageEmbedder | None:
    """DINOv2 on Modal when its tokens are set; never in tests (rule 1). Without one, a
    capsule build reports coverage but no coherence."""
    if s.studio_env == "test" or s.modal_token_id is None or s.modal_token_secret is None:
        return None
    return ModalEmbedder(
        config,
        token_id=s.modal_token_id.get_secret_value(),
        token_secret=s.modal_token_secret.get_secret_value(),
    )


def modal_tracker(s: Settings, config: TrackerConfig) -> Tracker | None:
    """The figures of a clip followed on Modal, when its tokens are set; never in tests (rule 1).
    Without one, Claude compares the images of a clip with the official references."""
    if s.studio_env == "test" or s.modal_token_id is None or s.modal_token_secret is None:
        return None
    return ModalTracker(
        config,
        token_id=s.modal_token_id.get_secret_value(),
        token_secret=s.modal_token_secret.get_secret_value(),
    )


def transcriber(s: Settings, config: SpeechConfig, media: MediaTools) -> Transcriber | None:
    """Who writes down the lines of a clip: ElevenLabs Scribe on fal when its key is set; never in
    tests (rule 1), where the fake reads what the fake clips say of themselves. Without one the
    subtitles follow the sound of each shot, and the lines are not checked."""
    if s.studio_env != "test" and s.fal_key is not None:
        return FalTranscriber(config, load_prices(s.config_dir), api_key=s.fal_key)
    return None if s.studio_env == "prod" else FakeTranscriber(media)


def open_publishers(
    s: Settings,
    config: DistributionConfig,
    wires: Mapping[str, httpx.AsyncBaseTransport] | None = None,
) -> Publishers:
    """Who sends to the networks. Out of production they are played: nothing leaves (ADR 0025).
    `wires`: recorded answers in place of the network, by service (the production rehearsal)."""
    if s.studio_env != "prod":
        return Publishers(config, fakes=FakeNetworks.demo())
    openers: dict[str, Opener] = {}
    wires = wires or {}
    if (buffer := s.buffer_api_key) is not None:
        memory = BufferMemory()
        openers["buffer"] = lambda: BufferPublisher(config, buffer, memory, wires.get("buffer"))
    if (zernio := s.zernio_api_key) is not None:
        openers["zernio"] = lambda: ZernioPublisher(config, zernio, wires.get("zernio"))
    return Publishers(config, openers=openers)
