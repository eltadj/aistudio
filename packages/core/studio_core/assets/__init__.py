"""Content-addressed assets and the object store (docs/plan.md, sections 4, 7 and 16)."""

from studio_core.assets.capsules import (
    CAPSULE_ROLES,
    Actor,
    CapsuleRole,
    CapsuleService,
    CapsuleStatus,
)
from studio_core.assets.embeddings import (
    EMBEDDING_DIM,
    FakeEmbedder,
    FingerprintEmbedder,
    ImageEmbedder,
    ModalEmbedder,
)
from studio_core.assets.index import Match, ReferenceIndex, yaw_distance
from studio_core.assets.outputs import store_outputs
from studio_core.assets.service import (
    ASSET_KINDS,
    AssetKind,
    AssetService,
    StoredAsset,
    UploadTicket,
    infer_kind,
    normalize_mime,
    storage_key,
)
from studio_core.assets.storage import ObjectInfo, ObjectStore, PresignedUpload, S3ObjectStore

__all__ = [
    "ASSET_KINDS",
    "CAPSULE_ROLES",
    "EMBEDDING_DIM",
    "Actor",
    "AssetKind",
    "AssetService",
    "CapsuleRole",
    "CapsuleService",
    "CapsuleStatus",
    "FakeEmbedder",
    "FingerprintEmbedder",
    "ImageEmbedder",
    "Match",
    "ModalEmbedder",
    "ObjectInfo",
    "ObjectStore",
    "PresignedUpload",
    "ReferenceIndex",
    "S3ObjectStore",
    "StoredAsset",
    "UploadTicket",
    "infer_kind",
    "normalize_mime",
    "storage_key",
    "store_outputs",
    "yaw_distance",
]
