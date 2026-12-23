/** Pure helpers that turn canon data from the API into French labels for the console. */
import type { components } from "@studio/ts-types/api";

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

export function describeEvent(event: CanonEvent, names: Names = new Map()): string {
  switch (event.type) {
    case "EntityCreated":
      return `Création : ${event.name}`;
    case "CoreAttributeSet":
      return `Attribut de base « ${event.attr} » = ${value(event.value)}`;
    case "SurfaceAttributeSet":
      return `Attribut « ${event.attr} » = ${value(event.value)}`;
    case "OutfitChanged":
      return `Tenue : ${event.outfit_slug}`;
    case "ConditionChanged":
      return `${event.active ? "Condition ajoutée" : "Condition retirée"} : ${conditionLabel(event)}`;
    case "Moved":
      return `Va à ${named(names, event.location_id)}${event.mark ? ` (${event.mark})` : ""}`;
    case "PropTransferred":
      return `${named(names, event.prop_id)} : ${named(names, event.from_ref, "personne")} → ${named(names, event.to_ref, "personne")}`;
    case "PropTransformed":
      return `Se transforme en ${event.into_slug} : ${event.description}`;
    case "FactDeclared":
      return `${event.truth ? "Fait" : "Fait (faux)"} : ${event.statement}`;
    case "KnowledgeGained":
      return `${named(names, event.character_id)} ${event.belief ? "apprend" : "ne croit plus"} : ${named(names, event.fact_id)}`;
    case "RelationshipChanged":
      return `Relation ${event.kind} ${named(names, event.a)} – ${named(names, event.b)} : ${event.value}`;
    case "EmotionSet":
      return `Émotion : ${event.label}`;
    case "ThreadOpened":
      return `Fil ouvert : ${event.setup}`;
    case "ThreadPaidOff":
      return `Fil résolu : ${event.payoff}`;
    case "AnomalyRecorded":
      return `Anomalie (${event.rule_id}) : ${event.description}`;
    case "CapsuleVersionPublished":
      return `Capsule de ${named(names, event.entity_id)} : version ${event.version}`;
    case "EpisodePublished":
      return `Publication de la branche ${event.branch}`;
    case "Retcon":
      return `Retcon : ${event.reason}`;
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
