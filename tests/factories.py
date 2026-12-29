"""Small builders for IR objects used across tests (Moon Laundromat vocabulary)."""

from __future__ import annotations

import hashlib
import uuid

from studio_core.config import ProductionConfig
from studio_core.ir import (
    BeatIR,
    CameraSpec,
    DialogueLine,
    EntityRef,
    Framing,
    Placement,
    Predicate,
    SceneIR,
    ShotContract,
    ShotIR,
    StoryIR,
    StoryTime,
)
from studio_core.ir.generation import GenerationUnitIR, ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, Region, SpecReference
from studio_core.providers.base import (
    ResolvedImage,
    ResolvedReference,
    ResolvedReferences,
    ResolvedVideo,
)

MIRA = EntityRef(entity_id=uuid.UUID("00000000-0000-4000-8000-000000000001"), slug="mira")
GUS = EntityRef(entity_id=uuid.UUID("00000000-0000-4000-8000-000000000002"), slug="gus")
LAUNDROMAT = EntityRef(
    entity_id=uuid.UUID("00000000-0000-4000-8000-000000000003"), slug="laundromat"
)
RED_SOCK = EntityRef(entity_id=uuid.UUID("00000000-0000-4000-8000-000000000004"), slug="red-sock")


def story(episode: int = 14, summary: str = "Gus rolls to the lost-and-found bin.") -> StoryIR:
    line = DialogueLine(
        line_id=f"ep{episode}.s1.l1", speaker=MIRA, text="That's the sock!", delivery="whispered"
    )
    beats = [
        BeatIR(
            beat_id=f"ep{episode}.s1.b1",
            purpose="hook",
            summary=summary,
            location=LAUNDROMAT,
            cast=[GUS],
        ),
        BeatIR(
            beat_id=f"ep{episode}.s1.b2",
            purpose="payoff",
            summary="Mira recognises the red sock, now a scarf.",
            location=LAUNDROMAT,
            cast=[MIRA, GUS],
            dialogue=[line],
            proposed_events=[{"type": "PropTransformed", "into_slug": "red-scarf"}],
        ),
    ]
    return StoryIR(
        episode_number=episode,
        title="The Scarf",
        logline="Gus finds the sock lost in episode 3, transformed into a scarf.",
        target_seconds=45,
        scenes=[
            SceneIR(
                scene_id=f"ep{episode}.s1", location=LAUNDROMAT, time_of_day="night", beats=beats
            )
        ],
        threads_paid_off=["lost-sock"],
    )


def shot(n: int = 4, *, duration_s: float = 5.0, episode: int = 14) -> ShotIR:
    return ShotIR(
        shot_id=f"ep{episode}.sh{n:02d}",
        time=StoryTime(episode=episode, scene=1, beat=2, shot=n),
        duration_s=duration_s,
        camera=CameraSpec(framing=Framing.MCU, yaw_deg=-30, move="push_in"),
        location=LAUNDROMAT,
        placements=[Placement(entity=MIRA, mark="counter", action="raises the scarf")],
        dialogue=[
            DialogueLine(line_id=f"ep{episode}.s1.l1", speaker=MIRA, text="That's the sock!")
        ],
        description="Mira holds up the red scarf under the neon light.",
        intent="Recognition, then delight.",
        contract=ShotContract(
            invariants=[
                Predicate(
                    predicate_id=f"ep{episode}.sh{n:02d}.p1",
                    subject=MIRA,
                    kind="condition",
                    value="bandage:left_hand",
                )
            ]
        ),
    )


def generation_unit(duration_s: int = 6, aspect: str = "9:16") -> GenerationUnitIR:
    return GenerationUnitIR(
        unit_id="ep14.uA",
        shot_ids=["ep14.sh01", "ep14.sh02"],
        duration_s=duration_s,
        aspect=aspect,  # type: ignore[arg-type]
        shots=[shot(1, duration_s=2.0), shot(2, duration_s=4.0)],
    )


def resolved_refs(images: int = 2, videos: int = 0) -> ResolvedReferences:
    def item(media: str, i: int) -> ResolvedReference:
        return ResolvedReference(
            item=ReferenceItem(
                asset_id=uuid.uuid4(),
                sha256=f"{i:064x}",
                media=media,  # type: ignore[arg-type]
                role=RefRole.IDENTITY if media == "image" else RefRole.MOTION,
                entity=MIRA if i % 2 == 0 else GUS,
                label=f"{media}-{i}",
                reason="test",
            ),
            url=f"https://cdn.test/{media}/{i}",
        )

    return ResolvedReferences(
        items=[item("image", i) for i in range(images)] + [item("video", i) for i in range(videos)]
    )


# ---------------------------------------------------------------- generation specs (rev. 2)
def asset_uuid(media: str, i: int) -> uuid.UUID:
    """Deterministic asset ids, so request hashes are stable across runs."""
    kind = {"image": 1, "video": 2, "audio": 3, "source": 4, "mask": 5}[media]
    return uuid.UUID(f"00000000-0000-4000-9{kind:03d}-{i:012d}")


def ref_item(
    media: str = "image", i: int = 0, *, entity: EntityRef | None = None, sha: str | None = None
) -> ReferenceItem:
    role = {"image": RefRole.IDENTITY, "video": RefRole.MOTION, "audio": RefRole.VOICE}[media]
    return ReferenceItem(
        asset_id=asset_uuid(media, i),
        sha256=sha or hashlib.sha256(f"{media}-{i}".encode()).hexdigest(),
        media=media,  # type: ignore[arg-type]
        role=role,
        entity=entity or (MIRA if i % 2 == 0 else GUS),
        label=f"{media}-{i}",
        reason="test",
    )


def spec(
    *,
    media: str = "video",
    operator: str = "generate",
    backend_id: str | None = None,
    prompt: str = "Mira @Image1 raises the red scarf; Gus @Image2 watches.",
    images: int = 2,
    videos: int = 0,
    audios: int = 0,
    references: list[ReferenceItem] | None = None,
    params: dict[str, object] | None = None,
    n_outputs: int = 1,
    source: bool = False,
    region: Region | None = None,
    instruction: str = "",
) -> GenerationSpec:
    items = references
    if items is None:
        items = (
            [ref_item("image", i) for i in range(images)]
            + [ref_item("video", i) for i in range(videos)]
            + [ref_item("audio", i) for i in range(audios)]
        )
    default_params: dict[str, object] = (
        {"duration": 6, "ratio": "9:16"} if media == "video" else {"size": "720x1280"}
    )
    return GenerationSpec(
        media=media,  # type: ignore[arg-type]
        operator=operator,  # type: ignore[arg-type]
        backend_id=backend_id or f"fake.{media}",
        prompt=prompt,
        references=[SpecReference(item=item, source="auto", scope="approved") for item in items],
        params=default_params if params is None else params,
        n_outputs=n_outputs,
        source_asset_id=asset_uuid("source", 0) if source else None,
        region=region,
        instruction=instruction,
    )


def source_video(duration_s: float = 6.0, width: int = 720, height: int = 1280) -> ResolvedVideo:
    return ResolvedVideo(
        asset_id=asset_uuid("source", 0),
        sha256=hashlib.sha256(b"source-video").hexdigest(),
        url="https://cdn.test/source.mp4",
        duration_s=duration_s,
        width=width,
        height=height,
        fps=24,
    )


def source_image(width: int = 720, height: int = 1280) -> ResolvedImage:
    return ResolvedImage(
        asset_id=asset_uuid("source", 0),
        sha256=hashlib.sha256(b"source-image").hexdigest(),
        url="https://cdn.test/source.png",
        width=width,
        height=height,
    )


def resolve(
    s: GenerationSpec,
    *,
    source: ResolvedVideo | ResolvedImage | None = None,
    mask: ResolvedImage | None = None,
) -> ResolvedReferences:
    """The spec's references with test URLs, as the resolver will produce them."""
    if source is None and s.source_asset_id is not None:
        source = source_image() if s.media == "image" else source_video()
    return ResolvedReferences(
        items=[
            ResolvedReference(
                item=r.item,
                url=f"https://cdn.test/{r.item.asset_id}",
                duration_s=None if r.item.media == "image" else 4.0,
            )
            for r in s.references
        ],
        source=source,
        mask=mask,
    )


def grouping(config: ProductionConfig, shots: int) -> ProductionConfig:
    """The production's settings with this many shots in a clip."""
    return config.model_copy(update={"units": config.units.model_copy(update={"max_shots": shots})})
