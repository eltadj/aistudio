"""Runtime settings, read from the environment and `.env` (pydantic-settings).

A missing required variable fails at start-up with `ConfigError` naming every missing
variable. Thresholds and budgets live in `config/*.yaml`; this module holds connection
strings, secrets and model names (docs/plan.md, sections 4 and 19).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict, SettingsError

from studio_core.errors import ConfigError


class AgentModels(BaseModel):
    """Model name per agent (docs/plan.md, section 14). Override with AGENT_MODELS (JSON)."""

    showrunner: str = "claude-opus-5-5"
    cinematographer: str = "claude-sonnet-5-5"
    continuity: str = "claude-opus-5-5"  # the sheet, the storyboard and the film (ADR 0023)
    dialogue: str = "claude-sonnet-5-5"
    qc_judge: str = "claude-sonnet-5-5"
    edit_writer: str = "claude-sonnet-5-5"
    lint: str = "claude-sonnet-5-5"
    art_director: str = "claude-opus-5-5"  # Lab (revision 2)
    archivist: str = "claude-haiku-5-5"  # Lab, vision: tags and detected metadata
    distribution: str = "claude-sonnet-5-5"  # the words of the posts (ADR 0025)

    def for_agent(self, agent: str) -> str:
        model = getattr(self, agent, None)
        if not isinstance(model, str):
            raise ConfigError(f"no model for agent {agent!r} in AGENT_MODELS", agent=agent)
        return model


class DatabaseSettings(BaseSettings):
    """Only DATABASE_URL: for tools that must not need S3 or Temporal (migrations, seeds)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    database_url: str


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        env_ignore_empty=True,
    )

    # ---- runtime
    studio_env: Literal["dev", "test", "prod"] = "dev"
    # Commit the API runs, set by the deploy workflow (ST-04); the console compares its own.
    studio_release: str | None = None
    log_level: str = "INFO"
    log_json: bool = True
    config_dir: Path = Path("config")
    prompts_dir: Path = Path("agents/prompts")  # agents' Jinja2 prompts

    # ---- database
    database_url: str
    database_pool_size: int = 10

    # ---- object storage
    s3_endpoint_url: str | None = None
    s3_access_key_id: str
    s3_secret_access_key: SecretStr
    s3_bucket: str
    s3_region: str = "auto"
    s3_presign_ttl_s: int = 7200

    # ---- Temporal
    temporal_address: str
    temporal_namespace: str = "default"
    temporal_task_queue: str = "studio"
    temporal_api_key: SecretStr | None = None

    # ---- API authentication
    api_jwt_secret: SecretStr | None = None
    api_jwt_audience: str = "studio-api"
    allowed_emails: Annotated[list[str], NoDecode] = Field(default_factory=list)
    auth_disabled: bool = False  # tests and local experiments only; refused in prod
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # ---- providers (optional: only the component that uses one needs its key)
    anthropic_api_key: SecretStr | None = None
    meta_model_api_key: SecretStr | None = None
    fal_key: SecretStr | None = None
    elevenlabs_api_key: SecretStr | None = None
    modal_token_id: SecretStr | None = None
    modal_token_secret: SecretStr | None = None
    # Who publishes the episodes (ADR 0025): the services keep the access to the accounts.
    buffer_api_key: SecretStr | None = None
    zernio_api_key: SecretStr | None = None
    zernio_webhook_secret: SecretStr | None = None
    agent_models: AgentModels = Field(default_factory=AgentModels)
    agent_max_turns: int = 12

    # ---- observability
    langfuse_host: str | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    sentry_dsn: SecretStr | None = None

    @field_validator("allowed_emails", mode="before")
    @classmethod
    def _split_emails(cls, value: object) -> object:
        if isinstance(value, str):
            return [e.strip().lower() for e in value.split(",") if e.strip()]
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @field_validator(
        "s3_endpoint_url",
        "langfuse_host",
        "temporal_api_key",
        "api_jwt_secret",
        "anthropic_api_key",
        "meta_model_api_key",
        "fal_key",
        "elevenlabs_api_key",
        "modal_token_id",
        "modal_token_secret",
        "buffer_api_key",
        "zernio_api_key",
        "zernio_webhook_secret",
        "langfuse_secret_key",
        "sentry_dsn",
        mode="before",
    )
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.api_jwt_secret is not None and len(self.api_jwt_secret.get_secret_value()) < 32:
            raise ValueError("API_JWT_SECRET must be at least 32 characters")
        if self.studio_env == "prod":
            if self.auth_disabled:
                raise ValueError("AUTH_DISABLED is not allowed when STUDIO_ENV=prod")
            if self.api_jwt_secret is None or not self.allowed_emails:
                raise ValueError(
                    "API_JWT_SECRET and ALLOWED_EMAILS are required when STUDIO_ENV=prod"
                )
        return self

    @classmethod
    def secret_names(cls) -> frozenset[str]:
        """Environment variable names of every secret setting (META_MODEL_API_KEY, …)."""
        return frozenset(
            name.upper()
            for name, field in cls.model_fields.items()
            if field.annotation is SecretStr or SecretStr in get_args(field.annotation)
        )

    def configured_secrets(self) -> frozenset[str]:
        """Names of the secrets that hold a value, never the values themselves."""
        return frozenset(
            name
            for name in self.secret_names()
            if (value := getattr(self, name.lower())) is not None and value.get_secret_value()
        )

    def secret_values(self) -> list[str]:
        """Every secret value, so that the log filter can mask them."""
        values: list[str] = []
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, SecretStr) and value.get_secret_value():
                values.append(value.get_secret_value())
        # A password embedded in the database URL is a secret too.
        _, _, rest = self.database_url.partition("://")
        creds = rest.split("@", 1)[0] if "@" in rest else ""
        if ":" in creds:
            values.append(creds.split(":", 1)[1])
        return [v for v in values if len(v) >= 4]


def load_settings(**overrides: object) -> Settings:
    """Build settings from the environment; raise `ConfigError` listing every problem."""
    try:
        return Settings(**overrides)  # type: ignore[arg-type]
    except ValidationError as exc:
        missing = sorted(
            str(err["loc"][0]).upper() for err in exc.errors() if err["type"] == "missing"
        )
        others = [
            f"{'.'.join(str(p) for p in err['loc']).upper() or 'settings'}: {err['msg']}"
            for err in exc.errors()
            if err["type"] != "missing"
        ]
        parts = []
        if missing:
            parts.append("missing required environment variables: " + ", ".join(missing))
        parts.extend(others)
        raise ConfigError(
            "; ".join(parts) + " (see .env.example)", missing=missing, errors=others
        ) from None
    except SettingsError as exc:
        raise ConfigError(f"{exc} (see .env.example)") from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
