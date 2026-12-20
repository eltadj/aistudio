"""scripts/preflight.py: the pure checks (CORS rules, settings, providers); M8-07a."""

from __future__ import annotations

from collections.abc import Iterator
from types import ModuleType

import pytest

from tests.conftest import ROOT, make_settings


@pytest.fixture
def preflight(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import preflight

    yield preflight


CONSOLE = "https://studio.example.app"
R2_RULES = [
    {
        "AllowedOrigins": [CONSOLE],
        "AllowedMethods": ["GET", "HEAD", "PUT"],
        "AllowedHeaders": [
            "content-type",
            "x-amz-meta-sha256",
            "x-amz-meta-kind",
            "x-amz-meta-bytes",
            "range",
        ],
    }
]


def test_the_cors_template_lets_the_console_upload_and_read(preflight: ModuleType) -> None:
    import json

    rules = json.loads((ROOT / "infra/deploy/r2-cors.json").read_text())
    origin = rules[0]["AllowedOrigins"][0]
    assert preflight.cors_allows(rules, origin, "PUT", preflight.UPLOAD_HEADERS)
    assert preflight.cors_allows(rules, origin, "GET")
    assert rules[0]["AllowedHeaders"][:4] == R2_RULES[0]["AllowedHeaders"][:4]


def test_cors_rules_are_matched_by_origin_method_and_headers(preflight: ModuleType) -> None:
    allows = preflight.cors_allows
    assert allows(R2_RULES, CONSOLE, "PUT", preflight.UPLOAD_HEADERS)
    assert allows(R2_RULES, CONSOLE, "get")
    assert not allows(R2_RULES, "https://elsewhere.app", "GET")
    assert not allows(R2_RULES, CONSOLE, "DELETE")
    assert not allows(R2_RULES, CONSOLE, "PUT", {"content-type", "x-amz-meta-other"})
    wildcard = [
        {
            "AllowedOrigins": ["https://*.vercel.app"],
            "AllowedMethods": ["PUT"],
            "AllowedHeaders": ["*"],
        }
    ]
    assert allows(wildcard, "https://studio-git-main.vercel.app", "PUT", preflight.UPLOAD_HEADERS)


def test_cors_checks_fail_without_rules_or_for_a_missing_origin(preflight: ModuleType) -> None:
    [none] = preflight.cors_checks(None, [CONSOLE])
    assert none.level == "fail" and "no CORS rules" in none.detail
    good, bad = preflight.cors_checks(R2_RULES, [CONSOLE, "https://other.app"])
    assert good.level == "ok"
    assert bad.level == "fail" and "PUT with upload headers, GET" in bad.detail


def test_without_keys_the_lab_has_no_real_model(preflight: ModuleType) -> None:
    checks = {c.name: c for c in preflight.provider_checks(make_settings(studio_env="prod"))}
    assert checks["image models"].level == "fail"
    assert checks["video models"].level == "fail"
    assert checks["voice models"].level == "warn"
    assert checks["claude"].level == "fail"
    assert checks["identity embedder"].level == "warn"


def test_with_the_keys_the_first_listed_model_is_the_default(preflight: ModuleType) -> None:
    settings = make_settings(
        studio_env="prod",
        meta_model_api_key="meta-test",
        anthropic_api_key="anthropic-test",
        elevenlabs_api_key="eleven-test",
        modal_token_id="id-test",
        modal_token_secret="secret-test",
    )
    checks = {c.name: c for c in preflight.provider_checks(settings)}
    assert {c.level for c in checks.values()} == {"ok"}
    assert checks["image models"].detail.startswith("meta.muse-image-2")
    assert checks["video models"].detail.startswith("meta.muse-video-2")
    assert "fake" not in checks["video models"].detail


def test_settings_checks_warn_outside_production(preflight: ModuleType) -> None:
    [env, url] = preflight.settings_checks(make_settings())
    assert env.level == "warn" and url.level == "warn"
    prod = preflight.settings_checks(
        make_settings(studio_env="prod", s3_endpoint_url="https://acct.r2.cloudflarestorage.com")
    )
    assert [c.level for c in prod] == ["ok", "ok"]


def test_the_report_fails_only_on_failures(
    preflight: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    ok, warn, fail = preflight.ok("a", "fine"), preflight.warn("b", "hm"), preflight.fail("c", "no")
    assert preflight.report([ok, warn]) == 0
    assert preflight.report([ok, warn, fail]) == 1
    assert "1 ok, 1 warning(s), 1 failure(s)" in capsys.readouterr().out
