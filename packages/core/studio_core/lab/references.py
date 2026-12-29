"""References of a Lab generation (docs/plan.md 11, revision 2; ticket L1-04).

`plan_lab_references` applies the hard constraints of the rules-1 planner to every entity
the prompt mentions, without story time: the outfit comes from the selector and the camera
angle from a preset (config/lab_presets.yaml). Then it completes by score, leaving a
margin, and applies the person's overrides (remove, replace, add, pin). Several entities share
the places: a quota per kind, dealt in turn, and each keeps its official image as long as the
model has room (L2-06). The universe's style image follows, removable like any other. Every
reference carries its reason, its `source` (auto, manual, pinned) and its `scope` (canonical,
approved, candidate, temporary). The planning itself is pure and deterministic; loading
the capsules and the scopes is the only I/O.

`render_prompt` turns a `PromptDoc` into the text the provider reads: a mention becomes
the entity's current name followed by the tags of its references ("Mira (@Image1
@Image2)"), an image dropped in the text becomes its tag. The stored `PromptDoc` is never
rewritten: a rename shows at the next rendering.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.assets.index import yaw_distance
from studio_core.config import CameraPreset, LabReferencesConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir.base import EntityRef
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, ReferenceOverride, SpecReference
from studio_core.ir.prompt import MentionSegment, PromptDoc, RefSegment, TextSegment
from studio_core.lab.manifests import published_capsules
from studio_core.lab.style import style_anchors
from studio_core.ledger.store import MAIN

PLANNER_VERSION = "rules-1-lab"

Media = Literal["image", "video", "audio"]
Scope = Literal["canonical", "approved", "candidate", "temporary"]
Source = Literal["auto", "manual", "pinned"]

_SCOPE_RANK: dict[str, int] = {"canonical": 0, "approved": 1, "candidate": 2, "temporary": 3}
_TAG_PREFIX: dict[str, str] = {"image": "Image", "video": "Video", "audio": "Audio"}
# Capsule roles the complement by score may use (never a negative, a voice or a motion).
FILL_ROLES = frozenset({"anchor", "view", "expression", "outfit", "detail", "plate"})
PERSON_KINDS = frozenset({"character", "creature"})
IN_SET_REASON = "dessiné dans un décor"
# Role of an image, video or sound the person brings: an image to follow, a movement, a voice.
TEMPORARY_ROLES: dict[str, RefRole] = {
    "image": RefRole.KEYFRAME,
    "video": RefRole.MOTION,
    "audio": RefRole.VOICE,
}


# ------------------------------------------------------------------ inputs
@dataclass(frozen=True, slots=True)
class Candidate:
    """An approved capsule item of a mentioned entity."""

    asset_id: UUID
    sha256: str
    media: Media
    capsule_role: str
    view_yaw: int | None
    view_pitch: int | None
    outfit: str | None
    is_anchor: bool
    approved_at: datetime | None
    created_at: datetime
    lighting: str | None = None  # a plate's time of day (L2-01)
    tags: tuple[str, ...] = ()
    preset: str | None = None  # the sheet cell it was made for ("views.front")
    from_clip: bool = False  # a frame of an episode's clip (M8-05)


@dataclass(frozen=True, slots=True)
class MentionedEntity:
    ref: EntityRef
    kind: str
    name: str
    lifecycle: str
    items: tuple[Candidate, ...] = ()
    # The capsule version in force when `items` are those of its manifest (canonical entity).
    capsule_version: int | None = None

    @property
    def scope(self) -> Scope:
        """An approved item of a canonical entity is canon; of a draft, only approved."""
        return "canonical" if self.lifecycle == "canonical" else "approved"


@dataclass(frozen=True, slots=True)
class Problem:
    code: str
    message: str
    blocking: bool = False
    entity_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class Limits:
    images: int
    videos: int
    audios: int


@dataclass(frozen=True)
class LabReferencePlan:
    references: list[SpecReference]
    problems: list[Problem]
    limits: Limits
    planner_version: str = PLANNER_VERSION

    def count(self, media: Media) -> int:
        return sum(1 for r in self.references if r.item.media == media)

    @property
    def blocking(self) -> bool:
        return any(p.blocking for p in self.problems)


# ------------------------------------------------------------------ helpers
def ref_role(entity_kind: str, capsule_role: str) -> RefRole:
    """The role a capsule item plays in a request."""
    match capsule_role:
        case "outfit":
            return RefRole.OUTFIT
        case "detail":
            return RefRole.DETAIL
        case "style":
            return RefRole.STYLE
        case "motion":
            return RefRole.MOTION
        case "voice":
            return RefRole.VOICE
        case "plate":
            return RefRole.LOCATION_PLATE
    match entity_kind:
        case "location":
            return RefRole.LOCATION_PLATE
        case "prop":
            return RefRole.PROP
        case "outfit":
            return RefRole.OUTFIT
    return RefRole.IDENTITY


def by_outfit(items: Iterable[Candidate], outfit: str | None) -> list[Candidate]:
    """Same rule as the ReferenceIndex: that outfit, else items with none, never another."""
    items = list(items)
    if outfit is None:
        return items
    exact = [i for i in items if i.outfit == outfit]
    return exact or [i for i in items if i.outfit is None]


# Images that show an entity whole, clothes included: a detail says nothing of the outfit.
_LOOK_ROLES = frozenset({"anchor", "view", "outfit"})


def usual_outfit(items: Iterable[Candidate]) -> str | None:
    """What an entity wears when nobody says: none (its usual look) as soon as an official image
    shows it so, else the outfit of the oldest one. Without an official image, its other
    references say it the same way: a frame of a clip, approved without the name of what is worn
    on it, never sets the official images aside (ST-52)."""
    looks = [i for i in items if i.capsule_role in _LOOK_ROLES]
    looks = [i for i in looks if i.is_anchor] or looks
    if not looks or any(i.outfit is None for i in looks):
        return None
    return min(looks, key=lambda i: (i.created_at, str(i.asset_id))).outfit


def outfits_of(entity: MentionedEntity) -> list[str | None]:
    """The looks an entity has references in: the usual one first, then by name."""
    images = [i for i in entity.items if i.media == "image"]
    usual = usual_outfit(images)
    return [usual, *sorted({i.outfit for i in images if i.outfit is not None} - {usual})]


def front_first(items: Iterable[Candidate]) -> list[Candidate]:
    return sorted(
        items,
        key=lambda i: (
            abs(i.view_yaw) if i.view_yaw is not None else 999,
            abs(i.view_pitch or 0),
            i.created_at,
            str(i.asset_id),
        ),
    )


def in_set(item: Candidate, config: LabReferencesConfig) -> bool:
    """Somebody drawn in a set of the universe (ST-41): an image of a sheet that asks for one, or
    a frame of a clip."""
    return item.from_clip or (item.preset or "").partition(".")[0] in config.in_set_sheets


def in_their_set(items: Sequence[Candidate], config: LabReferencesConfig) -> list[Candidate]:
    """What may fill a video made from references, for somebody (ST-41). As soon as there is an
    image of them in a set, their portraits on a plain background stay behind: beside them, a
    model cuts the person out and pastes them. A detail still goes."""
    if not any(in_set(i, config) for i in items):
        return list(items)
    return [i for i in items if in_set(i, config) or i.capsule_role == "detail"]


def nearest(items: Iterable[Candidate], yaw: int) -> list[Candidate]:
    """Views ranked by their angle to `yaw`; ties to eye level, anchors, then the oldest."""
    return sorted(
        (i for i in items if i.view_yaw is not None),
        key=lambda i: (
            yaw_distance(i.view_yaw or 0, yaw),
            abs(i.view_pitch or 0),
            not i.is_anchor,
            i.created_at,
            str(i.asset_id),
        ),
    )


@dataclass
class Picker:
    """The references chosen so far, with the outfit each entity is shown in."""

    limits: Limits
    chosen: list[SpecReference] = field(default_factory=list)
    outfits: dict[UUID, str] = field(default_factory=dict)

    def has(self, asset_id: UUID) -> bool:
        return any(r.item.asset_id == asset_id for r in self.chosen)

    def count(self, media: str) -> int:
        return sum(1 for r in self.chosen if r.item.media == media)

    def of(self, entity: MentionedEntity) -> int:
        """Images chosen for this entity."""
        return sum(
            1
            for r in self.chosen
            if r.item.media == "image" and r.item.entity is not None and r.item.entity == entity.ref
        )

    def drop_one(self, media: str) -> bool:
        """Leaves out the automatic reference missed least: the last one of the entity that
        has the most, then the style, and an entity's only image last (the last mentioned)."""
        autos = [r for r in self.chosen if r.item.media == media and r.source == "auto"]
        if not autos:
            return False

        def held(ref: SpecReference) -> int:
            if ref.item.entity is None:
                return 1
            return sum(1 for r in autos if r.item.entity == ref.item.entity)

        most = max(held(r) for r in autos)
        droppable = [r for r in autos if held(r) == most]
        if most == 1:
            droppable = [r for r in autos if r.item.entity is None] or droppable
        self.chosen.remove(droppable[-1])
        return True

    def leaks(self, entity: MentionedEntity, item: Candidate) -> bool:
        """Never two outfits for the same entity."""
        worn = self.outfits.get(entity.ref.entity_id)
        return item.outfit is not None and worn is not None and item.outfit != worn

    def take(
        self, entity: MentionedEntity, item: Candidate, *, label: str, reason: str
    ) -> SpecReference | None:
        if self.has(item.asset_id) or self.leaks(entity, item):
            return None
        if entity.capsule_version is not None:
            reason = f"{reason} · capsule v{entity.capsule_version}"
        ref = SpecReference(
            item=ReferenceItem(
                asset_id=item.asset_id,
                sha256=item.sha256,
                media=item.media,
                role=ref_role(entity.kind, item.capsule_role),
                entity=entity.ref,
                label=label,
                reason=reason,
            ),
            source="auto",
            scope=entity.scope,
        )
        self.chosen.append(ref)
        if item.outfit is not None:
            self.outfits.setdefault(entity.ref.entity_id, item.outfit)
        return ref


def _view_phrase(item: Candidate, camera: CameraPreset) -> str:
    phrase = camera.prompt if item.view_yaw is not None else "reference"
    return f"{phrase}, in the outfit {item.outfit}" if item.outfit else phrase


# ------------------------------------------------------------------ planning (pure)
def plan_lab_references(
    entities: Sequence[MentionedEntity],
    *,
    camera_id: str,
    camera: CameraPreset,
    limits: Limits,
    config: LabReferencesConfig,
    outfits: Mapping[UUID, str] | None = None,
    temporary: Sequence[SpecReference] = (),
    style: Sequence[SpecReference] = (),
    overrides: Sequence[ReferenceOverride] = (),
    scopes: Mapping[UUID, Scope] | None = None,
    sets_first: bool = False,
) -> LabReferencePlan:
    """The references of a Lab generation, in the order that fixes @Image1, @Image2…

    `sets_first`: a new video made from references takes the images of somebody drawn in a set
    before their portraits on a plain background (ST-41).

    1. Hard constraints, per entity in mention order: a person gets its anchor (front first)
       and the view closest to the camera preset, in its outfit; a prop, an outfit or a
       location gets its anchor (a location its plate first).
    2. The universe's `style` images, then `temporary` references (images dropped in the
       prompt, pinned imports); if the model's maximum is reached, automatic references are
       dropped first, an entity's only image last.
    3. Complement by score (angle, approval, recency) while `limits.images - margin` is not
       reached, never a second outfit for an entity. Several entities take turns, each up to
       the quota of its kind.
    4. Overrides, by kind: remove, replace, add, pin. They may break the margin, never the
       model's maximum (a blocking problem), and a second outfit is reported.
    """
    outfits = {k: v for k, v in (outfits or {}).items() if v}
    picker = Picker(limits=limits, outfits=dict(outfits))
    problems: list[Problem] = []
    shown = [
        e
        for e in entities
        if e.lifecycle != "archived" and any(i.media == "image" for i in e.items)
    ]

    def full(entity: MentionedEntity) -> bool:
        """The quota of an entity that shares the request with others is reached."""
        return len(shown) > 1 and picker.of(entity) >= config.quota.get(entity.kind, 1)

    for entity in entities:
        eid = entity.ref.entity_id
        if entity.lifecycle == "archived":
            problems.append(
                Problem("archived", f"{entity.name} est archivé : aucune référence", entity_id=eid)
            )
            continue
        images = [i for i in entity.items if i.media == "image"]
        usual = usual_outfit(images)
        worn = outfits.get(eid) or usual
        if worn is None:  # the usual look: an outfit made later never slips in (L2-02)
            images = [i for i in images if i.outfit is None]
        if worn is not None:
            outfits[eid] = worn
        wanted = by_outfit(images, worn)
        if not images:
            problems.append(
                Problem(
                    "no_references",
                    f"{entity.name} n’a encore aucune référence approuvée",
                    entity_id=eid,
                )
            )
            continue
        if entity.kind == "location":
            # A plate of one time of day follows the official image: nothing says here when
            # the scene happens (the compiler knows, docs/plan.md 11).
            plates = [i for i in wanted if i.capsule_role == "plate"]
            anchors = (
                front_first(i for i in plates if i.lighting is None)
                + front_first(i for i in wanted if i.is_anchor)
                + front_first(i for i in plates if i.lighting is not None)
            )
            reason, phrase = "plaque du lieu", "location plate"
            if anchors and anchors[0].capsule_role != "plate":
                reason, phrase = "référence officielle", "anchor"
        else:
            # In an outfit without an official image, the usual one still gives the face.
            anchors = front_first(i for i in wanted if i.is_anchor) or front_first(
                i for i in images if i.is_anchor and i.outfit is None
            )
            reason = (
                "référence officielle de face"
                if entity.kind in PERSON_KINDS
                else "référence officielle"
            )
            phrase = "front anchor" if entity.kind in PERSON_KINDS else "anchor"
        if anchors:
            first = anchors[0]
            if entity.kind in PERSON_KINDS and first.view_yaw not in (None, 0):
                reason, phrase = "référence officielle", "anchor"
            picker.take(entity, first, label=f"{entity.name}, {phrase}", reason=reason)
        else:
            problems.append(
                Problem(
                    "no_anchor",
                    f"{entity.name} n’a pas encore de référence officielle",
                    entity_id=eid,
                )
            )
        if entity.kind in PERSON_KINDS and not full(entity):
            views = [
                i
                for i in nearest(wanted, camera.yaw)
                if i.capsule_role in ("anchor", "view", "outfit") and not picker.has(i.asset_id)
            ]
            if not views and worn is not None:  # the outfit goes along, whatever its angle
                views = front_first(
                    i for i in wanted if i.outfit == worn and not picker.has(i.asset_id)
                )
            drawn = [
                i
                for i in views
                if sets_first
                and in_set(i, config)
                and i.view_yaw is not None
                and yaw_distance(i.view_yaw, camera.yaw) <= config.near_view_deg
            ]
            if drawn:
                picker.take(
                    entity,
                    drawn[0],
                    label=f"{entity.name}, {_view_phrase(drawn[0], camera)}, in a set",
                    reason=IN_SET_REASON,
                )
            elif views:
                picker.take(
                    entity,
                    views[0],
                    label=f"{entity.name}, {_view_phrase(views[0], camera)}",
                    reason=f"tenue {worn}"
                    if views[0].view_yaw is None
                    else f"vue la plus proche du {camera.label}"
                    if camera.yaw
                    else "vue la plus proche de face",
                )

    # 2. The universe's style, then the person's own images, kept before automatic ones.
    given = {r.item.asset_id for r in temporary}
    for ref in style:
        if not picker.has(ref.item.asset_id) and ref.item.asset_id not in given:
            picker.chosen.append(ref)
    for ref in temporary:
        if not picker.has(ref.item.asset_id):
            picker.chosen.append(ref)
    dropped = 0
    for media, limit in (("image", limits.images), ("video", limits.videos)):
        while picker.count(media) > limit and picker.drop_one(media):
            dropped += 1
    for entity in shown:
        if dropped and picker.of(entity) == 0:
            problems.append(
                Problem(
                    "left_out",
                    f"{entity.name} n’a plus d’image dans la requête : le modèle en accepte "
                    f"{limits.images}. Retirez une référence ou séparez la scène.",
                    entity_id=entity.ref.entity_id,
                )
            )
    if dropped:
        problems.append(
            Problem(
                "dropped",
                f"{dropped} référence(s) automatique(s) écartée(s) faute de place",
            )
        )

    # 3. Complement by score.
    dressed = {
        e.ref.entity_id: {i.outfit for i in e.items if i.outfit is not None} for e in entities
    }
    room = limits.images - config.margin
    waiting: dict[UUID, list[tuple[float, Candidate]]] = {}
    by_age = sorted(
        {i.approved_at or i.created_at for e in entities for i in e.items}, reverse=True
    )
    for entity in entities:
        if entity.lifecycle == "archived":
            continue
        worn = outfits.get(entity.ref.entity_id)
        ranked = waiting.setdefault(entity.ref.entity_id, [])
        offered = []
        for item in entity.items:
            if item.outfit not in (None, worn):
                continue  # another outfit would leak
            everyday = item.outfit is None and item.capsule_role in ("view", "outfit")
            if everyday and worn in dressed[entity.ref.entity_id]:
                continue  # the usual clothes, whole: they would fight the outfit
            if item.media != "image" or item.capsule_role not in FILL_ROLES:
                continue
            offered.append(item)
        if sets_first and entity.kind in PERSON_KINDS:
            offered = in_their_set(offered, config)
        for item in offered:
            if not picker.has(item.asset_id):
                ranked.append((_score(item, camera, by_age, config), item))
        ranked.sort(key=lambda c: (-c[0], str(c[1].asset_id)))
    while picker.count("image") < room:
        # The entity with the fewest images takes its best one next; ties: the best score,
        # then mention order.
        turn = [
            (picker.of(e), -waiting[e.ref.entity_id][0][0], n, e)
            for n, e in enumerate(entities)
            if waiting.get(e.ref.entity_id) and not full(e)
        ]
        if not turn:
            break
        *_, entity = min(turn, key=lambda t: t[:3])
        _, item = waiting[entity.ref.entity_id].pop(0)
        label = f"{entity.name}, {item.capsule_role}"
        if item.lighting:
            label += f", {item.lighting} light"
        reason = _fill_reason(item, camera, config)
        if sets_first and entity.kind in PERSON_KINDS and in_set(item, config):
            label, reason = f"{entity.name}, in a set", IN_SET_REASON
        picker.take(entity, item, label=label, reason=reason)

    references = apply_overrides(picker.chosen, overrides, scopes or {})
    problems += check_limits(references, limits, entities)
    return LabReferencePlan(references=references, problems=problems, limits=limits)


def _score(
    item: Candidate, camera: CameraPreset, by_age: Sequence[datetime], config: LabReferencesConfig
) -> float:
    """Angle to the camera preset, approval (every candidate is approved, so 1 until the
    first passes are labelled) and recency (rank of its approval date)."""
    angle = 1 - yaw_distance(item.view_yaw, camera.yaw) / 180 if item.view_yaw is not None else 0.5
    stamp = item.approved_at or item.created_at
    recency = 1.0 if len(by_age) < 2 else 1 - by_age.index(stamp) / (len(by_age) - 1)
    w = config.score
    return w.angle * angle + w.approval * 1.0 + w.recency * recency


def _fill_reason(item: Candidate, camera: CameraPreset, config: LabReferencesConfig) -> str:
    match item.capsule_role:
        case "expression":
            return "expression approuvée"
        case "detail":
            return "détail approuvé"
        case "outfit":
            return f"tenue {item.outfit}" if item.outfit else "tenue"
        case "plate":
            return "plaque du lieu"
    if item.view_yaw is not None:
        if yaw_distance(item.view_yaw, camera.yaw) > config.near_view_deg:
            return "autre angle approuvé"
        return f"vue proche du {camera.label}" if camera.yaw else "vue proche de face"
    return "référence approuvée"


def apply_overrides(
    references: Sequence[SpecReference],
    overrides: Sequence[ReferenceOverride],
    scopes: Mapping[UUID, Scope],
) -> list[SpecReference]:
    """Overrides by kind, in the plan's order (remove, replace, add, pin), each group in the
    order given. An added or replacing reference is `manual`, a pinned one `pinned`; its
    scope is what the server knows of the asset, never what the client claims."""
    result = list(references)

    def manual(item: ReferenceItem, source: Source) -> SpecReference:
        return SpecReference(item=item, source=source, scope=scopes.get(item.asset_id, "temporary"))

    def index_of(asset_id: UUID | None) -> int:
        for i, ref in enumerate(result):
            if ref.item.asset_id == asset_id:
                return i
        raise InvalidInput(
            f"override: asset {asset_id} is not among the references", field="overrides"
        )

    ordered = sorted(
        enumerate(overrides),
        key=lambda o: (("remove", "replace", "add", "pin").index(o[1].op), o[0]),
    )
    for _, override in ordered:
        match override.op:
            case "remove":
                result.pop(index_of(override.target_asset_id))
            case "replace":
                assert override.item is not None
                result[index_of(override.target_asset_id)] = manual(override.item, "manual")
            case "add":
                assert override.item is not None
                if all(r.item.asset_id != override.item.asset_id for r in result):
                    result.append(manual(override.item, "manual"))
            case "pin":
                assert override.item is not None
                pinned = manual(override.item, "pinned")
                at = next(
                    (i for i, r in enumerate(result) if r.item.asset_id == pinned.item.asset_id),
                    None,
                )
                if at is None:
                    result.append(pinned)
                else:
                    result[at] = SpecReference(
                        item=result[at].item, source="pinned", scope=result[at].scope
                    )
    # One reference per asset, first occurrence kept.
    seen: set[UUID] = set()
    unique = []
    for ref in result:
        if ref.item.asset_id not in seen:
            seen.add(ref.item.asset_id)
            unique.append(ref)
    return unique


_NOT_TAKEN = {
    "image": "Ce modèle ne prend pas d’image de référence : retirez-la.",
    "video": "Ce modèle ne prend pas de vidéo de référence pour une nouvelle vidéo : retirez-la, "
    "ou modifiez la vidéo elle-même pour garder son mouvement.",
    "audio": "Ce modèle ne prend pas de son de référence : retirez-le.",
}


def check_limits(
    references: Sequence[SpecReference], limits: Limits, entities: Sequence[MentionedEntity]
) -> list[Problem]:
    problems = []
    for media, limit in (
        ("image", limits.images),
        ("video", limits.videos),
        ("audio", limits.audios),
    ):
        count = sum(1 for r in references if r.item.media == media)
        if count and limit == 0:
            problems.append(Problem("not_taken", _NOT_TAKEN[media], blocking=True))
        elif count > limit:
            problems.append(
                Problem(
                    "over_limit",
                    f"{count} {media}(s) de référence pour un maximum de {limit} : retirez-en",
                    blocking=True,
                )
            )
    names = {e.ref.entity_id: e.name for e in entities}
    worn: dict[UUID, set[str]] = {}
    outfit_of = {i.asset_id: i.outfit for e in entities for i in e.items}
    for ref in references:
        entity = ref.item.entity
        outfit = outfit_of.get(ref.item.asset_id)
        if entity is not None and outfit is not None:
            worn.setdefault(entity.entity_id, set()).add(outfit)
    for eid, outfits in worn.items():
        if len(outfits) > 1:
            problems.append(
                Problem(
                    "two_outfits",
                    f"{names.get(eid, 'Une entité')} porte deux tenues : "
                    f"{', '.join(sorted(outfits))}",
                    entity_id=eid,
                )
            )
    return problems


# ------------------------------------------------------------------ rendering (pure)
def tags_by_asset(references: Sequence[SpecReference]) -> dict[UUID, str]:
    """@Image1, @Video1, @Audio1… numbered per media in the references' order."""
    counts: dict[str, int] = {}
    tags: dict[UUID, str] = {}
    for ref in references:
        media = ref.item.media
        counts[media] = counts.get(media, 0) + 1
        tags.setdefault(ref.item.asset_id, f"@{_TAG_PREFIX[media]}{counts[media]}")
    return tags


def render_prompt(
    doc: PromptDoc, references: Sequence[SpecReference], names: Mapping[UUID, str]
) -> str:
    """The provider's text: a mention becomes the entity's current name (the stored label
    only if the entity is unknown) and the tags of its image and video references; an image
    in the text becomes its tag, or disappears if it is no longer a reference."""
    tags = tags_by_asset(references)
    parts: list[str] = []
    for segment in doc.segments:
        match segment:
            case TextSegment(text=text):
                parts.append(text)
            case MentionSegment(entity=entity, label=label):
                name = names.get(entity.entity_id, label)
                shown = [
                    tags[r.item.asset_id]
                    for r in references
                    if r.item.entity is not None
                    and r.item.entity.entity_id == entity.entity_id
                    and r.item.media != "audio"
                ]
                parts.append(f"{name} ({' '.join(dict.fromkeys(shown))})" if shown else name)
            case RefSegment(asset_id=asset_id):
                parts.append(tags.get(asset_id, ""))
    return " ".join("".join(parts).split())


def several_people(names: Sequence[str], config: LabReferencesConfig) -> str:
    """People shown together stay distinct."""
    return config.several_people.format(names=f"{', '.join(names[:-1])} and {names[-1]}")


def guidance(
    references: Sequence[SpecReference],
    entities: Sequence[MentionedEntity],
    style_ids: Iterable[UUID],
    config: LabReferencesConfig,
) -> str:
    """What the references need said beside the prompt (L2-06): people shown together stay
    distinct, and the universe's style image gives its style, never its subject."""
    tags = tags_by_asset(references)
    sent = {
        r.item.entity.entity_id for r in references if r.item.entity and r.item.media != "audio"
    }
    people = [e.name for e in entities if e.kind in PERSON_KINDS and e.ref.entity_id in sent]
    said = []
    if len(people) > 1:
        said.append(several_people(people, config))
    styles = [tags[i] for i in style_ids if i in tags]
    if styles:
        said.append(config.style_prompt.format(tags=" ".join(styles)))
    return " ".join(said)


# ------------------------------------------------------------------ loading (I/O)
def style_references(universe: models.Universe, count: int) -> list[SpecReference]:
    """The universe's official style images (`style.anchors`), chosen by a person (L2-06)."""
    return [
        SpecReference(
            item=ReferenceItem(
                asset_id=anchor.asset_id,
                sha256=anchor.sha256,
                media="image",
                role=RefRole.STYLE,
                entity=None,
                label="style de l’univers",
                reason="style de l’univers",
            ),
            source="auto",
            scope="approved",
        )
        for anchor in style_anchors(universe.style)[:count]
    ]


async def scopes_of(session: AsyncSession, asset_ids: Iterable[UUID]) -> dict[UUID, Scope]:
    """What the studio knows of each asset: in an approved capsule item of a canonical
    entity (canonical) or of another (approved), in a candidate item (candidate), else
    temporary. The best wins when an asset is in several capsules."""
    ids = list(dict.fromkeys(asset_ids))
    found: dict[UUID, Scope] = dict.fromkeys(ids, "temporary")
    if not ids:
        return found
    ci, e = models.CapsuleItem, models.Entity
    rows = await session.execute(
        select(ci.asset_id, ci.status, e.lifecycle)
        .join(e, e.id == ci.entity_id)
        .where(ci.asset_id.in_(ids), ci.status != "retired")
    )
    for asset_id, status, lifecycle in rows:
        scope: Scope = (
            ("canonical" if lifecycle == "canonical" else "approved")
            if status == "approved"
            else "candidate"
        )
        if _SCOPE_RANK[scope] < _SCOPE_RANK[found[asset_id]]:
            found[asset_id] = scope
    # A style image of a universe is a person's choice too (L2-06).
    unknown = [i for i in ids if found[i] == "temporary"]
    if unknown:
        style = models.Universe.style
        for held in await session.scalars(
            select(style).where(
                or_(*(style.contains({"anchors": [{"asset_id": str(i)}]}) for i in unknown))
            )
        ):
            for anchor in style_anchors(held):
                if anchor.asset_id in unknown:
                    found[anchor.asset_id] = "approved"
    return found


async def rescope(session: AsyncSession, spec: GenerationSpec) -> GenerationSpec:
    """The spec with each reference's scope as the server knows it."""
    if not spec.references:
        return spec
    scopes = await scopes_of(session, (r.item.asset_id for r in spec.references))
    refs = [
        r
        if r.scope == scopes[r.item.asset_id]
        else r.model_copy(update={"scope": scopes[r.item.asset_id]})
        for r in spec.references
    ]
    return spec if refs == spec.references else spec.model_copy(update={"references": refs})


async def load_mentioned(
    session: AsyncSession,
    universe_id: UUID,
    prompt: PromptDoc,
    *,
    assets: AssetService | None = None,
    story_pos: int | None = None,
) -> list[MentionedEntity]:
    """The mentioned entities of the universe, mention order, with their approved items
    (`load_entities`)."""
    return await load_entities(
        session,
        universe_id,
        [r.entity_id for r in prompt.mentioned()],
        assets=assets,
        story_pos=story_pos,
    )


async def load_entities(
    session: AsyncSession,
    universe_id: UUID,
    ids: Sequence[UUID],
    *,
    assets: AssetService | None = None,
    story_pos: int | None = None,
    branch: str = MAIN,
) -> list[MentionedEntity]:
    """These entities of the universe, in this order, with their approved items.

    With `assets`, a canonical entity whose capsule is published on `branch` offers the items
    of the manifest in force only, its anchors being the manifest's (L1-11): an item approved
    since is not canon yet, and one retired since stays until a new version is published
    (L2-05). Without a readable manifest, its approved items stay. At a
    `story_pos`, the version in force is the one published at or before it (L2-02)."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    e = models.Entity
    rows = {
        row.id: row
        for row in await session.scalars(
            select(e).where(e.universe_id == universe_id, e.id.in_(ids))
        )
    }
    missing = [str(i) for i in ids if i not in rows]
    if missing:
        raise InvalidInput(
            "these entities are not in this universe",
            field="prompt_doc.segments",
            entity_ids=missing,
        )
    ci, a = models.CapsuleItem, models.Asset
    capsules = {}
    if assets is not None:
        canonical = [i for i in ids if rows[i].lifecycle == "canonical"]
        capsules = await published_capsules(
            session, assets, canonical, story_pos=story_pos, branch=branch
        )
    listed = {
        entity_id: {item.asset_id for item in published.manifest.items}
        for entity_id, published in capsules.items()
        if published.manifest is not None
    }
    found = list(
        await session.execute(
            select(ci, a)
            .join(a, a.id == ci.asset_id)
            .where(
                ci.entity_id.in_(ids),
                or_(ci.status == "approved", ci.entity_id.in_(listed.keys())),
            )
            .order_by(ci.created_at, ci.id)
        )
    )
    # An asset retired then restored has two rows for the same role: the approved one counts.
    live = {(i.entity_id, i.asset_id, i.role) for i, _ in found if i.status == "approved"}
    items: dict[UUID, list[Candidate]] = {i: [] for i in ids}
    for item, asset in found:
        if asset.kind not in TEMPORARY_ROLES:
            continue
        key = (item.entity_id, item.asset_id, item.role)
        if item.entity_id in listed and asset.id not in listed[item.entity_id]:
            continue
        if item.status != "approved":
            if key in live:
                continue
            live.add(key)
        items[item.entity_id].append(
            Candidate(
                asset_id=asset.id,
                sha256=asset.sha256,
                media=cast(Media, asset.kind),
                capsule_role=item.role,
                view_yaw=item.view_yaw,
                view_pitch=item.view_pitch,
                outfit=item.outfit_slug,
                is_anchor=item.is_anchor,
                approved_at=item.approved_at,
                created_at=item.created_at,
                lighting=item.attrs.get("lighting"),
                tags=tuple(item.tags),
                preset=item.attrs.get("preset"),
                from_clip=bool(item.attrs.get("from_take")),
            )
        )
    versions: dict[UUID, int] = {}
    for entity_id, published in capsules.items():
        if published.manifest is None:
            continue
        anchors = set(published.manifest.anchors)
        items[entity_id] = [replace(c, is_anchor=c.asset_id in anchors) for c in items[entity_id]]
        versions[entity_id] = published.version
    return [
        MentionedEntity(
            ref=EntityRef(entity_id=i, slug=rows[i].slug),
            kind=rows[i].kind,
            name=rows[i].name,
            lifecycle=rows[i].lifecycle,
            items=tuple(items[i]),
            capsule_version=versions.get(i),
        )
        for i in ids
    ]


async def temporary_references(
    session: AsyncSession,
    asset_ids: Sequence[UUID],
    *,
    source: Source,
    reason: str,
) -> list[SpecReference]:
    """Media the person brought (dropped in the prompt, imported in the brief), with the
    scope the studio knows of them (temporary unless they are in a capsule)."""
    if not asset_ids:
        return []
    assets = {
        row.id: row
        for row in await session.scalars(select(models.Asset).where(models.Asset.id.in_(asset_ids)))
    }
    missing = [str(i) for i in asset_ids if i not in assets]
    if missing:
        raise NotFound(f"unknown asset(s): {', '.join(missing)}")
    scopes = await scopes_of(session, asset_ids)
    refs = []
    for number, asset_id in enumerate(dict.fromkeys(asset_ids), start=1):
        asset = assets[asset_id]
        if asset.kind not in ("image", "video", "audio"):
            raise InvalidInput(f"asset {asset_id} cannot be a reference", field="asset_ids")
        refs.append(
            SpecReference(
                item=ReferenceItem(
                    asset_id=asset.id,
                    sha256=asset.sha256,
                    media=asset.kind,
                    role=TEMPORARY_ROLES[asset.kind],
                    label=f"{asset.kind} {number}",
                    reason=reason,
                ),
                source=source,
                scope=scopes[asset_id],
            )
        )
    return refs


__all__ = [
    "FILL_ROLES",
    "PERSON_KINDS",
    "PLANNER_VERSION",
    "Candidate",
    "LabReferencePlan",
    "Limits",
    "MentionedEntity",
    "Picker",
    "Problem",
    "apply_overrides",
    "by_outfit",
    "check_limits",
    "front_first",
    "load_entities",
    "load_mentioned",
    "nearest",
    "plan_lab_references",
    "ref_role",
    "render_prompt",
    "rescope",
    "scopes_of",
    "several_people",
    "style_references",
    "tags_by_asset",
    "temporary_references",
]
