/**
 * The voice studio (docs/plan.md, S10; L2-07): the ready voices and how they are filtered, who
 * can speak, the same line said by several voices, dialogues line by line. Pure logic; the
 * screens are components/lab/voice.
 */
import type { components } from "@studio/ts-types/api";
import type { Generation, GenerationOutput } from "./lab";

export type ReadyVoice = components["schemas"]["ReadyVoiceOut"];
export type UniverseVoice = components["schemas"]["UniverseVoiceOut"];
export type VoiceRef = components["schemas"]["VoiceRef"];
export type LineIn = components["schemas"]["LineIn"];
export type LinesKind = components["schemas"]["LinesIn"]["set"];

/** Limits of config/voices.yaml, which the server checks. */
export const MAX_VOICES = 4;
export const MAX_LINES = 12;
export const MAX_LINE_CHARS = 600;

export type VoiceGender = ReadyVoice["gender"];
export type VoiceAge = ReadyVoice["age"];
export const GENDER_LABELS: Record<VoiceGender, string> = {
  woman: "Femme",
  man: "Homme",
  neutral: "Neutre",
};
export const AGE_LABELS: Record<VoiceAge, string> = {
  child: "Enfant",
  young: "Jeune",
  adult: "Adulte",
  senior: "Âgée",
};

export interface VoiceFilters {
  gender: VoiceGender | null;
  age: VoiceAge | null;
}

const words = (list: string) => new RegExp(`(^|[^\\p{L}])(${list})(?=$|[^\\p{L}])`, "iu");
const GENDERS: [VoiceGender, RegExp][] = [
  ["woman", words("woman|women|female|girl|lady|femme|féminine|fille|fillette|dame")],
  ["man", words("man|men|male|boy|guy|homme|masculine|garçon|monsieur")],
];
const AGES: [VoiceAge, RegExp][] = [
  ["child", words("child|kid|little girl|little boy|enfant|fillette|gamin|gamine")],
  ["senior", words("old|elderly|senior|aged|âgé|âgée|vieux|vieil|vieille|grand-mère|grand-père")],
  ["young", words("young|teen|teenage|girl|boy|jeune|ado|adolescent|adolescente")],
];

/** What a written description says of a voice: the gender filters the library, the age orders
 * it. Null when it says nothing. */
export function heard(description: string): VoiceFilters {
  const first = <T extends string>(table: [T, RegExp][]) =>
    table
      .map(([value, pattern]) => [value, description.search(pattern)] as const)
      .filter(([, at]) => at >= 0)
      .sort((a, b) => a[1] - b[1])[0]?.[0] ?? null;
  return {
    gender: first(GENDERS),
    age: AGES.find(([, pattern]) => pattern.test(description))?.[0] ?? null,
  };
}

/** The voices under the filters, those of the age looked for first. */
export function filterVoices(
  voices: readonly ReadyVoice[],
  filters: VoiceFilters,
  age: VoiceAge | null = null,
): ReadyVoice[] {
  return voices
    .filter(
      (v) =>
        (filters.gender === null || v.gender === filters.gender) &&
        (filters.age === null || v.age === filters.age),
    )
    .sort((a, b) => Number(b.age === age) - Number(a.age === age));
}

/** Somebody who can speak: a ready voice, a character, a voice designed here. */
export interface Speaker {
  key: string;
  name: string;
  detail: string;
  voice: VoiceRef;
  group: "characters" | "designed" | "ready";
  entityId: string | null;
}
export const SPEAKER_GROUPS: { value: Speaker["group"]; label: string }[] = [
  { value: "characters", label: "Personnages" },
  { value: "designed", label: "Voix conçues ici" },
  { value: "ready", label: "Voix prêtes" },
];

export const voiceKey = (v: VoiceRef) => v.asset_id ?? `${v.backend_id}/${v.voice_id}`;

export function readySpeaker(v: ReadyVoice): Speaker {
  const voice = { backend_id: v.backend_id, voice_id: v.voice_id };
  return {
    key: voiceKey(voice),
    name: v.voice_id,
    detail: v.tones.join(", "),
    voice,
    group: "ready",
    entityId: null,
  };
}

export function characterSpeaker(v: UniverseVoice): Speaker {
  const voice = { asset_id: v.asset.id };
  return {
    key: voiceKey(voice),
    name: v.name,
    detail: "sa voix",
    voice,
    group: "characters",
    entityId: v.entity_id,
  };
}

/** The previews of the designs, newest design first: « Voix 2 » or « Voix 2 · essai 1 ». */
export function designedSpeakers(designs: readonly Generation[]): Speaker[] {
  const done = designs.filter((g) => g.outputs.length > 0);
  return done.flatMap((g, i) =>
    [...g.outputs]
      .filter((o) => o.state !== "rejected")
      .sort((a, b) => a.index - b.index)
      .map((o) => {
        const voice = { asset_id: o.asset.id };
        return {
          key: voiceKey(voice),
          name:
            done.length > 1
              ? `Voix ${o.index + 1} · essai ${done.length - i}`
              : `Voix ${o.index + 1}`,
          detail: "conçue ici",
          voice,
          group: "designed" as const,
          entityId: null,
        };
      }),
  );
}

/** Everyone who can speak, once each: a character whose voice was designed here is the
 * character. */
export function speakers(
  universe: readonly UniverseVoice[],
  designs: readonly Generation[],
  ready: readonly ReadyVoice[],
): Speaker[] {
  const seen = new Set<string>();
  return [
    ...universe.filter((v) => v.speaks).map(characterSpeaker),
    ...designedSpeakers(designs),
    ...ready.map(readySpeaker),
  ].filter((s) => !seen.has(s.key) && seen.add(s.key));
}

/** The two voices a dialogue opens with: the character worked on, then another character;
 * ready voices of different genders when there is nobody. */
export function openingPair(
  all: readonly Speaker[],
  entityId: string | null,
  ready: readonly ReadyVoice[],
): [string, string] | null {
  const mine = all.find((s) => s.entityId !== null && s.entityId === entityId);
  const first = mine ?? all[0];
  if (!first) return null;
  const others = all.filter((s) => s.key !== first.key);
  const genderOf = (s: Speaker) => ready.find((v) => readySpeaker(v).key === s.key)?.gender;
  const second =
    others.find((s) => s.group === "characters") ??
    others.find((s) => s.group === first.group && genderOf(s) !== genderOf(first)) ??
    others.find((s) => s.group === "ready") ??
    others[0];
  return second ? [first.key, second.key] : null;
}

// ------------------------------------------------------------------ lines already said
export interface SpokenLine {
  index: number;
  speaker: string;
  text: string;
  voice: VoiceRef | null;
  /** The last generation of this line: a line said again replaces the one before. */
  generation: Generation;
  output: GenerationOutput | null;
}

export interface SpokenGroup {
  id: string;
  lines: SpokenLine[];
}

const WAITING = ["queued", "submitted", "running"];
export const isSpeaking = (g: Generation) => WAITING.includes(g.status);

/** The comparisons, or the dialogues, of an exploration: latest first, each in its order. */
export function spokenGroups(generations: readonly Generation[], kind: LinesKind): SpokenGroup[] {
  const groups = new Map<string, Map<number, Generation>>();
  const oldestFirst = [...generations].sort((a, b) => a.created_at.localeCompare(b.created_at));
  for (const g of oldestFirst) {
    const id = g.sheet?.set === kind ? g.sheet.group_id : null;
    if (!id) continue;
    if (!groups.has(id)) groups.set(id, new Map());
    const lines = groups.get(id)!;
    const before = lines.get(g.sheet!.rank);
    // A line that failed to be said again leaves the one that is heard.
    const failed = !isSpeaking(g) && g.outputs.length === 0;
    if (!(before && before.outputs.length > 0 && failed)) lines.set(g.sheet!.rank, g);
  }
  return [...groups.entries()].reverse().map(([id, lines]) => ({
    id,
    lines: [...lines.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([index, generation]) => ({
        index,
        speaker: generation.sheet?.cells[0]?.label ?? "",
        text: generation.prompt,
        voice: generation.sheet?.voice ?? null,
        generation,
        output: generation.outputs[0] ?? null,
      })),
  }));
}

/** Every line of the dialogue can be heard. */
export const isReadable = (group: SpokenGroup) => group.lines.every((l) => l.output !== null);

export const durationOf = (group: SpokenGroup) =>
  group.lines.reduce((ms, l) => ms + (l.output?.asset.duration_ms ?? 0), 0);

// ------------------------------------------------------------------ a dialogue being written
export interface DraftLine {
  id: number;
  /** 0 or 1: which of the two voices. */
  speaker: 0 | 1;
  text: string;
}

export const openingLines = (): DraftLine[] => [
  { id: 1, speaker: 0, text: "" },
  { id: 2, speaker: 1, text: "" },
];

/** One more line, for the other voice. */
export function addLine(lines: readonly DraftLine[]): DraftLine[] {
  const last = lines[lines.length - 1];
  const id = Math.max(0, ...lines.map((l) => l.id)) + 1;
  return [...lines, { id, speaker: last?.speaker === 0 ? 1 : 0, text: "" }];
}

/** What is sent: the lines with words, in order. */
export function dialogueLines(
  lines: readonly DraftLine[],
  pair: readonly [Speaker, Speaker],
): LineIn[] {
  return lines
    .filter((l) => l.text.trim())
    .map((l) => ({
      voice: pair[l.speaker].voice,
      speaker: pair[l.speaker].name,
      text: l.text.trim(),
    }));
}

/** Why the dialogue cannot be said, or null. */
export function dialogueBlocked(
  lines: readonly DraftLine[],
  pair: readonly [Speaker, Speaker] | null,
  disabled: boolean,
): string | null {
  if (disabled) return "Exploration archivée : restaurez-la pour lancer.";
  if (!pair) return "Il faut deux voix.";
  if (pair[0].key === pair[1].key) return "Choisissez deux voix différentes.";
  const said = lines.filter((l) => l.text.trim());
  if (said.length < 2) return "Écrivez au moins deux répliques.";
  return null;
}
