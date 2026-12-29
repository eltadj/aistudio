"""`plan_references`: the images and voices sent with a unit (docs/plan.md 11, rules-1;
ticket M4-04).

The Lab proposes references for a prompt; here the story knows more: what each person wears at
that moment, what shows on them, where the camera looks from, the time of day, who speaks. The
hard constraints come first, in this order:

1. each person, the one on screen the longest first: the official image in their outfit, the
   view closest to the camera, the detail of each visible condition (a bandage, a scar);
2. each prop shown: its official image;
3. the place: its plates in the light of the scene, or its official image;
4. the last frame of the clip this one carries on from, and the view of the stage a person gave
   to a shot, until its key image is drawn on it;
5. the style image of the universe.

Then the best other images by score, keeping a margin free, never a second outfit; then one
voice per speaker. A person's overrides come last: they may break the margin, never the
model's limits. The planning is pure and always gives the same package for the same input.

The key images of the storyboard are what a person validated: each shot opens on its own
(rules-2, ST-37, ADR 0022). When every shot has one, they are the only images sent, with the voice
of each speaker: everybody is drawn there in their set, and a drawing on a plain background sent
beside it would have the model put them together again. The creator chose that way blind, among
eight (ST-43). What a person added still goes, unless the key image was drawn from it. A shot
without its key image needs the usual references; the key images there are go first, and nothing
pushes them out. In rules-1, which the clips filmed before keep, they came last and gave the
framing only.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal
from uuid import UUID

from studio_core.assets.index import yaw_distance
from studio_core.compiler.lowering import normalise_yaw
from studio_core.config import LabReferencesConfig, UnitReferencesConfig
from studio_core.ir.generation import GenerationUnitIR, ReferencePackage
from studio_core.ir.lab import ReferenceOverride, SpecReference
from studio_core.ir.shot import Placement, ShotIR
from studio_core.lab.references import (
    FILL_ROLES,
    IN_SET_REASON,
    PERSON_KINDS,
    Candidate,
    Limits,
    MentionedEntity,
    Picker,
    Problem,
    Scope,
    apply_overrides,
    by_outfit,
    check_limits,
    front_first,
    in_set,
    in_their_set,
    usual_outfit,
)
from studio_core.ledger.projections import ActiveCondition

PLANNER_VERSION = "rules-3"
# The same images, asked for with the length of the shot instead of that of the clip (TM-05).
RULES_2 = "rules-2"
# The storyboard's images, and the clips filmed before their key image opened them (ST-37).
RULES_1 = "rules-1"
TimeOfDay = Literal["dawn", "day", "dusk", "night"]

# Where somebody looks in the frame, as the side of them the camera sees (0 = their face,
# -90 = their left profile), before the camera turns around them.
_FACING: dict[str, int] = {"camera": 0, "left": -90, "right": 90, "away": 180, "other": 0}


def opens_on_key_images(planner_version: str) -> bool:
    """Whether the shots of a clip planned this way open on their key image. A clip already filmed
    another way keeps its request: nothing the studio learns makes it ask for it again."""
    return planner_version != RULES_1 and not planner_version.startswith("learned-1:")


def tells_the_length(planner_version: str) -> bool:
    """Whether a clip planned this way is told how long it really is: the way clips are asked for
    now. One already filmed keeps its request, which only knew the length of its shot (TM-05)."""
    return (
        opens_on_key_images(planner_version)
        and planner_version != RULES_2
        and not planner_version.startswith("learned-2:")
    )


@dataclass(frozen=True, slots=True)
class UnitMember:
    """An entity a unit shows or hears, in the state the ledger gives it at that time."""

    entity: MentionedEntity  # its items are those of the capsule version in force
    outfit: str | None = None
    conditions: tuple[ActiveCondition, ...] = ()  # the visible ones


@dataclass(frozen=True)
class UnitReferencePlan:
    references: list[SpecReference]
    problems: list[Problem]
    dropped: list[str] = field(default_factory=list)
    planner_version: str = PLANNER_VERSION

    @property
    def package(self) -> ReferencePackage:
        return ReferencePackage(
            items=[r.item for r in self.references],
            planner_version=self.planner_version,
            dropped=self.dropped,
        )

    @property
    def blocking(self) -> bool:
        return any(p.blocking for p in self.problems)


def seen_from(shot: ShotIR, placement: Placement) -> int:
    """The side of somebody a shot shows, as `capsule_items.view_yaw` counts it."""
    return round(normalise_yaw(shot.camera.yaw_deg + _FACING[placement.facing]))


def view_words(yaw: int | None) -> str:
    """An angle in words ("three-quarter left view"), for the label of a reference."""
    if yaw is None:
        return "reference"
    side, turn = ("left" if yaw < 0 else "right"), abs(yaw)
    if turn <= 22:
        return "front view"
    if turn <= 67:
        return f"three-quarter {side} view"
    if turn <= 112:
        return f"{side} profile"
    return f"three-quarter back view, {side} side" if turn <= 157 else "back view"


def plan_references(
    unit: GenerationUnitIR,
    members: Mapping[UUID, UnitMember],
    *,
    time_of_day: TimeOfDay,
    limits: Limits,
    config: LabReferencesConfig,
    rules: UnitReferencesConfig,
    style: Sequence[SpecReference] = (),
    previous: SpecReference | None = None,
    sketches: Sequence[SpecReference] = (),
    stage_views: Sequence[SpecReference] = (),
    framed: bool = True,
    drawn_from: frozenset[UUID] = frozenset(),
    said: Mapping[UUID, SpecReference] | None = None,
    overrides: Sequence[ReferenceOverride] = (),
    scopes: Mapping[UUID, Scope] | None = None,
    planner_version: str = PLANNER_VERSION,
) -> UnitReferencePlan:
    """The references of a unit, in the order that fixes @Image1, @Image2, @Audio1…

    `members` holds everything the unit places, says or is set in. `previous` is the last
    frame of the clip before, when this one carries on from it, `sketches` the key images of its
    shots, `stage_views` what the cameras of the stage see for those that have none.
    `framed`: the key images have the shape of the clip, which takes that of an image sent alone.
    `drawn_from`: the images they were drawn from. `said`: how the storyboard says a line of each
    speaker, for those who have no voice of their own (None: too early to know, the storyboard
    says its lines after its images). `config` may be a way the studio learns
    (`planner_version` says which, M9-06): it changes only how the room left by the hard
    constraints is filled."""
    opens = opens_on_key_images(planner_version)
    if opens:
        gone = {o.target_asset_id for o in overrides if o.op == "remove"}
        sketches = [s for s in sketches if s.item.asset_id not in gone]
        if framed and sketches and len(sketches) == len(unit.shots):
            alone = [*([previous] if previous is not None else []), *sketches]
            since = _since(overrides, alone, drawn_from)
            plan = _on_key_images(unit, members, limits, alone, said, since, scopes or {})
            # Nothing learned chose them; only how the clip is told its length is kept.
            now = PLANNER_VERSION if tells_the_length(planner_version) else RULES_2
            return replace(plan, planner_version=now)
    problems: list[Problem] = []
    dropped: list[str] = []
    time_on_screen: dict[UUID, float] = {}
    angles: dict[UUID, list[tuple[int, float]]] = {}
    for shot in unit.shots:
        for placement in shot.placements:
            eid = placement.entity.entity_id
            time_on_screen[eid] = time_on_screen.get(eid, 0) + shot.duration_s
            angles.setdefault(eid, []).append((seen_from(shot, placement), shot.duration_s))
    order = {eid: n for n, eid in enumerate(time_on_screen)}
    placed = sorted(
        (members[eid] for eid in time_on_screen if eid in members),
        key=lambda m: (
            -time_on_screen[m.entity.ref.entity_id],
            order[m.entity.ref.entity_id],
        ),
    )
    people = [m for m in placed if m.entity.kind in PERSON_KINDS]
    things = [
        m for m in placed if m.entity.kind not in PERSON_KINDS and m.entity.kind != "location"
    ]
    place = members.get(unit.shots[0].location.entity_id)

    picker = Picker(limits=limits)
    worn = {m.entity.ref.entity_id: _worn(m, problems) for m in people}
    picker.outfits = {eid: outfit for eid, outfit in worn.items() if outfit}

    def of_look(member: UnitMember) -> list[Candidate]:
        """The images of somebody in what they wear; in their usual look, nothing else."""
        outfit = worn.get(member.entity.ref.entity_id)
        images = _images(member)
        if outfit is None:
            return [i for i in images if i.outfit is None]
        return by_outfit(images, outfit)

    # 1. The people.
    for member in people:
        entity, eid = member.entity, member.entity.ref.entity_id
        images, look = _images(member), of_look(member)
        if not images:
            problems.append(
                Problem(
                    "no_references",
                    f"{entity.name} n’a aucune image de référence dans le canon à ce moment",
                    entity_id=eid,
                )
            )
            continue
        anchors = front_first(i for i in look if i.is_anchor) or front_first(
            i for i in images if i.is_anchor and i.outfit is None
        )
        if anchors:
            front = anchors[0].view_yaw in (None, 0)
            picker.take(
                entity,
                anchors[0],
                label=f"{entity.name}, {'front anchor' if front else 'anchor'}",
                reason="référence officielle de face" if front else "référence officielle",
            )
        else:
            problems.append(
                Problem(
                    "no_anchor",
                    f"{entity.name} n’a pas de référence officielle",
                    entity_id=eid,
                )
            )
        views = [
            i
            for i in look
            if i.view_yaw is not None
            and i.capsule_role in ("anchor", "view", "outfit")
            and not picker.has(i.asset_id)
        ]
        # A clip made from references takes somebody drawn in a set first (ST-41).
        drawn = [
            i
            for i in views
            if opens and in_set(i, config) and _off(i, angles[eid])[0] <= config.near_view_deg
        ]
        if views:
            view = min(drawn or views, key=lambda i: (*_off(i, angles[eid]), *_tie(i)))
            picker.take(
                entity,
                view,
                label=f"{entity.name}, {view_words(view.view_yaw)}"
                + (f", in the outfit {view.outfit}" if view.outfit else "")
                + (", in a set" if drawn else ""),
                reason=IN_SET_REASON if drawn else "vue la plus proche de la caméra",
            )
        elif outfit := worn[eid]:  # the outfit goes along, whatever its angle
            for item in front_first(i for i in look if i.outfit == outfit)[:1]:
                picker.take(
                    entity,
                    item,
                    label=f"{entity.name}, in the outfit {outfit}",
                    reason=f"tenue {outfit}",
                )
        for condition in member.conditions:
            words = condition.condition.replace("-", " ").replace("_", " ").casefold()
            details = [
                i
                for i in images
                if i.capsule_role == "detail"
                and any(words in t.replace("-", " ").casefold() for t in i.tags)
            ]
            if not details:
                problems.append(
                    Problem(
                        "no_detail",
                        f"« {words} » se voit sur {entity.name}, sans image de détail : seul le "
                        "texte le dira au modèle",
                        entity_id=eid,
                    )
                )
                continue
            picker.take(
                entity,
                front_first(details)[0],
                label=f"{entity.name}, detail: {words}",
                reason=f"détail visible : {words}",
            )

    # 2. The props.
    for member in things:
        entity = member.entity
        images = _images(member)
        best = front_first(i for i in images if i.is_anchor) or front_first(images)
        if best:
            picker.take(
                entity, best[0], label=f"{entity.name}, anchor", reason="référence officielle"
            )
        else:
            problems.append(
                Problem(
                    "no_references",
                    f"{entity.name} n’a aucune image de référence dans le canon à ce moment",
                    entity_id=entity.ref.entity_id,
                )
            )

    # 3. The place.
    light = rules.lighting[time_of_day]
    if place is not None:
        entity = place.entity
        images = _images(place)
        plates = [i for i in images if i.capsule_role == "plate"]
        chosen = (
            front_first(i for i in plates if i.lighting == light)
            + front_first(i for i in plates if i.lighting is None)
            + front_first(i for i in images if i.is_anchor)
        )
        # Its light when it is known, else its official image: never the light of another hour.
        for item in list(dict.fromkeys(chosen))[: rules.plates]:
            lit = item.lighting == light and item.capsule_role == "plate"
            picker.take(
                entity,
                item,
                label=f"{entity.name}, " + (f"{light} light" if lit else "the place"),
                reason=f"plaque du lieu, {_LIGHTS.get(light, light)}" if lit else "image du lieu",
            )
        if not chosen:
            problems.append(
                Problem(
                    "no_references",
                    f"{entity.name} n’a aucune image de référence dans le canon à ce moment",
                    entity_id=entity.ref.entity_id,
                )
            )

    # 4 and 5. What came before, the views of the stage a person chose, and the style.
    if previous is not None:
        picker.chosen.append(previous)
    picker.chosen += stage_views
    for ref in style:
        if not picker.has(ref.item.asset_id):
            picker.chosen.append(ref)
    before = list(picker.chosen)
    kept = len(sketches) if opens else 0
    while picker.count("image") > max(0, limits.images - kept) and picker.drop_one("image"):
        pass
    for ref in before:
        if ref not in picker.chosen:
            dropped.append(f"{ref.item.label}: no room")
    if dropped:
        problems.append(
            Problem(
                "dropped",
                f"{len(dropped)} référence(s) écartée(s) : le modèle prend {limits.images} images "
                "au plus",
            )
        )

    room = limits.images - config.margin
    if opens and sketches:
        first = [previous] if previous is not None and previous in picker.chosen else []
        picker.chosen = [*first, *sketches, *(r for r in picker.chosen if r not in first)]
    elif not opens:
        for ref in sketches:
            if picker.count("image") < limits.images:
                picker.chosen.append(ref)
            else:
                dropped.append(f"{ref.item.label}: no room")

    # Complement by score, the margin left free, dealt in turn between those on screen.
    shown = [*people, *things, *([place] if place else [])]
    _complete(picker, shown, of_look, angles, light, config, room, sets_first=opens)

    _voices(picker, unit, members, limits, problems, dropped, said)
    references = _overridden(picker.chosen, overrides, scopes or {})
    problems += check_limits(references, limits, [m.entity for m in members.values()])
    return UnitReferencePlan(
        references=references, problems=problems, dropped=dropped, planner_version=planner_version
    )


def _on_key_images(
    unit: GenerationUnitIR,
    members: Mapping[UUID, UnitMember],
    limits: Limits,
    pictures: Sequence[SpecReference],
    said: Mapping[UUID, SpecReference] | None,
    overrides: Sequence[ReferenceOverride],
    scopes: Mapping[UUID, Scope],
) -> UnitReferencePlan:
    """The key image of every shot, after the image the clip carries on from, the voice of
    whoever speaks, and what a person added since the drawing. No room is left to fill, so
    nothing learned changes it: it is always done by the rules."""
    picker = Picker(limits=limits)
    picker.chosen = [*pictures]
    problems: list[Problem] = []
    dropped: list[str] = []
    _voices(picker, unit, members, limits, problems, dropped, said)
    references = _overridden(picker.chosen, overrides, scopes)
    problems += check_limits(references, limits, [m.entity for m in members.values()])
    return UnitReferencePlan(references=references, problems=problems, dropped=dropped)


def _since(
    overrides: Sequence[ReferenceOverride],
    pictures: Sequence[SpecReference],
    drawn_from: frozenset[UUID],
) -> list[ReferenceOverride]:
    """The changes the drawing does not show yet, and those about the pictures themselves."""
    held = {r.item.asset_id for r in pictures}
    return [
        o
        for o in overrides
        if o.item is None or o.item.asset_id not in drawn_from or o.target_asset_id in held
    ]


def _voices(
    picker: Picker,
    unit: GenerationUnitIR,
    members: Mapping[UUID, UnitMember],
    limits: Limits,
    problems: list[Problem],
    dropped: list[str],
    said: Mapping[UUID, SpecReference] | None = None,
) -> None:
    """One voice per speaker: their own, else the one the storyboard gave them (`said`). Left to
    invent one, the model would give them another voice at each clip."""
    speakers = dict.fromkeys(line.speaker.entity_id for s in unit.shots for line in s.dialogue)
    for eid in speakers:
        speaker = members.get(eid)
        if speaker is None:
            continue
        entity = speaker.entity
        voices = sorted(
            (i for i in entity.items if i.media == "audio" and i.capsule_role == "voice"),
            key=lambda i: (i.created_at, str(i.asset_id)),
        )
        heard = (said or {}).get(eid)
        if not voices and heard is None:
            problems.append(
                Problem(
                    "no_voice",
                    f"{entity.name} n’a pas de voix approuvée : "
                    + (
                        "ses clips garderont sa voix du storyboard"
                        if said is None
                        else "le modèle en inventera une"
                    ),
                    entity_id=eid,
                )
            )
        elif picker.count("audio") >= limits.audios:
            dropped.append(f"{entity.name}, voice: no room")
            problems.append(
                Problem(
                    "no_voice_room",
                    f"Le modèle prend {limits.audios} voix au plus : celle de {entity.name} manque",
                    entity_id=eid,
                )
            )
        elif voices:
            picker.take(entity, voices[-1], label=f"{entity.name}, voice", reason="voix choisie")
        elif heard is not None:
            picker.chosen.append(heard)
            problems.append(
                Problem(
                    "storyboard_voice",
                    f"{entity.name} n’a pas de voix approuvée : le clip reprend sa voix du "
                    "storyboard",
                    entity_id=eid,
                )
            )


_LIGHTS = {"day": "lumière du jour", "dusk": "lumière du soir", "night": "lumière de nuit"}


def _images(member: UnitMember) -> list[Candidate]:
    return [i for i in member.entity.items if i.media == "image" and i.capsule_role != "negative"]


def _worn(member: UnitMember, problems: list[Problem]) -> str | None:
    """What somebody wears in the pictures sent: the ledger's outfit when there is an image of
    it, else their usual look."""
    images = _images(member)
    if member.outfit and any(i.outfit == member.outfit for i in images):
        return member.outfit
    usual = usual_outfit(images)
    if member.outfit and images:
        problems.append(
            Problem(
                "no_outfit_image",
                f"{member.entity.name} porte « {member.outfit.replace('-', ' ')} » à ce moment, "
                "sans image de cette tenue : seul le texte le dira au modèle",
                entity_id=member.entity.ref.entity_id,
            )
        )
    return usual


def _off(item: Candidate, seen: Sequence[tuple[int, float]]) -> tuple[int, float]:
    """How far an image is from the nearest camera, then from the one on screen the longest."""
    if item.view_yaw is None:
        return (360, 0.0)
    yaw = item.view_yaw
    longest = max(seen, key=lambda s: s[1])[0]
    return (min(yaw_distance(yaw, s) for s, _ in seen), float(yaw_distance(yaw, longest)))


def _tie(item: Candidate) -> tuple[int, bool, object, str]:
    return (abs(item.view_pitch or 0), not item.is_anchor, item.created_at, str(item.asset_id))


def _complete(
    picker: Picker,
    members: Sequence[UnitMember],
    of_look: Callable[[UnitMember], list[Candidate]],
    angles: Mapping[UUID, Sequence[tuple[int, float]]],
    light: str,
    config: LabReferencesConfig,
    room: int,
    *,
    sets_first: bool,
) -> None:
    stamps = sorted(
        {i.approved_at or i.created_at for m in members for i in m.entity.items}, reverse=True
    )
    waiting: dict[UUID, list[tuple[float, Candidate]]] = {}
    for member in members:
        eid = member.entity.ref.entity_id
        images = of_look(member) if member.entity.kind in PERSON_KINDS else _images(member)
        dressed = any(i.outfit is not None for i in images)
        offered = []
        for item in images:
            if item.capsule_role not in FILL_ROLES:
                continue
            if item.lighting not in (None, light) and item.capsule_role == "plate":
                continue  # the light of another hour
            if item.outfit is None and item.capsule_role in ("view", "outfit") and dressed:
                continue  # the usual clothes, whole: they would fight the outfit
            if item.capsule_role == "detail" and item.tags and member.entity.kind in PERSON_KINDS:
                continue  # a tagged detail is a condition: shown when the story says so
            offered.append(item)
        if sets_first and member.entity.kind in PERSON_KINDS:
            offered = in_their_set(offered, config)
        ranked = []
        for item in offered:
            if picker.has(item.asset_id):
                continue
            angle = (
                1 - _off(item, angles[eid])[0] / 180
                if item.view_yaw is not None and eid in angles
                else 0.5
            )
            age = stamps.index(item.approved_at or item.created_at)
            recency = 1.0 if len(stamps) < 2 else 1 - age / (len(stamps) - 1)
            w = config.score
            ranked.append((w.angle * angle + w.approval + w.recency * recency, item))
        waiting[eid] = sorted(ranked, key=lambda c: (-c[0], str(c[1].asset_id)))
    alone = len([m for m in members if _images(m)]) == 1
    while picker.count("image") < room:
        turn = [
            (picker.of(m.entity), -waiting[m.entity.ref.entity_id][0][0], n, m)
            for n, m in enumerate(members)
            if waiting[m.entity.ref.entity_id]
            and (alone or picker.of(m.entity) < config.quota.get(m.entity.kind, 1))
        ]
        if not turn:
            return
        *_, member = min(turn, key=lambda t: t[:3])
        _, item = waiting[member.entity.ref.entity_id].pop(0)
        what = view_words(item.view_yaw) if item.view_yaw is not None else item.capsule_role
        reason = _FILL_REASONS.get(item.capsule_role, "autre angle approuvé")
        if sets_first and member.entity.kind in PERSON_KINDS and in_set(item, config):
            what, reason = "in a set", IN_SET_REASON
        picker.take(member.entity, item, label=f"{member.entity.name}, {what}", reason=reason)


_FILL_REASONS = {
    "expression": "expression approuvée",
    "detail": "détail approuvé",
    "outfit": "tenue",
    "plate": "plaque du lieu",
}


def _overridden(
    references: Sequence[SpecReference],
    overrides: Sequence[ReferenceOverride],
    scopes: Mapping[UUID, Scope],
) -> list[SpecReference]:
    """The person's changes. One about an image the planner no longer proposes (its capsule
    changed) has nothing to remove; a replacement is still added."""
    held = {r.item.asset_id for r in references}
    kept: list[ReferenceOverride] = []
    for override in overrides:
        if override.op in ("remove", "replace") and override.target_asset_id not in held:
            if override.op == "replace":
                kept.append(ReferenceOverride(op="add", item=override.item, note=override.note))
            continue
        kept.append(override)
    return apply_overrides(references, kept, scopes)


def sources_of(
    package: ReferencePackage, overrides: Sequence[ReferenceOverride], scopes: Mapping[UUID, Scope]
) -> list[SpecReference]:
    """A stored package as spec references: who chose each one is read from the overrides."""
    manual = {o.item.asset_id for o in overrides if o.item and o.op in ("add", "replace")}
    pinned = {o.item.asset_id for o in overrides if o.item and o.op == "pin"}
    return [
        SpecReference(
            item=item,
            source="pinned"
            if item.asset_id in pinned
            else "manual"
            if item.asset_id in manual
            else "auto",
            scope=scopes.get(item.asset_id, "temporary"),
        )
        for item in package.items
    ]


__all__ = [
    "PLANNER_VERSION",
    "RULES_1",
    "RULES_2",
    "TimeOfDay",
    "UnitMember",
    "UnitReferencePlan",
    "opens_on_key_images",
    "plan_references",
    "seen_from",
    "sources_of",
    "tells_the_length",
    "view_words",
]
