/**
 * What the studio finds in a clip and the ways to repair it, in the creator's words
 * (docs/plan.md 15 and 17; tickets M6-05 to M6-07). Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import type { Line, Take } from "./episode";
import { shotNumber } from "./episode";

type Schemas = components["schemas"];
export type Defect = Schemas["DefectOut"];
export type DefectCode = Defect["code"];
export type Repairs = Schemas["RepairsOut"];
export type RepairOption = Schemas["RepairOptionOut"];
export type RepairOperator = RepairOption["operator"];

export const DEFECT_LABELS: Record<DefectCode, string> = {
  ID_DRIFT: "Personnage qui se transforme",
  ID_SWAP: "Personnages échangés",
  MISSING_ENTITY: "Quelqu’un ou quelque chose manque",
  EXTRA_ENTITY: "Personnage en trop",
  OUTFIT_MISMATCH: "Mauvaise tenue",
  CONTRACT_VIOLATION: "Détail contraire au plan",
  PROP_WRONG: "Objet différent",
  SPATIAL_MISMATCH: "Mauvais placement",
  DIALOGUE_MISMATCH: "Réplique différente",
  WRONG_SPEAKER: "Réplique dite par un autre",
  LIPSYNC_OFFSET: "Lèvres décalées",
  STYLE_DRIFT: "Style différent",
  COMPOSITE_LOOK: "Personnage collé sur le décor",
  CONTINUITY_BREAK: "Ne se suit pas",
  INTENT_MISMATCH: "Intention absente",
  ARTIFACT: "Défaut visible",
  DURATION_MISMATCH: "Durée différente",
};

/** The kind of defect, with whom it is about. */
export function defectTitle(d: Pick<Defect, "code" | "entity" | "origin">): string {
  if (d.origin === "human")
    return d.code === "DIALOGUE_MISMATCH" ? "Votre note sur la voix" : "Votre note";
  if (!d.entity) return DEFECT_LABELS[d.code];
  if (d.code === "MISSING_ENTITY") return `${d.entity.name} manque à l’image`;
  return `${DEFECT_LABELS[d.code]} : ${d.entity.name}`;
}

/** « 0:02,5 »: a moment of a clip, to the half second. */
export function clipTime(seconds: number): string {
  const half = Math.round(seconds * 2) / 2;
  const whole = Math.floor(half);
  const text = `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
  return half === whole ? text : `${text},5`;
}

/** « Plan 2 · 0:05 à 0:07 »: where a defect is seen. */
export function defectWhere(d: Pick<Defect, "shot" | "start_s" | "end_s">): string {
  const from = clipTime(d.start_s);
  const to = clipTime(d.end_s);
  const when = from === to ? `à ${from}` : `${from} à ${to}`;
  return d.shot ? `Plan ${shotNumber(d.shot)} · ${when}` : when;
}

const isOpen = (d: Defect) => d.status === "open" || d.status === "repairing";
/** What is wrong and still there, the studio being sure of it. */
export function sureDefects(take: Pick<Take, "defects">): Defect[] {
  return take.defects.filter((d) => d.sure && isOpen(d));
}
/** What may be wrong: to look at, not to repair on its own. */
export function doubts(take: Pick<Take, "defects">): Defect[] {
  return take.defects.filter((d) => !d.sure && isOpen(d));
}

/** What a person said is no defect: it no longer counts, and can count again. */
export function setAside(take: Pick<Take, "defects">): Defect[] {
  return take.defects.filter((d) => d.status === "wontfix");
}
/** This take can be repaired: a note on it leads somewhere. */
export function isNotable(take: Pick<Take, "status" | "clip">): boolean {
  return (
    take.clip !== null &&
    ["failed_qc", "needs_review", "accepted", "rejected"].includes(take.status)
  );
}

export type VerdictTone = "good" | "bad" | "unknown";
/** What the studio says of a clip it read; null while it has not. */
export function takeVerdict(
  take: Pick<Take, "checked" | "defects" | "unseen" | "confidence">,
): { tone: VerdictTone; text: string } | null {
  if (!take.checked) return null;
  const sure = sureDefects(take).length;
  if (sure > 0)
    return { tone: "bad", text: sure > 1 ? `${sure} défauts à réparer` : "Un défaut à réparer" };
  if (take.confidence === null)
    return { tone: "unknown", text: "Vérification incomplète : regardez ce clip vous-même" };
  if (doubts(take).length > 0) return { tone: "unknown", text: "Aucun défaut sûr, un doute" };
  return { tone: "good", text: "Vérifié : rien à signaler" };
}

/** A take nothing speaks against: it can be kept with the others. */
export function isClean(take: Pick<Take, "defects">): boolean {
  return sureDefects(take).length === 0;
}

export interface RepairWay {
  title: string;
  what: string;
}

const short = (text: string) => (text.length > 60 ? `${text.slice(0, 57).trimEnd()}…` : text);

/** What a way to repair does, and what it leaves alone. */
export function repairWay(option: RepairOption, lines: readonly Line[] = []): RepairWay {
  switch (option.operator) {
    case "edit":
      return {
        title: "Corriger ce détail",
        what: "Le modèle retouche le clip et garde tout le reste.",
      };
    case "trim_continue":
      return {
        title: option.cut_s === null ? "Refaire la fin" : `Refaire après ${clipTime(option.cut_s)}`,
        what: "Le début, qui est bon, est gardé ; la suite est filmée de nouveau.",
      };
    case "regenerate_shot":
      return {
        title: option.shot ? `Refaire le plan ${shotNumber(option.shot)}` : "Refaire ce plan",
        what: "Ce plan est filmé de nouveau, puis remis à sa place dans le clip.",
      };
    case "redub": {
      const line = lines.find((l) => l.line_id === option.line);
      return {
        title: line ? `Redire « ${short(line.text)} »` : "Redire la réplique",
        what: "Seul le son de cette réplique change ; les images restent.",
      };
    }
    case "regenerate_unit":
      return {
        title: "Refaire tout le clip",
        what: "Une autre prise complète, en disant ce qui n’allait pas.",
      };
  }
}

/** One option among the others, as the server names it. */
export const wayKey = (o: Pick<RepairOption, "operator" | "shot" | "line">) =>
  [o.operator, o.shot ?? "", o.line ?? ""].join("|");

/** « Corrige « On ne voit pas Gus » » and what came of it, for a take made to repair another. */
export function repairStory(take: Pick<Take, "repairs">): string | null {
  const made = take.repairs;
  if (!made) return null;
  const what =
    made.defects.length === 0
      ? "Faite pour corriger la prise d’avant"
      : `Faite pour corriger : ${made.defects.map((d) => d.replace(/\.$/, "")).join(" ; ")}`;
  if (made.succeeded === null || made.succeeded === undefined) return `${what}.`;
  return made.succeeded ? `${what}. C’est réglé.` : `${what}. Ce n’est pas réglé.`;
}
