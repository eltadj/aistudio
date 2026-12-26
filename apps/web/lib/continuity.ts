/**
 * What stays the same from one shot to the next (ST-44 to ST-48, ADR 0023), in the creator's
 * words: the sheet written before anything is drawn, and the remarks. Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { type StoryboardShot, shotNumber } from "./episode";
import type { Choice } from "./meta";

type Schemas = components["schemas"];
export type Continuity = Schemas["ContinuityOut"];
export type ContinuitySheet = NonNullable<Continuity["sheet"]>;
export type Look = ContinuitySheet["looks"][number];
export type Room = ContinuitySheet["rooms"][number];
export type SheetLine = ContinuitySheet["shots"][number];
export type SheetChanges = Partial<Schemas["SheetChanges"]>;
export type ContinuityNote = Schemas["ContinuityNoteOut"];
export type Topic = ContinuityNote["note"]["topic"];
export type Dressed = Continuity["people"][number];

export const TOPIC_LABELS: Record<Topic, string> = {
  clothes: "Vêtements",
  shoes: "Chaussures",
  hair: "Coiffure",
  face: "Visage",
  jewellery: "Bijoux",
  hands: "Mains",
  props: "Objets",
  room: "Décor",
  light: "Lumière",
  action: "Geste",
  story: "Histoire",
  drawing: "Dessin",
  sound: "Son",
  rhythm: "Rythme",
};

/** « Plan 4 », « Plans 3 et 4 », « Plans 1, 2 et 5 », « Plans 3 à 9 ». */
export function plansLabel(shots: readonly string[]): string {
  const n = shots.map(shotNumber).sort((a, b) => a - b);
  if (n.length === 0) return "Tout l’épisode";
  if (n.length === 1) return `Plan ${n[0]}`;
  const row = n.every((x, i) => i === 0 || x === n[i - 1]! + 1);
  if (row && n.length > 2) return `Plans ${n[0]} à ${n.at(-1)}`;
  return `Plans ${n.slice(0, -1).join(", ")} et ${n.at(-1)}`;
}

/** The remarks a person must answer first, then the others, then those already answered. */
export function sortNotes(notes: readonly ContinuityNote[]): ContinuityNote[] {
  const rank = (n: ContinuityNote) => (n.blocking ? 0 : n.intended ? 2 : 1);
  return [...notes].sort((a, b) => rank(a) - rank(b));
}

/** Clothes no approved image shows: a matter of the wardrobe, not of a shot to draw again. */
export const isMissingOutfit = (n: ContinuityNote) => n.note.look_id !== null;

/** The images the unanswered remarks say are wrong, each once. */
export function imagesToRedo(notes: readonly ContinuityNote[]): string[] {
  const wrong = notes.flatMap((n) => (n.blocking && n.note.redo ? [n.note.redo] : []));
  return [...new Set(wrong)];
}

/** The shot whose image a remark asks to draw again; null: the images are not to blame. */
export function redoOf(n: ContinuityNote, shots: readonly StoryboardShot[]): StoryboardShot | null {
  return shots.find((s) => s.key === n.note.redo) ?? null;
}

/** The shot a remark on the film asks to film again; one that stops it always has one. */
export function filmedAgain(n: ContinuityNote): string | null {
  return n.note.redo ?? (n.blocking ? (n.note.shots.at(-1) ?? null) : null);
}

/** What saying yes to it means. */
export function intendedLabel(n: ContinuityNote): string {
  return isMissingOutfit(n) ? "Dessiner d’après les mots" : "C’est voulu";
}

export function answeredLabel(n: ContinuityNote): string {
  return isMissingOutfit(n)
    ? "Vous avez choisi : dessiner d’après les mots."
    : "Vous avez dit : c’est voulu.";
}

export const outfitOf = (look: Look) => look.outfit ?? (look.pictured ? "usual" : "missing");

/** What a look may be: the clothes of the approved images, or words alone. */
export function outfitChoices(look: Look, people: readonly Dressed[]): Choice[] {
  const who = people.find((p) => p.entity_id === look.entity.entity_id);
  const known = [
    { value: "usual", label: "Tenue habituelle" },
    ...(who?.outfits ?? []).map((o) => ({ value: o.slug, label: o.name })),
    { value: "missing", label: "Aucune image : les mots seuls" },
  ];
  const own = outfitOf(look);
  return known.some((c) => c.value === own) ? known : [...known, { value: own, label: own }];
}

/** « 2 tenues, 1 lieu ». */
export function sheetSummary(sheet: ContinuitySheet): string {
  const count = (n: number, one: string, many: string) => `${n} ${n > 1 ? many : one}`;
  return [
    count(sheet.looks.length, "tenue", "tenues"),
    count(sheet.rooms.length, "lieu", "lieux"),
  ].join(", ");
}

/** The parts of a look, and of a shot, in the order they are read. */
export const LOOK_PARTS = [
  { key: "clothes", label: "Vêtements" },
  { key: "shoes", label: "Chaussures" },
  { key: "hair", label: "Coiffure" },
  { key: "jewellery", label: "Bijoux" },
] as const;
export const LINE_PARTS = [
  { key: "action", label: "Geste, étape par étape" },
  { key: "things", label: "Objets" },
  { key: "light", label: "Lumière" },
  { key: "behind", label: "Derrière eux" },
] as const;
