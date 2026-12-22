/**
 * Step 11, Voix (docs/plan.md 17.7; L1-09): a voice designed from a description, three
 * previews speaking a test line, one chosen. Pure logic; the screen is
 * components/lab/voice/design-voices.tsx; the rest of the voice studio is lib/voices.ts.
 */
import type { CapsuleItem } from "./capsule";
import type { Generation, GenerationOutput, GenerationSpec, Model } from "./lab";
import type { PromptDoc } from "@studio/ts-types/ir";
import type { Segment } from "./prompt-doc";

/** Previews a design asks for (the catalog caps it with `max_outputs`). */
export const PREVIEWS = 3;

/** Voice models able to design a voice, in the catalog's order: the first is the default. */
export function designModels(models: readonly Model[]): Model[] {
  return models.filter((m) => m.kind === "voice" && m.operators.includes("voice_design"));
}

/** Whether the studio can design a voice: true too while the catalogue is not read yet. */
export function canDesignVoice(models: readonly Model[]): boolean {
  return models.length === 0 || designModels(models).length > 0;
}

/** Whether anything makes voices here (ready or designed). */
export function hasVoices(models: readonly Model[]): boolean {
  return models.length === 0 || models.some((m) => m.kind === "voice");
}

/** The provider text of a description: its words, a mention by its name. */
export function plainText(doc: PromptDoc): string {
  return (doc.segments ?? [])
    .map((s: Segment) => ("text" in s ? s.text : "label" in s ? s.label : ""))
    .join("")
    .replace(/\s+/g, " ")
    .trim();
}

/** The line the previews speak when nobody wrote one: long enough for a voice design (the
 * providers ask for about 100 characters). */
export function defaultLine(name: string): string {
  return (
    `Bonjour, je m’appelle ${name.trim() || "personne"}. Je vous attendais : asseyez-vous, ` +
    "prenez votre temps, nous avons toute la nuit pour parler."
  );
}

/** The voice design the step launches: the description, the test line, three previews. */
export function voiceSpec(model: Model, description: string, line: string): GenerationSpec {
  return {
    ir_version: "1",
    media: "audio",
    operator: "voice_design",
    backend_id: model.backend_id,
    prompt: description,
    references: [],
    params: { text: line },
    n_outputs: Math.max(1, Math.min(PREVIEWS, model.limits.max_outputs)),
    instruction: "",
    source_asset_id: null,
    planner_version: null,
  };
}

/** Why the design cannot start, or null. */
export function designBlocked(
  model: Model | null,
  description: string,
  line: string,
  disabled: boolean,
): string | null {
  if (disabled) return "Exploration archivée : restaurez-la pour lancer.";
  if (!model) return "Aucun modèle ne conçoit de voix ici.";
  if (!description) return "Décrivez la voix.";
  if (!line.trim()) return "Écrivez une réplique d’essai.";
  return null;
}

/** Voice designs of the exploration, latest first (the feed's order). */
export function designs(generations: readonly Generation[]): Generation[] {
  return generations.filter((g) => g.media === "audio" && g.operator === "voice_design");
}

/** The line a sound says, as its WAV comment names it (`assets.meta.voice.text`). */
export function spokenLineOf(asset: Pick<GenerationOutput["asset"], "meta">): string | null {
  const voice = (asset.meta as { voice?: { text?: unknown } }).voice;
  return typeof voice?.text === "string" ? voice.text : null;
}

export const spokenLine = (output: GenerationOutput): string | null => spokenLineOf(output.asset);

/** The provider's name for the voice a preview proposes (or speaks with). */
export function voiceIdOf(output: Pick<GenerationOutput, "asset">): string | null {
  const voice = (output.asset.meta as { voice?: Record<string, unknown> }).voice;
  const id = voice?.generated_voice_id ?? voice?.voice_id;
  return typeof id === "string" ? id : null;
}

/** The entity's voice: its approved reference of role voice. */
export function chosenVoice(items: readonly CapsuleItem[]): CapsuleItem | null {
  return items.find((i) => i.role === "voice" && i.status === "approved") ?? null;
}
