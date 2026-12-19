"""YAML configuration files under CONFIG_DIR (thresholds, budgets, capabilities)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from studio_core.errors import ConfigError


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
    probe_timeout_s: float = Field(default=30, gt=0)
    thumbnail_timeout_s: float = Field(default=60, gt=0)
    thumbnail_max_px: int = Field(default=480, ge=16, le=4096)
    thumbnail_jpeg_q: int = Field(default=4, ge=2, le=31)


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
    roles: tuple[str, ...] = Field(min_length=1)


def load_embedding_config(config_dir: Path) -> EmbeddingConfig:
    try:
        return EmbeddingConfig.model_validate(load_yaml("embeddings.yaml", config_dir))
    except ValidationError as exc:
        raise ConfigError(f"invalid {config_dir / 'embeddings.yaml'}: {exc}") from exc
