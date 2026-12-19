"""M2-01: MIME handling and content addresses."""

from __future__ import annotations

import pytest

from studio_core.assets import ASSET_KINDS, infer_kind, normalize_mime, storage_key
from studio_core.assets.service import extension
from studio_core.config import load_assets_config
from studio_core.db import models
from studio_core.errors import InvalidInput
from tests.conftest import ROOT

SHA = "ab" + "cd" + "0" * 60


def test_asset_kinds_match_the_ddl() -> None:
    assert ASSET_KINDS == models.ASSET_KINDS


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("image/png", "image/png"),
        ("Image/PNG; charset=binary", "image/png"),
        (" video/mp4 ", "video/mp4"),
    ],
)
def test_normalize_mime(raw: str, expected: str) -> None:
    assert normalize_mime(raw) == expected


@pytest.mark.parametrize("raw", ["", "png", "image/", "/png", "image/png/x", "image/p ng"])
def test_normalize_mime_rejects_garbage(raw: str) -> None:
    with pytest.raises(InvalidInput):
        normalize_mime(raw)


@pytest.mark.parametrize(
    ("mime", "kind"),
    [
        ("image/png", "image"),
        ("video/mp4", "video"),
        ("audio/wav", "audio"),
        ("text/markdown", "text"),
        ("application/json", "json"),
        ("model/gltf-binary", "mesh"),
    ],
)
def test_infer_kind_from_mime(mime: str, kind: str) -> None:
    assert infer_kind(mime) == kind


def test_explicit_kind_wins_and_is_checked() -> None:
    assert infer_kind("application/octet-stream", "splat") == "splat"
    assert infer_kind("application/json", "timeline") == "timeline"
    with pytest.raises(InvalidInput):
        infer_kind("application/octet-stream")
    with pytest.raises(InvalidInput):
        infer_kind("image/png", "picture")


def test_storage_key_is_the_content_address() -> None:
    assert storage_key(SHA, "image/jpeg") == f"cas/sha256/ab/cd/{SHA}.jpg"
    assert storage_key(SHA, "model/gltf-binary").endswith(".glb")
    assert extension("application/x-unknown-thing") == "bin"


def test_assets_config_is_loaded_from_yaml() -> None:
    config = load_assets_config(ROOT / "config")
    assert 0 < config.max_upload_bytes <= 5 * 1024**3


def test_capsule_roles_match_the_ddl_and_all_have_asset_kinds() -> None:
    from studio_core.assets import CAPSULE_ROLES
    from studio_core.assets.capsules import ROLE_KINDS, TRANSITIONS

    assert CAPSULE_ROLES == models.CAPSULE_ROLES
    assert set(ROLE_KINDS) == set(CAPSULE_ROLES)
    assert all(kinds <= set(ASSET_KINDS) for kinds in ROLE_KINDS.values())
    assert set(TRANSITIONS) == set(models.CAPSULE_STATUSES)
