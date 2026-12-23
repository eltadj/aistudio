"""M4-02: the canon becomes checkable predicates on the shots. Acceptance: Mira's bandage on
her left hand is a predicate of every shot she appears in."""

from __future__ import annotations

import uuid

from studio_core.compiler.contracts import (
    condition_words,
    derive_contract,
    derive_contracts,
    is_derived,
)
from studio_core.ir import DialogueLine, Placement, Predicate, ShotContract, ShotIR, story_pos
from studio_core.ledger.projections import ActiveCondition, EntityState, WorldState
from studio_core.stages.model import Placed
from tests.factories import GUS, LAUNDROMAT, MIRA, RED_SOCK, shot


def world(**mira: object) -> WorldState:
    return WorldState(
        entities={
            MIRA.entity_id: EntityState(
                entity_id=MIRA.entity_id, exists=True, kind="character", slug="mira", **mira
            ),
            GUS.entity_id: EntityState(
                entity_id=GUS.entity_id, exists=True, kind="creature", slug="gus"
            ),
            RED_SOCK.entity_id: EntityState(
                entity_id=RED_SOCK.entity_id,
                exists=True,
                kind="prop",
                slug="red-sock",
                holder_id=MIRA.entity_id,
            ),
        }
    )


BANDAGE = ActiveCondition(condition="bandage", body_part="hand", side="left", since_pos=1)
SCAR = ActiveCondition(condition="old-scar", body_part="upper arm", visible=False, since_pos=1)
WET = ActiveCondition(condition="wet", since_pos=1)


def bare(n: int, *who: object, dialogue: list[DialogueLine] | None = None) -> ShotIR:
    return shot(n).model_copy(
        update={
            "placements": [Placement(entity=e) for e in who],  # type: ignore[arg-type]
            "dialogue": dialogue or [],
            "contract": ShotContract(),
        }
    )


def test_the_bandage_is_on_every_shot_mira_appears_in() -> None:
    shots = [bare(1, GUS), bare(2, MIRA), bare(3, MIRA, GUS), bare(4)]
    out = derive_contracts(
        shots, lambda pos: world(conditions=(BANDAGE, SCAR, WET), outfit="yellow-raincoat")
    )
    bandaged = [
        [p.predicate_id for p in s.contract.invariants if p.value == "bandage:left_hand"]
        for s in out
    ]
    assert bandaged == [
        [],
        ["ep14.sh02.auto.mira.condition.bandage:left_hand"],
        ["ep14.sh03.auto.mira.condition.bandage:left_hand"],
        [],
    ]
    assert [(p.kind, p.value) for p in out[1].contract.invariants] == [
        ("present", ""),
        ("wears", "yellow-raincoat"),
        ("condition", "bandage:left_hand"),  # the hidden scar is not checked
        ("condition", "wet"),
        ("holds", "red-sock"),
    ]
    assert out[3].contract == ShotContract()
    assert out[0].model_copy(update={"contract": ShotContract()}) == shots[0]


def test_the_state_is_the_one_of_the_shots_time() -> None:
    """The bandage arrives between the third and the fourth shot."""
    asked: list[int] = []

    def states(pos: int) -> WorldState:
        asked.append(pos)
        return world(conditions=(BANDAGE,) if pos >= story_pos(14, 1, 2, 4) else ())

    out = derive_contracts([bare(3, MIRA), bare(4, MIRA)], states)
    assert [any(p.kind == "condition" for p in s.contract.invariants) for s in out] == [False, True]
    assert asked == [story_pos(14, 1, 2, 3), story_pos(14, 1, 2, 4)]


def test_a_held_prop_matters_most_when_the_shot_shows_it() -> None:
    hidden, shown = derive_contracts([bare(1, MIRA), bare(2, MIRA, RED_SOCK)], lambda pos: world())
    holds = [[p for p in s.contract.invariants if p.kind == "holds"] for s in (hidden, shown)]
    assert [(p.subject, p.value, p.severity) for (p,) in holds] == [
        (MIRA, "red-sock", "low"),
        (MIRA, "red-sock", "high"),
    ]


def test_lines_are_checked_at_the_end_and_added_predicates_stay() -> None:
    line = DialogueLine(line_id="ep14.s1.l1", speaker=MIRA, text="That's the sock!")
    mine = Predicate(predicate_id="ep14.sh01.p1", subject=GUS, kind="absent")
    start = bare(1, MIRA, dialogue=[line]).model_copy(
        update={"contract": ShotContract(pre=[mine], invariants=[mine], post=[mine])}
    )
    once = derive_contracts([start], lambda pos: world(outfit="yellow-raincoat"))
    twice = derive_contracts(once, lambda pos: world())  # the raincoat is gone since
    (out,) = twice
    assert [(p.predicate_id, p.value) for p in out.contract.post] == [
        ("ep14.sh01.auto.mira.says.ep14.s1.l1", "That's the sock!"),
        ("ep14.sh01.p1", ""),
    ]
    assert [p.kind for p in out.contract.invariants] == ["present", "holds", "absent"]
    assert out.contract.pre == [mine]
    assert not is_derived(out, mine) and is_derived(out, out.contract.post[0])


def test_an_entity_the_ledger_does_not_know_is_only_asked_to_be_there() -> None:
    stranger = LAUNDROMAT.model_copy(update={"entity_id": uuid.uuid4(), "slug": "stranger"})
    (out,) = derive_contracts([bare(1, stranger)], lambda pos: world())
    assert [p.kind for p in out.contract.invariants] == ["present"]


def test_a_view_of_the_stage_says_who_is_where_when_the_shot_opens() -> None:
    """M9-03: two people far enough apart have a left and a right."""

    def seen(ref: object, mark: str, x: float) -> Placed:
        return Placed(entity_id=ref.entity_id, slug=ref.slug, mark=mark, x=x, top=0.2, bottom=0.9)  # type: ignore[attr-defined]

    shot = bare(1).model_copy(
        update={
            "placements": [
                Placement(entity=GUS, mark="Bac"),
                Placement(entity=MIRA, mark="porte "),
                Placement(entity=RED_SOCK, mark="Sol"),
            ]
        }
    )
    view = [seen(GUS, "Bac", 0.7), seen(MIRA, "Porte", 0.2), seen(RED_SOCK, "Sol", 0.75)]
    contract = derive_contract(shot, world(), view, apart=0.12)
    assert [(p.kind, p.subject, p.value, p.severity) for p in contract.pre] == [
        ("at_mark", MIRA, "Porte", "medium"),
        ("at_mark", GUS, "Bac", "medium"),
        ("at_mark", RED_SOCK, "Sol", "medium"),
        ("left_of", MIRA, "gus", "high"),  # Gus and the sock are too close to have a side
    ]
    # Read again without a view, nothing of it stays.
    again = derive_contract(shot.model_copy(update={"contract": contract}), world())
    assert again.pre == []
    # Mira has moved to another mark since, and Gus is out of the picture.
    moved = [seen(MIRA, "Comptoir", 0.2), seen(GUS, "Bac", 1.3)]
    assert derive_contract(shot, world(), moved, apart=0.12).pre == []


def test_a_condition_in_plain_words() -> None:
    assert condition_words("bandage:left_hand") == "bandage on the left hand"
    assert condition_words("wet") == "wet"
    assert condition_words("old-scar:upper_arm") == "old scar on the upper arm"
