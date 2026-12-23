/** Pure helpers that turn canon data from the API into French labels for the console. */
import type { components } from "@studio/ts-types/api";
import { fieldLabel } from "./journey";
import { ALL_FIELDS } from "./journey-words";

type Schemas = components["schemas"];
export type Universe = Schemas["UniverseOut"];
export type Entity = Schemas["EntityOut"];
export type EntityState = Schemas["EntityState"];
export type GoldenRecord = Schemas["GoldenRecordOut"];
export type StoredEvent = Schemas["EventOut"];
export type CanonEvent = StoredEvent["event"];
export type StoryTime = Schemas["StoryTime"];
export type CapsuleItem = Schemas["CapsuleItemOut"];
export type Condition = Schemas["ActiveCondition"];

/** id → display name, to show references (locations, holders, props) by name. */
export type Names = ReadonlyMap<string, string>;

export const KIND_LABELS: Record<string, string> = {
  character: "Personnages",
  location: "Lieux",
  prop: "Accessoires",
  outfit: "Tenues",
  voice: "Voix",
  creature: "Créatures",
  faction: "Factions",
};

export const ROLE_LABELS: Record<CapsuleItem["role"], string> = {
  anchor: "officielle",
  view: "vue",
  expression: "expression",
  outfit: "tenue",
  detail: "détail",
  motion: "mouvement",
  voice: "voix",
  negative: "négatif",
  style: "style",
  plate: "plaque",
};

const SIDES: Record<string, string> = {
  left: "gauche",
  right: "droite",
  both: "des deux côtés",
  none: "",
};

export function conditionLabel(c: Pick<Condition, "condition" | "body_part" | "side">): string {
  const where = [c.body_part, SIDES[c.side] ?? c.side].filter(Boolean).join(", ");
  return where ? `${c.condition} (${where})` : c.condition;
}

export function storyTimeLabel(at: Pick<StoryTime, "episode" | "scene" | "beat" | "shot">): string {
  const parts = [`ép. ${at.episode}`];
  if (at.scene) parts.push(`sc. ${at.scene}`);
  if (at.beat) parts.push(`temps ${at.beat}`);
  if (at.shot) parts.push(`plan ${at.shot}`);
  return parts.join(" · ");
}

/** « scène 3 »; null for what belongs to the whole episode (`end_of_episode` in ir/base.py). */
export function sceneLabel(at: Pick<StoryTime, "scene">): string | null {
  return at.scene > 0 && at.scene < 0xffff ? `scène ${at.scene}` : null;
}

/** Episodes where something happened to the entity, ascending and distinct. */
export function episodeStops(history: readonly Pick<StoredEvent, "at">[]): number[] {
  return [...new Set(history.map((e) => e.at.episode))].sort((a, b) => a - b);
}

/** Bounds of the story-time slider: from episode 0 to the entity's last change (at least 1). */
export function episodeRange(history: readonly Pick<StoredEvent, "at">[]): [number, number] {
  const stops = episodeStops(history);
  return [0, Math.max(1, stops.at(-1) ?? 0)];
}

function value(v: unknown): string {
  return typeof v === "string" ? v : JSON.stringify(v);
}

function named(names: Names, id: string | null | undefined, fallback = "—"): string {
  if (!id) return fallback;
  return names.get(id) ?? id;
}

/** `names`, with the statement of each fact these events declare: a fact has no other name. */
export function withFacts(names: Names, events: readonly CanonEvent[]): Names {
  const all = new Map(names);
  for (const e of events) if (e.type === "FactDeclared") all.set(e.fact_id, e.statement);
  return all;
}

/** −0,5, +1: how strong a relation is, for or against. */
function signed(n: number): string {
  return `${n < 0 ? "−" : "+"}${Math.abs(n).toLocaleString("fr-FR")}`;
}

/** Whom an event happens to: its sentence is read after their name. Null: to no one. */
export function eventSubject(event: CanonEvent, subjectId?: string | null): string | null {
  switch (event.type) {
    case "EntityCreated": // says their name itself
      return null;
    case "PropTransferred":
    case "PropTransformed":
      return event.prop_id;
    case "KnowledgeGained":
    case "EmotionSet":
      return event.character_id;
    case "RelationshipChanged":
      return event.a;
    case "CapsuleVersionPublished":
      return event.entity_id;
    default:
      return subjectId ?? null;
  }
}

/** Events told with a verb: « Mira va à la laverie »; the others name a thing. */
const TOLD: ReadonlySet<CanonEvent["type"]> = new Set([
  "Moved",
  "KnowledgeGained",
  "PropTransferred",
  "PropTransformed",
]);

/** The whole sentence, for a list that draws no portrait: « Mira apprend : … ». */
export function tellEvent(event: CanonEvent, names: Names, subjectId?: string | null): string {
  const said = describeEvent(event, names);
  const subject = eventSubject(event, subjectId);
  const who = subject ? names.get(subject) : undefined;
  if (!who) return said;
  return TOLD.has(event.type)
    ? `${who} ${said.charAt(0).toLowerCase()}${said.slice(1)}`
    : `${who} · ${said}`;
}

/** « yellow-raincoat » is how the canon files a look; a person reads « yellow raincoat ». */
const fromSlug = (slug: string) => slug.replaceAll("-", " ");

/** What an event says, after the name of whom it happens to (`eventSubject`). */
export function describeEvent(event: CanonEvent, names: Names = new Map()): string {
  switch (event.type) {
    case "EntityCreated":
      return `Création : ${event.name}`;
    case "CoreAttributeSet":
    case "SurfaceAttributeSet":
      return `${fieldLabel(ALL_FIELDS, event.attr)} : ${value(event.value)}`;
    case "OutfitChanged":
      return `Tenue : ${fromSlug(event.outfit_slug)}`;
    case "ConditionChanged":
      return `${event.active ? "Condition ajoutée" : "Condition retirée"} : ${conditionLabel(event)}`;
    case "Moved":
      return `Va à ${named(names, event.location_id)}${event.mark ? ` (${event.mark})` : ""}`;
    case "PropTransferred":
      return `Passe de ${named(names, event.from_ref, "personne")} à ${named(names, event.to_ref, "personne")}`;
    case "PropTransformed":
      return `Se transforme en ${fromSlug(event.into_slug)} : ${event.description}`;
    case "FactDeclared":
      return `${event.truth ? "Fait" : "Fait (faux)"} : ${event.statement}`;
    case "KnowledgeGained":
      return `${event.belief ? "Apprend" : "Ne croit plus"} : ${named(names, event.fact_id)}`;
    case "RelationshipChanged":
      return `Avec ${named(names, event.b)}, ${event.kind} : ${signed(event.value)}`;
    case "EmotionSet":
      return `Émotion : ${event.label}`;
    case "ThreadOpened":
      return `Fil ouvert : ${event.setup}`;
    case "ThreadPaidOff":
      return `Fil résolu : ${event.payoff}`;
    case "AnomalyRecorded":
      return `Exception admise : ${event.description}`;
    case "CapsuleVersionPublished":
      return event.version === 1
        ? "Références officielles (v1)"
        : `Nouvelle version de ses références (v${event.version})`;
    case "EpisodePublished":
      return "Épisode publié";
    case "Retcon":
      return `Correction : ${event.reason}`;
  }
}

/** The state attributes worth showing, as label/value rows. */
export function stateRows(state: EntityState, names: Names = new Map()): [string, string][] {
  const rows: [string, string][] = [];
  if (state.outfit) rows.push(["Tenue", state.outfit]);
  if (state.location_id) {
    rows.push(["Lieu", named(names, state.location_id) + (state.mark ? ` (${state.mark})` : "")]);
  }
  if (state.holder_id) rows.push(["Tenu par", named(names, state.holder_id)]);
  if (state.form) rows.push(["Forme", `${state.form.slug} : ${state.form.description}`]);
  if (state.emotion) rows.push(["Émotion", state.emotion.label]);
  return rows;
}
