"""M7-04: a change of the canon beside what was true until then, and the threads of a story."""

from __future__ import annotations

import uuid

from studio_core.ir import story_pos
from studio_core.ledger.diff import diff
from studio_core.ledger.events import (
    CoreAttributeSet,
    EntityCreated,
    EventOp,
    Moved,
    OutfitChanged,
    Retcon,
    ThreadOpened,
    ThreadPaidOff,
)
from studio_core.storymap import threads_of, told
from tests.unit.test_projections import GUS, LAUNDROMAT, MIRA, genesis, stored

LETTER = ThreadOpened(thread_id="letter", setup="Who wrote the letter?")


def op(episode: int, subject: uuid.UUID | None, event: object) -> EventOp:
    return EventOp(subject_id=subject, story_pos=story_pos(episode), event=event)  # type: ignore[arg-type]


def test_a_change_stands_beside_the_last_thing_said_before_it_in_the_story() -> None:
    canon = [
        *genesis(),
        stored(5, story_pos(2), MIRA, OutfitChanged(outfit_slug="raincoat")),
        stored(6, story_pos(9), MIRA, OutfitChanged(outfit_slug="pyjamas")),
        stored(7, story_pos(3), GUS, OutfitChanged(outfit_slug="apron")),
        stored(8, story_pos(1), None, LETTER),
    ]
    changes = diff(
        [
            op(6, None, ThreadPaidOff(thread_id="letter", payoff="Gus did.")),
            op(5, MIRA, OutfitChanged(outfit_slug="uniform")),
            op(5, MIRA, Moved(location_id=LAUNDROMAT)),
            op(5, MIRA, CoreAttributeSet(attr="eyes", value="brown")),
            op(5, MIRA, CoreAttributeSet(attr="hair", value="red")),
        ],
        canon,
    )

    outfit, moved, eyes, hair, letter = changes  # in story order
    assert (outfit.before, outfit.since) == (OutfitChanged(outfit_slug="raincoat"), story_pos(2))
    assert (moved.before, moved.since) == (None, None)  # nothing said where Mira was
    # What a character enters the canon with is in its creation.
    assert (eyes.before, eyes.since) == (CoreAttributeSet(attr="eyes", value="green"), 0)
    assert hair.before is None
    assert (letter.before, letter.since) == (LETTER, story_pos(1))


def test_a_retcon_shows_what_it_replaces_and_a_replaced_event_is_no_longer_true() -> None:
    coat = stored(5, story_pos(2), MIRA, OutfitChanged(outfit_slug="raincoat"))
    cape = stored(6, story_pos(3), MIRA, OutfitChanged(outfit_slug="cape"))
    mistake = stored(7, story_pos(3), None, Retcon(supersedes=cape.id, reason="A mistake"))
    [again] = diff([op(4, MIRA, OutfitChanged(outfit_slug="apron"))], [coat, cape, mistake])
    assert again.before == coat.event

    [retcon] = diff([op(4, None, Retcon(supersedes=coat.id, reason="Never happened"))], [coat])
    assert (retcon.before, retcon.since) == (coat.event, story_pos(2))
    [birth] = diff([op(0, GUS, EntityCreated(kind="character", slug="g", name="G"))], genesis())
    assert birth.before is None


def test_a_thread_stays_open_until_the_canon_closes_it() -> None:
    canon = [
        stored(1, story_pos(1), None, LETTER),
        stored(2, story_pos(2), None, ThreadOpened(thread_id="sock", setup="Where is the sock?")),
        stored(3, story_pos(3), None, ThreadPaidOff(thread_id="sock", payoff="In dryer 7.")),
    ]
    soon = [
        stored(4, story_pos(4), None, ThreadPaidOff(thread_id="letter", payoff="Gus did.")),
        stored(5, story_pos(4), None, ThreadOpened(thread_id="key", setup="A key to what?")),
    ]
    letter, key, sock = threads_of(told(canon, soon))
    # An episode being made will close it: until it is published, the thread is open.
    assert (letter.open, letter.payoff) == (True, "Gus did.")
    assert letter.closed is not None
    assert letter.closed.planned
    assert (key.open, key.opened.planned, key.closed) == (True, True, None)
    assert (sock.open, sock.payoff) == (False, "In dryer 7.")
