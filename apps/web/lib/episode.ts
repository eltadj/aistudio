/**
 * An episode (S13, S14; docs/plan.md 17.5): the words of its stages, what the bar at its foot
 * says, and the edits of its script. Pure, so unit-tested; the screens add the buttons.
 */
import type { components } from "@studio/ts-types/api";
import type { PromptDoc } from "@studio/ts-types/ir";
import type { ReferenceOverride } from "./lab";
import type { Choice } from "./meta";
import { type Segment, normalizeSegments } from "./prompt-doc";
import { shortName } from "./studio-model";

type Schemas = components["schemas"];
export type Episode = Schemas["EpisodeOut"];
export type EpisodeCard = Schemas["EpisodeCardOut"];
export type EpisodeStatus = Episode["status"];
export type Episodes = Schemas["EpisodesOut"];
export type Story = Schemas["StoryIR"];
export type Scene = Schemas["SceneIR"];
export type Beat = Schemas["BeatIR"];
export type Line = Schemas["DialogueLine"];
export type EntityRef = Schemas["EntityRef"];
export type Storyboard = Schemas["StoryboardOut"];
export type StoryboardShot = Schemas["StoryboardShotOut"];
export type ShotLine = Schemas["ShotLineOut"];
export type ShotChanges = Schemas["ShotChanges"];
export type Clips = Schemas["ClipsOut"];
export type Clip = Schemas["ClipOut"];
export type Take = Schemas["TakeOut"];
export type Montage = Schemas["MontageOut"];
export type MontageCut = Montage["cuts"][number];
export type Opening = Montage["openings"][number];
export type OpeningKey = Opening["key"];
export type ExportFile = Montage["files"][number];
export type StepEstimate = Schemas["StepEstimateOut"];
export type EpisodeCosts = Schemas["EpisodeCostOut"];
export type Finding = Schemas["LintFinding"];
export type LaunchableStep = StepEstimate["step"];
export type Gate = "script" | "animatic" | "final";
export type Wait = NonNullable<Episode["waits"]>;

// ------------------------------------------------------------------ stages
export const STATUS_LABELS: Record<EpisodeStatus, string> = {
  draft: "À écrire",
  planning: "Écriture du script",
  script_review: "Script à relire",
  blocking: "Storyboard",
  animatic_review: "Animatique à valider",
  generating: "Clips",
  paused_budget: "Arrêté par le budget",
  final_review: "Montage à valider",
  publishing: "Publication",
  published: "Publié",
  abandoned: "Abandonné",
};

export const EPISODE_TABS = [
  { key: "script", label: "Script" },
  { key: "storyboard", label: "Storyboard" },
  { key: "clips", label: "Génération" },
  { key: "montage", label: "Montage" },
  { key: "export", label: "Export" },
  { key: "distribution", label: "Diffusion" },
] as const;
export type EpisodeTab = (typeof EPISODE_TABS)[number]["key"];

/** The tab where the episode's work is. */
export function workTab(episode: Pick<Episode, "status"> & Partial<Episode>): EpisodeTab {
  if (episode.doing === "assembly" || episode.problem?.step === "assembly") return "montage";
  if (episode.doing === "film_check") return "montage"; // of a published episode too
  switch (episode.status) {
    case "draft":
    case "planning":
    case "script_review":
      return "script";
    case "blocking":
    case "animatic_review":
      return "storyboard";
    case "final_review":
      return "montage";
    case "publishing":
    case "published":
      return "export";
    default:
      return "clips";
  }
}

export function tabOf(search: string, episode: Pick<Episode, "status">): EpisodeTab {
  const asked = new URLSearchParams(search).get("tab");
  return EPISODE_TABS.find((t) => t.key === asked)?.key ?? workTab(episode);
}

/** A tab opens once there is something in it. */
export function tabOpen(tab: EpisodeTab, episode: Pick<Episode, "status" | "drawn">): boolean {
  if (tab === "script") return true;
  if (tab === "montage")
    return ["final_review", "publishing", "published"].includes(episode.status);
  if (tab === "export") return ["publishing", "published"].includes(episode.status);
  if (tab === "distribution") return episode.status === "published";
  const later = !["draft", "planning", "script_review"].includes(episode.status);
  if (tab === "storyboard") return later;
  return later && episode.drawn && episode.status !== "blocking";
}

/** Where something made for an episode is worked on. */
export function episodeHref(id: string, media?: "image" | "video" | "audio"): string {
  if (!media) return `/e/${id}`;
  return `/e/${id}?tab=${media === "video" ? "clips" : "storyboard"}`;
}

/** The page of a shot (S15): its takes side by side; `take`: the one shown in detail. */
export function shotHref(episodeId: string, shotId: string, takeId?: string): string {
  return `/e/${episodeId}/shot/${shotId}${takeId ? `?take=${takeId}` : ""}`;
}

/** What a closed episode no longer lets change. */
export function isClosed(episode: Pick<Episode, "status">): boolean {
  return ["publishing", "published", "abandoned"].includes(episode.status);
}

/** What an episode of a list waits for, in a few words; null when it waits for nothing. */
export function waitLabel(waits: Wait | null): string | null {
  const labels: Record<Wait, string> = {
    script: "Script à demander",
    answer: "Une question sur le canon",
    script_gate: "Script à approuver",
    shots: "Découpage à lancer",
    continuity: "Continuité à régler",
    storyboard: "Images à dessiner",
    board_check: "Images à comparer",
    contradictions: "Images qui se contredisent",
    animatic_gate: "Animatique à approuver",
    clips: "Clips à générer",
    takes: "Prises à choisir",
    film_check: "Film à vérifier",
    film_notes: "Film qui se contredit",
    final_gate: "Montage à approuver",
  };
  return waits ? labels[waits] : null;
}

// ------------------------------------------------------------------ the bar
export type EpisodeAction =
  | { kind: "launch"; step: LaunchableStep; label: string }
  | { kind: "approve"; gate: Gate; label: string }
  | { kind: "keep"; label: string }
  | { kind: "resume"; label: string }
  | { kind: "distribute"; label: string }
  | { kind: "retry"; label: string };

export interface EpisodeNext {
  done: string;
  left: string;
  /** The studio is at work: nothing to press, a way to pause or stop. */
  working: boolean;
  action?: EpisodeAction;
  /** Where the action is taken; from another tab the bar leads there first. */
  tab: EpisodeTab;
}

const count = (n: number, one: string, many = `${one}s`) => `${n} ${n > 1 ? many : one}`;

export function storyCounts(story: Story): { scenes: number; lines: number } {
  return {
    scenes: story.scenes.length,
    lines: story.scenes.reduce(
      (sum, s) => sum + s.beats.reduce((n, b) => n + b.dialogue.length, 0),
      0,
    ),
  };
}

/** Steps that fail without anything to pay: they are only tried again. */
const FREE_STEPS = ["animatic", "assembly"];

/** What is done, what remains, and the one next action of the episode. */
export function episodeNext(e: Episode, ready = 0): EpisodeNext {
  const tab = workTab(e);
  const idle = { working: false, tab };
  const working = { working: true, tab };
  if (e.paused && !isClosed(e)) {
    return {
      ...idle,
      done: "L’épisode est en pause",
      left: "Ce qui était parti se termine ; rien d’autre ne commence.",
      action: { kind: "resume", label: "Reprendre" },
    };
  }
  switch (e.doing) {
    case "script":
      return {
        ...working,
        done: "Claude écrit le script",
        left: "Il relit d’abord le canon : comptez une à deux minutes.",
      };
    case "shots":
      return {
        ...working,
        done: "Script approuvé",
        left: "Claude le découpe en plans : cadrage, durée, qui est là.",
      };
    case "continuity":
      return {
        ...working,
        done: "Le découpage est prêt",
        left: "Claude écrit la fiche de continuité : qui porte quoi, où sont les meubles, ce que tient chaque main.",
      };
    case "storyboard":
      return {
        ...working,
        done: `Storyboard : ${e.done} sur ${e.total}`,
        left: "Les images arrivent une à une : chacune est dessinée d’après les précédentes.",
      };
    case "board_check":
      return {
        ...working,
        done: "Toutes les images sont là",
        left: "Claude les compare entre elles : visages, tenues, objets, meubles, lumière.",
      };
    case "animatic":
      return {
        ...working,
        done: "Toutes les images sont là",
        left: "L’animatique se monte, sans frais.",
      };
    case "clips":
      if (e.waits !== "takes") {
        return {
          ...working,
          done: `${count(e.done, "clip choisi", "clips choisis")} sur ${e.total}`,
          left: "Les clips arrivent un à un.",
        };
      }
      break;
    case "assembly":
      return {
        ...working,
        done: "Tous les clips sont choisis",
        left: `Le montage s’assemble, sans frais : ${e.done} ouverture${e.done > 1 ? "s" : ""} sur ${e.total}.`,
      };
    case "film_check":
      return {
        ...working,
        done: isClosed(e) ? "Épisode publié" : "Le film est monté",
        left: "Claude le regarde en entier : visages, tenues, décor, gestes, son.",
      };
    case "export":
      return {
        ...working,
        done: "Montage approuvé",
        left: `Les fichiers se préparent en pleine qualité : ${e.done} sur ${e.total}.`,
      };
    case "publication":
      return {
        ...working,
        done: "Montage approuvé",
        left: "Les faits de l’épisode entrent au canon.",
      };
  }
  switch (e.waits) {
    case "script":
      return {
        ...idle,
        done: e.problem ? "Le script n’a pas pu être écrit" : "Votre idée est enregistrée",
        left: "Claude écrit le script avec les personnages et les lieux du canon.",
        action: { kind: "launch", step: "script", label: "Écrire le script" },
      };
    case "answer":
      return {
        ...idle,
        done: "Votre idée contredit le canon",
        left: "Choisissez une des voies proposées, ou reformulez votre demande.",
      };
    case "script_gate": {
      const made = e.story ? storyCounts(e.story) : { scenes: 0, lines: 0 };
      return {
        ...idle,
        done: `Script prêt : ${count(made.scenes, "scène")}, ${count(made.lines, "réplique")}`,
        left: "Une fois approuvé, Claude le découpe en plans.",
        action: { kind: "approve", gate: "script", label: "Approuver le script" },
      };
    }
    case "shots":
      return {
        ...idle,
        done: "Script approuvé",
        left: "Il reste à le découper en plans.",
        action: { kind: "launch", step: "shots", label: "Découper en plans" },
      };
    case "continuity":
      return e.problem?.step === "continuity"
        ? {
            ...idle,
            done: "La fiche de continuité n’a pas pu être écrite",
            left: "Sans elle, chaque plan invente ses vêtements et ses meubles.",
            action: { kind: "launch", step: "continuity", label: "Écrire la fiche" },
          }
        : {
            ...idle,
            done: "La fiche de continuité attend une réponse",
            left: "Répondez aux remarques en rouge : rien n’est dessiné avant.",
          };
    case "storyboard":
      return {
        ...idle,
        done: e.done ? `Storyboard : ${e.done} sur ${e.total}` : "Le découpage est prêt",
        left: "Une image par plan, l’une après l’autre pour garder tenues et décor, et une voix par réplique.",
        action: {
          kind: "launch",
          step: "storyboard",
          label: e.done ? "Dessiner ce qui manque" : "Dessiner le storyboard",
        },
      };
    case "board_check":
      return {
        ...idle,
        done:
          e.problem?.step === "board_check"
            ? "Les images n’ont pas pu être comparées"
            : "Des images sont nouvelles",
        left: "Claude les regarde toutes ensemble avant que les clips partent d’elles.",
        action: { kind: "launch", step: "board_check", label: "Comparer les images" },
      };
    case "contradictions":
      return {
        ...idle,
        done: "Des images se contredisent",
        left: "Refaites celles qui sont fausses, ou dites que c’est voulu : les clips partiront d’elles.",
      };
    case "animatic_gate":
      return {
        ...idle,
        done: "L’animatique est prête",
        left: "Regardez-la : une fois approuvée, les clips peuvent être générés.",
        action: { kind: "approve", gate: "animatic", label: "Approuver l’animatique" },
      };
    case "clips":
      return {
        ...idle,
        done: e.done
          ? `${count(e.done, "clip choisi", "clips choisis")} sur ${e.total}`
          : "L’animatique est approuvée",
        left: "Chaque clip part de l’image validée de son plan, avec la voix de ceux qui parlent.",
        action: {
          kind: "launch",
          step: "clips",
          label: e.done ? "Générer ce qui manque" : "Générer les clips",
        },
      };
    case "takes":
      return {
        ...idle,
        done: `${count(e.done, "clip choisi", "clips choisis")} sur ${e.total}`,
        left: "Regardez les prises : gardez les bonnes, réparez ou refaites les autres.",
        ...(ready > 0 && {
          action: {
            kind: "keep" as const,
            label: ready > 1 ? `Garder les ${ready} prises prêtes` : "Garder la prise prête",
          },
        }),
      };
    case "film_check":
      return {
        ...idle,
        done:
          e.problem?.step === "film_check"
            ? "Le film n’a pas pu être vérifié"
            : "Le film a changé depuis qu’il a été vérifié",
        left: "Claude le regarde en entier avant la publication.",
        action: { kind: "launch", step: "film_check", label: "Vérifier le film" },
      };
    case "film_notes":
      return {
        ...idle,
        done: "Le film se contredit",
        left: "Refaites les plans en cause, ou dites que c’est voulu : la publication attend.",
      };
    case "final_gate":
      return {
        ...idle,
        done: "Le montage est prêt",
        left: "Une fois approuvé, l’épisode est publié et ses faits entrent au canon.",
        action: { kind: "approve", gate: "final", label: "Approuver et publier" },
      };
  }
  if (e.problem && FREE_STEPS.includes(e.problem.step)) {
    return {
      ...idle,
      done: "Une étape s’est arrêtée",
      left: "Elle ne coûte rien : elle peut être relancée.",
      action: { kind: "retry", label: "Réessayer" },
    };
  }
  if (e.status === "published") {
    return {
      ...idle,
      done: "Épisode publié",
      left: "Ses fichiers sont prêts, ses faits sont au canon. Il peut partir sur vos comptes.",
      action: { kind: "distribute", label: "Diffuser l’épisode" },
    };
  }
  if (e.status === "abandoned") {
    return {
      ...idle,
      done: "Épisode abandonné",
      left: "Rien n’est entré au canon ; ses images restent dans la galerie.",
    };
  }
  return { ...idle, done: STATUS_LABELS[e.status], left: "" };
}

/** The takes to keep together: the last one of each clip not chosen yet, when nothing sure
 *  speaks against it. The others are looked at one by one. */
export function readyTakes(clips: Clips | undefined): Take[] {
  return (clips?.clips ?? []).flatMap((c) => {
    if (c.unit.status === "approved") return [];
    const take = c.takes.find((t) => t.status === "needs_review");
    const wrong = take?.defects.some((d) => d.sure && d.status !== "fixed");
    return take && !wrong ? [take] : [];
  });
}

/** Whether the take the clip keeps, or the one to look at first. */
export function shownTake(clip: Clip): Take | null {
  return (
    clip.takes.find((t) => t.status === "accepted") ??
    clip.takes.find((t) => t.status === "needs_review") ??
    clip.takes.find((t) => t.clip) ??
    clip.takes[0] ??
    null
  );
}

export const TAKE_LABELS: Record<Take["status"], string> = {
  queued: "En attente",
  submitted: "Envoyée",
  budget_blocked: "Arrêtée par le budget",
  running: "En cours",
  provider_failed: "Nouvel essai",
  stored: "Reçue",
  perceiving: "Vérification",
  failed_qc: "À corriger",
  needs_review: "À regarder",
  accepted: "Gardée",
  repairing: "En correction",
  superseded: "Remplacée",
  rejected: "Écartée",
  abandoned: "Échec",
};

export function takeWorking(take: Pick<Take, "status">): boolean {
  return [
    "queued",
    "submitted",
    "running",
    "provider_failed",
    "stored",
    "perceiving",
    "repairing",
  ].includes(take.status);
}

/** « le clip A » of `ep14.uA`, in a sentence. */
export function theClip(unitKey: string): string {
  return `le ${clipName(unitKey).replace(/^C/, "c")}`;
}

/** « Clip A » of `ep14.uA`. */
export function clipName(unitKey: string): string {
  return `Clip ${unitKey.split(".u").at(-1)}`;
}

/** 4 for `ep14.sh04`. */
export function shotNumber(shotKey: string): number {
  return Number(shotKey.split(".sh").at(-1));
}

/** "Plans 1 à 3", "Plan 4". */
export function shotsLabel(keys: readonly string[]): string {
  const numbers = keys.map(shotNumber);
  const [first, last] = [numbers[0], numbers.at(-1)];
  return numbers.length > 1 ? `Plans ${first} à ${last}` : `Plan ${first ?? "?"}`;
}

/** A finding that should be dealt with before going on. */
export function isSerious(f: Pick<Finding, "severity">): boolean {
  return f.severity === "blocker" || f.severity === "high";
}

/** "7,5 s". */
export function seconds(value: number): string {
  return `${value.toLocaleString("fr-FR", { maximumFractionDigits: 1 })}\u202fs`;
}

/** What a launch makes: "5 images et 3 voix", "2 clips". */
export function makes(e: Pick<StepEstimate, "images" | "lines" | "clips">): string {
  return [
    e.images ? count(e.images, "image") : "",
    e.lines ? `${e.lines} voix` : "",
    e.clips ? count(e.clips, "clip") : "",
  ]
    .filter(Boolean)
    .join(" et ");
}

/** What the price of a launch holds besides what it makes: Claude's look at the whole. */
export function checks(
  e: Pick<StepEstimate, "check_usd" | "images" | "clips">,
  step: LaunchableStep,
): string {
  if (e.check_usd <= 0) return "";
  if (step === "clips") return "La vérification du film entier est comprise.";
  return step === "storyboard" ? "La comparaison des images est comprise." : "";
}

/** A cap that lets the episode be finished, with room for a few retakes. */
export function enoughBudget(totalUsd: number): number {
  return Math.ceil((totalUsd * 1.2) / 5) * 5;
}

// ------------------------------------------------------------------ the montage
export const OPENINGS: Record<OpeningKey, { label: string; hint: string }> = {
  direct: { label: "Ouverture directe", hint: "Le film commence comme dans le script." },
  close: { label: "Autre cadrage", hint: "Les deux premières secondes, vues de plus près." },
  moment: {
    label: "Moment fort",
    hint: "Deux secondes du plan le plus fort, puis le film depuis le début.",
  },
};

/** Where the film starts in the file of an opening: a teaser comes before it. */
export function filmOffset(montage: Pick<Montage, "opening_s">, opening: OpeningKey): number {
  return opening === "moment" ? montage.opening_s : 0;
}

/** A piece of the film that shows a shot of the storyboard. */
export type ShotCut = MontageCut & { shot_id: string };
export const isShot = (cut: MontageCut): cut is ShotCut => cut.shot_id !== null;

/** « Plan 4 », or what a person put between two of them. */
export const cutName = (cut: MontageCut) =>
  isShot(cut) ? `Plan ${shotNumber(cut.key)}` : "Ajout au film";

/** The page where the film is cut (ADR 0026). */
export const cuttingHref = (episodeId: string) => `/e/${episodeId}/montage`;

/** The shot on screen at `time` in the file of an opening. */
export function cutAt(
  montage: Pick<Montage, "cuts" | "opening_s" | "moment_shot_id">,
  opening: OpeningKey,
  time: number,
): MontageCut | null {
  const at = time - filmOffset(montage, opening);
  if (at < 0) return montage.cuts.find((c) => c.shot_id === montage.moment_shot_id) ?? null;
  const past = montage.cuts.filter((c) => c.start_s <= at + 0.001);
  return past.at(-1) ?? montage.cuts[0] ?? null;
}

/** What a file is for. */
export const EXPORT_FILES: Record<ExportFile["key"], { label: string; hint: string }> = {
  ...OPENINGS,
  clean: { label: "Sans sous-titres", hint: "Ouverture directe, à sous-titrer soi-même." },
  subtitles: { label: "Sous-titres", hint: "Fichier SRT, au texte du script." },
  timeline: {
    label: "Pour un logiciel de montage",
    hint: "Le montage (OTIO), ses clips et ses sous-titres, en un ZIP.",
  },
};

// ------------------------------------------------------------------ shots
export const MOVES: Choice[] = [
  { value: "static", label: "Fixe" },
  { value: "push_in", label: "Avance" },
  { value: "pull_out", label: "Recule" },
  { value: "pan_left", label: "Pano à gauche" },
  { value: "pan_right", label: "Pano à droite" },
  { value: "tilt_up", label: "Monte" },
  { value: "tilt_down", label: "Descend" },
  { value: "handheld", label: "À l’épaule" },
  { value: "orbit", label: "Tourne autour" },
];

// ------------------------------------------------------------------ the script
export const PURPOSES: Choice[] = [
  { value: "hook", label: "Accroche" },
  { value: "setup", label: "Mise en place" },
  { value: "turn", label: "Tournant" },
  { value: "payoff", label: "Résolution" },
  { value: "cliffhanger", label: "Suspense" },
  { value: "other", label: "Autre" },
];

export const TIMES_OF_DAY: Choice[] = [
  { value: "dawn", label: "Aube" },
  { value: "day", label: "Jour" },
  { value: "dusk", label: "Crépuscule" },
  { value: "night", label: "Nuit" },
];

export type Names = ReadonlyMap<string, string>;

export const entityRef = (id: string, slug: string): EntityRef => ({
  entity_id: id,
  slug,
  ir_version: "1",
});

/** Everyone and every place a script names. */
export function storyEntities(story: Story): EntityRef[] {
  const found = new Map<string, EntityRef>();
  for (const scene of story.scenes) {
    found.set(scene.location.entity_id, scene.location);
    for (const beat of scene.beats) {
      for (const ref of [beat.location, ...beat.cast, ...beat.dialogue.map((d) => d.speaker)]) {
        found.set(ref.entity_id, ref);
      }
    }
  }
  return [...found.values()];
}

/** What happens in a beat as an editor with mentions reads it: the names of its cast and of
 * its place are pills, the rest is text. */
export function summaryDoc(beat: Beat, names: Names, language = "fr"): PromptDoc {
  const known = new Map<string, EntityRef>();
  for (const ref of [beat.location, ...beat.cast]) {
    const name = names.get(ref.entity_id);
    if (name) known.set(name, ref);
  }
  if (known.size === 0) {
    return { segments: normalizeSegments([{ kind: "text", text: beat.summary }]), language };
  }
  const words = [...known.keys()].sort((a, b) => b.length - a.length);
  const pattern = new RegExp(
    `(?<![\\p{L}\\p{N}])(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})(?![\\p{L}\\p{N}])`,
    "gu",
  );
  const segments: Segment[] = [];
  let at = 0;
  for (const match of beat.summary.matchAll(pattern)) {
    if (match.index > at)
      segments.push({ kind: "text", text: beat.summary.slice(at, match.index) });
    segments.push({ kind: "mention", entity: known.get(match[0])!, label: match[0] });
    at = match.index + match[0].length;
  }
  if (at < beat.summary.length) segments.push({ kind: "text", text: beat.summary.slice(at) });
  return { segments: normalizeSegments(segments), language };
}

/** The beat with what was typed: whoever is mentioned is there. */
export function withSummary(beat: Beat, doc: PromptDoc): Beat {
  const cast = [...beat.cast];
  let summary = "";
  for (const segment of normalizeSegments(doc.segments ?? [])) {
    if (segment.kind === "text") summary += segment.text;
    else if (segment.kind === "mention") {
      summary += segment.label;
      const { entity_id, slug } = segment.entity;
      if (entity_id !== beat.location.entity_id && !cast.some((c) => c.entity_id === entity_id))
        cast.push(entityRef(entity_id, slug));
    }
  }
  return { ...beat, summary: summary.trim(), cast };
}

/** The script being edited, or null when it says what the saved one says: nothing to save. */
export function draftOf(saved: Story, edited: Story): Story | null {
  return JSON.stringify(saved) === JSON.stringify(edited) ? null : edited;
}

function freeNumber(taken: readonly string[], prefix: string): number {
  const numbers = taken
    .filter((id) => id.startsWith(prefix))
    .map((id) => Number(id.slice(prefix.length)))
    .filter(Number.isFinite);
  return Math.max(0, ...numbers) + 1;
}

export type StoryEdit = (story: Story) => Story;

const mapScene = (story: Story, at: number, change: (scene: Scene) => Scene): Story => ({
  ...story,
  scenes: story.scenes.map((s, i) => (i === at ? change(s) : s)),
});

export function editScene(at: number, patch: Partial<Scene>): StoryEdit {
  return (story) =>
    mapScene(story, at, (scene) => ({
      ...scene,
      ...patch,
      // The beats of a scene are where it is.
      beats: patch.location
        ? scene.beats.map((b) => ({ ...b, location: patch.location! }))
        : scene.beats,
    }));
}

export function editBeat(scene: number, at: number, change: (beat: Beat) => Beat): StoryEdit {
  return (story) =>
    mapScene(story, scene, (s) => ({
      ...s,
      beats: s.beats.map((b, i) => (i === at ? change(b) : b)),
    }));
}

/** A new moment after another one, in the same place. Identifiers are never used twice: what
 * was made for a moment removed must not come back for another. */
export function addBeat(scene: number, after: number): StoryEdit {
  return (story) =>
    mapScene(story, scene, (s) => {
      const prefix = `${s.scene_id}.b`;
      const made: Beat = {
        ir_version: "1",
        beat_id: `${prefix}${freeNumber(
          s.beats.map((b) => b.beat_id),
          prefix,
        )}`,
        purpose: "other",
        summary: "",
        location: s.location,
        cast: s.beats[after]?.cast ?? [],
        dialogue: [],
        proposed_events: [],
      };
      return { ...s, beats: [...s.beats.slice(0, after + 1), made, ...s.beats.slice(after + 1)] };
    });
}

/** Removes a moment; a scene left empty goes with it, never the last one. */
export function removeBeat(scene: number, at: number): StoryEdit {
  return (story) => {
    const left = mapScene(story, scene, (s) => ({
      ...s,
      beats: s.beats.filter((_, i) => i !== at),
    }));
    const scenes = left.scenes.filter((s) => s.beats.length > 0);
    return scenes.length ? { ...left, scenes } : story;
  };
}

export function addLine(scene: number, beat: number, speaker: EntityRef): StoryEdit {
  return (story) => {
    const s = story.scenes[scene];
    if (!s) return story;
    const prefix = `${s.scene_id}.l`;
    const taken = s.beats.flatMap((b) => b.dialogue.map((d) => d.line_id));
    const line: Line = {
      ir_version: "1",
      line_id: `${prefix}${freeNumber(taken, prefix)}`,
      speaker,
      text: "",
      delivery: "",
    };
    return editBeat(scene, beat, (b) => ({ ...b, dialogue: [...b.dialogue, line] }))(story);
  };
}

/** Why a script cannot be saved yet, or null. */
export function storyProblem(story: Story): string | null {
  if (!story.title.trim()) return "Donnez un titre à l’épisode";
  for (const [i, scene] of story.scenes.entries()) {
    for (const beat of scene.beats) {
      if (!beat.summary.trim()) return `Scène ${i + 1} : dites ce qui se passe à chaque moment`;
      if (beat.dialogue.some((d) => !d.text.trim()))
        return `Scène ${i + 1} : une réplique est vide`;
    }
  }
  return null;
}

/** About how long the lines take to say, for the length shown by the script. */
export function wordsCount(story: Story): number {
  return story.scenes
    .flatMap((s) => s.beats.flatMap((b) => b.dialogue))
    .reduce((n, d) => n + d.text.trim().split(/\s+/).filter(Boolean).length, 0);
}

// ------------------------------------------------------------------ references of a shot
type ReferenceItem = NonNullable<ReferenceOverride["item"]>;

/** Another image in the place of a reference: said once, whatever it replaced before. */
export function replaceReference(
  overrides: readonly ReferenceOverride[],
  assetId: string,
  item: ReferenceItem,
): ReferenceOverride[] {
  const held = overrides.some((o) => o.item?.asset_id === assetId);
  return held
    ? overrides.map((o) => (o.item?.asset_id === assetId ? { ...o, item } : o))
    : [...overrides, { ir_version: "1", op: "replace", target_asset_id: assetId, item, note: "" }];
}

/** Leaves a reference out: one a person added goes away, one that took the place of another
 * takes that other with it. */
export function dropReference(
  overrides: readonly ReferenceOverride[],
  assetId: string,
): ReferenceOverride[] {
  const held = overrides.find((o) => o.item?.asset_id === assetId);
  const others = overrides.filter((o) => o !== held);
  const target = held ? held.target_asset_id : assetId;
  return target
    ? [...others, { ir_version: "1", op: "remove", target_asset_id: target, item: null, note: "" }]
    : others;
}

/** How many key images the next take of a clip opens on; 0: it is made from references. */
export function startsFrom(next: Clip["next"]): number {
  return next.references.filter((r) => r.reference.item.role === "keyframe").length;
}

/** What to know before making a clip again: another model takes it, since the choice changed
 * (ST-51). Undefined: the same one does. */
export function remadeBy({ next, model }: Pick<Clip, "next" | "model">): string | undefined {
  if (next.model === model) return undefined;
  return `Cette fois, c’est ${shortName(next.model)} qui filme, en ${seconds(next.duration_s)}. Les prises déjà faites restent.`;
}

/** An approved reference of an entity, in the role of the one it replaces. */
export function referenceItem(
  asset: { id: string; sha256: string },
  label: string,
  like: ReferenceItem,
): ReferenceItem {
  return {
    ir_version: "1",
    asset_id: asset.id,
    sha256: asset.sha256,
    media: "image",
    role: like.role,
    entity: like.entity ?? null,
    label,
    reason: "choisie pour ce plan",
  };
}

const NAMES = new Intl.ListFormat("fr", { type: "conjunction" });

/** « Muse Video 2 et Seedance 2.5 ». */
export function listNames(names: readonly string[]): string {
  return NAMES.format(names);
}
