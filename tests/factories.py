"""Small builders for IR objects used across tests (Moon Laundromat vocabulary)."""

from __future__ import annotations

import uuid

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
