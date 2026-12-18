from __future__ import annotations

import pytest

from studio_core.errors import ConfigError
from studio_core.settings import load_settings

REQUIRED = {
    "DATABASE_URL": "postgresql+psycopg://studio:hunter22@localhost:5432/studio",
    "S3_ACCESS_KEY_ID": "studio",
    "S3_SECRET_ACCESS_KEY": "studio-secret",
    "S3_BUCKET": "studio",
    "TEMPORAL_ADDRESS": "localhost:7233",
}


PREFIXES = ("DATABASE_", "S3_", "TEMPORAL_", "API_", "ALLOWED_", "STUDIO_", "AUTH_", "AGENT_")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    import os

    for key in list(os.environ):
        if key.startswith(
            ("DATABASE_", "S3_", "TEMPORAL_", "API_", "ALLOWED_", "STUDIO_", "AUTH_")
        ):
            monkeypatch.delenv(key, raising=False)
    return monkeypatch


def test_missing_variables_are_listed_explicitly(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("S3_BUCKET", "studio")
    with pytest.raises(ConfigError) as exc_info:
        load_settings(_env_file=None)
    message = str(exc_info.value)
    for name in ("DATABASE_URL", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "TEMPORAL_ADDRESS"):
        assert name in message
    assert "S3_BUCKET" not in message
    assert exc_info.value.extra["missing"] == sorted(
        ["DATABASE_URL", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "TEMPORAL_ADDRESS"]
    )


def test_loads_from_environment(clean_env: pytest.MonkeyPatch) -> None:
    for key, value in REQUIRED.items():
        clean_env.setenv(key, value)
    clean_env.setenv("ALLOWED_EMAILS", " Creator@Example.com, other@example.com ,")
    clean_env.setenv("AGENT_MODELS", '{"showrunner": "custom-model"}')
    clean_env.setenv("META_MODEL_API_KEY", "")
    s = load_settings(_env_file=None)
    assert s.allowed_emails == ["creator@example.com", "other@example.com"]
    assert s.agent_models.showrunner == "custom-model"
    assert s.agent_models.qc_judge  # defaults kept for the others
    assert s.meta_model_api_key is None
    assert s.s3_secret_access_key.get_secret_value() == "studio-secret"
    assert "studio-secret" not in repr(s)


def test_secret_values_include_database_password(clean_env: pytest.MonkeyPatch) -> None:
    for key, value in REQUIRED.items():
        clean_env.setenv(key, value)
    s = load_settings(_env_file=None)
    assert "hunter22" in s.secret_values()
    assert "studio-secret" in s.secret_values()


def test_production_requires_auth(clean_env: pytest.MonkeyPatch) -> None:
    for key, value in REQUIRED.items():
        clean_env.setenv(key, value)
    clean_env.setenv("STUDIO_ENV", "prod")
    with pytest.raises(ConfigError, match="API_JWT_SECRET and ALLOWED_EMAILS"):
        load_settings(_env_file=None)
    clean_env.setenv("API_JWT_SECRET", "x" * 40)
    clean_env.setenv("ALLOWED_EMAILS", "creator@example.com")
    assert load_settings(_env_file=None).studio_env == "prod"
    clean_env.setenv("AUTH_DISABLED", "true")
    with pytest.raises(ConfigError, match="AUTH_DISABLED"):
        load_settings(_env_file=None)


def test_short_jwt_secret_rejected(clean_env: pytest.MonkeyPatch) -> None:
    for key, value in REQUIRED.items():
        clean_env.setenv(key, value)
    clean_env.setenv("API_JWT_SECRET", "too-short")
    with pytest.raises(ConfigError, match="at least 32"):
        load_settings(_env_file=None)


def test_empty_values_are_ignored_and_bad_json_is_explicit(clean_env: pytest.MonkeyPatch) -> None:
    for key, value in REQUIRED.items():
        clean_env.setenv(key, value)
    clean_env.setenv("AGENT_MODELS", "")
    assert load_settings(_env_file=None).agent_models.showrunner
    clean_env.setenv("AGENT_MODELS", "not json")
    with pytest.raises(ConfigError, match="agent_models"):
        load_settings(_env_file=None)
