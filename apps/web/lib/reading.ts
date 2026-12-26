/**
 * What the studio read in a take, on the time of the clip (S15; ticket M7-03): the words of
 * what it looked at, and the geometry of the defects and of the likeness. Pure, so unit-tested;
 * the drawing is `components/production/take-timeline.tsx`.
 */
import type { components } from "@studio/ts-types/api";
import { type Clip, type Line, type Take, TAKE_LABELS, clipName } from "./episode";
import { assetMedia } from "./lab";
import type { MediaItem } from "./media";
import { type Defect, defectTitle, isNotable } from "./quality";

type Schemas = components["schemas"];
export type TakeReading = Schemas["TakeReadingOut"];
export type LookedAt = TakeReading["looked_at"][number];
export type Likeness = TakeReading["likeness"][number];
export type LabVideos = Schemas["LabVideosOut"];
export type LabVideo = LabVideos["videos"][number];

/** « Prise 2 »: takes are counted from the first one made; `takes` has the last one first. */
export function takeNumber(clip: Pick<Clip, "takes">, takeId: string): number {
  const at = clip.takes.findIndex((t) => t.id === takeId);
  return at < 0 ? 0 : clip.takes.length - at;
}

/** The takes of the clips as the viewer shows them; `lines` are those of each clip. */
export function takeFilms(
  clips: readonly Clip[],
  linesOf: (clip: Clip) => readonly Line[],
  episodeId: string,
  readOnly: boolean,
): MediaItem[] {
  return clips.flatMap((clip) =>
    clip.takes.flatMap((t) =>
      t.clip
        ? [
            {
              ...assetMedia(
                t.clip,
                `${clipName(clip.unit.key)}, ${TAKE_LABELS[t.status].toLowerCase()}`,
              ),
              id: t.id,
              generationId: t.generation_id,
              take:
                !readOnly && isNotable(t) ? { id: t.id, episodeId, lines: linesOf(clip) } : null,
            },
          ]
        : [],
    ),
  );
}

// ------------------------------------------------------------------ what was looked at
/** What must be right in a clip, by the defect it would be otherwise. */
const RIGHT: Record<NonNullable<LookedAt["code"]>, (who: string | null) => string> = {
  ID_DRIFT: (who) => (who ? `${who} est reconnaissable` : "Chacun est reconnaissable"),
  ID_SWAP: () => "Personne n’est pris pour un autre",
  MISSING_ENTITY: (who) => (who ? `${who} est à l’image` : "Tout ce qui doit être là y est"),
  EXTRA_ENTITY: () => "Aucun personnage en trop",
  OUTFIT_MISMATCH: (who) => (who ? `La tenue de ${who}` : "Les tenues"),
  CONTRACT_VIOLATION: () => "Le plan est respecté",
  PROP_WRONG: (who) => (who ? `${who} est le bon objet` : "Les objets sont les bons"),
  SPATIAL_MISMATCH: (who) => (who ? `${who} est à la bonne place` : "Chacun est à sa place"),
  DIALOGUE_MISMATCH: () => "Les répliques sont dites",
  WRONG_SPEAKER: () => "La bonne personne parle",
  LIPSYNC_OFFSET: () => "Les lèvres suivent la voix",
  STYLE_DRIFT: () => "Le style de l’univers",
  COMPOSITE_LOOK: () => "Personnages et décor vont ensemble",
  CONTINUITY_BREAK: () => "Rien ne change sans raison",
  INTENT_MISMATCH: () => "L’action demandée se voit",
  ARTIFACT: () => "Aucun défaut visible",
  DURATION_MISMATCH: () => "La durée demandée",
};

/** What was checked, said as it should be: « Zoé est à l’image ». */
export function lookedAtText(check: Pick<LookedAt, "kind" | "code" | "entity">): string {
  if (check.kind === "extra_cut") return "Pas de coupe en trop";
  if (check.kind === "place") return "Le bon décor";
  return check.code ? RIGHT[check.code](check.entity?.name ?? null) : "Le clip se lit";
}

/** The same, once it is wrong: « Gus manque à l’image ». */
function wrongText({ kind, code, entity }: Pick<LookedAt, "kind" | "code" | "entity">): string {
  if (kind === "extra_cut") return "Une coupe en trop";
  if (kind === "place") return "Mauvais décor";
  return code ? defectTitle({ code, entity, origin: "perception" }) : "Le clip ne se lit pas";
}

export interface CheckLine {
  text: string;
  /** Null: it could not be told. */
  right: boolean | null;
  /** The shots it was looked at in. */
  shots: string[];
  /** What was seen or heard instead. */
  seen: string[];
}

/** The checks grouped by what they say, those that are wrong first: the same thing looked at in
 * three shots is one line. */
export function checkLines(checks: readonly LookedAt[]): CheckLine[] {
  const lines = new Map<string, CheckLine>();
  for (const check of checks) {
    const wanted = lookedAtText(check);
    const line = lines.get(wanted) ?? { text: wanted, right: true, shots: [], seen: [] };
    const { right, shot, seen } = check;
    // One wrong answer is enough; one unknown is told unless something is wrong. The shots are
    // those the worst answer is about.
    if (rank(right) < rank(line.right)) {
      line.right = right;
      line.shots = [];
      if (right === false) line.text = wrongText(check);
    }
    if (shot && right === line.right && !line.shots.includes(shot)) line.shots.push(shot);
    if (seen && !line.seen.includes(seen)) line.seen.push(seen);
    lines.set(wanted, line);
  }
  return [...lines.values()].sort((a, b) => rank(a.right) - rank(b.right));
}
const rank = (right: boolean | null) => (right === false ? 0 : right === null ? 1 : 2);

// ------------------------------------------------------------------ on the time of the clip
/** Where a moment is on the axis, in percent. */
export function at(seconds: number, durationS: number): number {
  if (durationS <= 0) return 0;
  return Math.min(100, Math.max(0, (seconds / durationS) * 100));
}

export interface Mark {
  defect: Defect;
  left: number;
  width: number;
  /** Its row: two defects at the same time are drawn one under the other. */
  row: number;
}

/** The defects that count, as bars on the time of the clip. `least`: the narrowest one, in
 * percent, so that a single image can still be seen and clicked. */
export function defectMarks(defects: readonly Defect[], durationS: number, least = 3): Mark[] {
  const ends: number[] = []; // where each row stops
  return defects
    .filter((d) => d.status !== "wontfix")
    .sort((a, b) => a.start_s - b.start_s || b.end_s - a.end_s)
    .map((defect) => {
      const from = at(defect.start_s, durationS);
      const width = Math.max(least, at(defect.end_s, durationS) - from);
      const left = Math.min(from, 100 - width);
      const free = ends.findIndex((end) => end <= left);
      const row = free < 0 ? ends.length : free;
      ends[row] = left + width;
      return { defect, left, width, row };
    });
}

/** The likeness drawn from 0 to 1, as a path in a 100 × 100 box. */
export function curvePath(curve: Likeness["curve"], durationS: number): string {
  return curve
    .map((p, i) => `${i ? "L" : "M"} ${at(p.at_s, durationS).toFixed(2)} ${level(p.value)}`)
    .join(" ");
}

/** From the top of the drawing, in percent. */
export function level(value: number): number {
  return Math.round((1 - Math.min(1, Math.max(0, value))) * 10_000) / 100;
}

/** The point of a curve nearest to a moment. */
export function nearest(curve: Likeness["curve"], seconds: number) {
  return curve.reduce<Likeness["curve"][number] | null>(
    (best, p) => (best && Math.abs(best.at_s - seconds) <= Math.abs(p.at_s - seconds) ? best : p),
    null,
  );
}

/** « 0,82 ». */
export function likenessText(value: number): string {
  return value.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** The colours of the curves, in this order, never cycled: past them, the table says it all. */
export const SERIES = [
  { line: "text-series-1", key: "bg-series-1" },
  { line: "text-series-2", key: "bg-series-2" },
  { line: "text-series-3", key: "bg-series-3" },
  { line: "text-series-4", key: "bg-series-4" },
] as const;

// ------------------------------------------------------------------ a video of the Lab
/** Why a video of the Lab cannot be a take of this clip; null: it can. */
export function misfitText(
  video: Pick<LabVideo, "misfit" | "asset">,
  clip: Pick<LabVideos, "aspect" | "duration_s">,
): string | null {
  if (video.misfit === "shape") return `Pas au format ${clip.aspect}`;
  if (video.misfit === "length")
    return `Dure ${Math.round((video.asset.duration_ms ?? 0) / 1000)} s, le clip ${clip.duration_s} s`;
  return null;
}

/** « Vient du Lab : Le saut de Gus ». */
export function adoptedStory(take: Pick<Take, "adopted_from">): string | null {
  return take.adopted_from ? `Vient du Lab : ${take.adopted_from.title}` : null;
}
