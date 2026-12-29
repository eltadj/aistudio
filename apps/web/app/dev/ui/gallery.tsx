"use client";

import { type ReactNode, useState } from "react";
import { CARD_WALL, EntityCard } from "@/components/library/entity-card";
import { LibraryFilterBar } from "@/components/library/library-filters";
import { AudioPlayer } from "@/components/media/audio-player";
import { Gallery as MediaGallery } from "@/components/media/gallery";
import { GlobalViewer } from "@/components/media/global-viewer";
import { MediaCard } from "@/components/media/media-card";
import {
  SelectionProvider,
  useSelectableGrid,
  useSelection,
} from "@/components/selection-provider";
import { MentionMenu, type MentionMenuState } from "@/components/prompt/mention-menu";
import { MentionSourceProvider, staticMentionSource } from "@/components/prompt/mention-source";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import { PromptView } from "@/components/prompt/prompt-view";
import { ContextChip } from "@/components/studio/context-chip";
import { CostChip } from "@/components/studio/cost-chip";
import { JobProgress, type JobView } from "@/components/studio/job-progress";
import { StreamStatus } from "@/components/studio/stream-status";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { MentionPill, type MentionEntity } from "@/components/studio/mention-pill";
import { AngleControl, ChoiceControl, MetaList, MetaRow } from "@/components/studio/meta-row";
import { RefChip } from "@/components/studio/ref-chip";
import { SELECTED_OUTLINE, SelectedMark } from "@/components/studio/selected-mark";
import { Thumb } from "@/components/studio/thumb";
import { SuggestedTagChip, TagChip } from "@/components/studio/tag-chip";
import { DEFAULT_FILTERS, type LibraryEntity, type LibraryFilters } from "@/lib/library";
import { LIFECYCLES } from "@/lib/lifecycle";
import type { MediaItem } from "@/lib/media";
import { EXPRESSIONS, LIGHTINGS, POSES } from "@/lib/meta";
import type { SelectedItem } from "@/lib/selection";
import type { PromptDoc } from "@studio/ts-types/ir";
import { cn } from "@/lib/utils";
import { AutopilotDemo } from "./autopilot-demo";
import { EpisodeChatDemo } from "./episode-chat-demo";
import {
  EpisodeExportDemo,
  EpisodeListDemo,
  EpisodeMontageDemo,
  EpisodeRepairsDemo,
  EpisodeScriptDemo,
  EpisodeShotsDemo,
  ShotTakesDemo,
} from "./production-demo";
import { ContinuityDemo } from "./continuity-demo";
import { CuttingTableDemo } from "./cutting-demo";
import { ReviewDemo } from "./review-demo";
import { ChatCardStatesDemo, ChatConversationDemo } from "./chat-demo";
import { StudioModelDemo, VideoModelDemo } from "./studio-model-demo";
import {
  ExplorationCardsDemo,
  GenerationGroupsDemo,
  LaunchButtonsDemo,
  MediaSwitchDemo,
  ReferenceTrayDemo,
  VideoGroupsDemo,
} from "./lab-demo";
import {
  CompareDemo,
  CompareTicksDemo,
  JourneyCardsDemo,
  JourneyRailDemo,
  PlaceJourneyDemo,
  ProfileCardDemo,
  SheetProgressDemo,
} from "./journey-demo";
import { ReleaseNoticeView } from "@/components/frame/release-notice";
import { CostDemo } from "./cost-demo";
import { AccountsDemo, PublicationsDemo, SendDemo } from "./distribution-demo";
import { LearningDemo } from "./learning-demo";
import { ModelTrialsDemo } from "./model-trials-demo";
import { HomePartsDemo, StartFormDemo } from "./start-demo";
import { VoiceStudioDemo } from "./voice-demo";
import { CanonStepDemo, ToastDemo } from "./canon-demo";
import {
  AddReferenceDemo,
  CapsuleCardDemo,
  IdentityGaugeDemo,
  ProposalTrayDemo,
  ReferenceBoardDemo,
  ReviewPanelDemo,
} from "./capsule-demo";
import { LibraryGalleryDemo } from "./library-gallery-demo";
import { WardrobeDemo } from "./wardrobe-demo";
import { CompareChangesDemo } from "./compare-demo";
import { StyleDemo } from "./style-demo";
import { LineageDemo, VersionsDemo } from "./versions-demo";
import { CanonDiffDemo, StoryDemo } from "./world-demo";
import { ZoneDemo } from "./zone-demo";
import { StageDemo } from "./stage-demo";

// Frozen data: fixed ids and values, so every render (and every capture) is identical.
const MIRA: MentionEntity = {
  id: "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7c01",
  name: "Mira",
  kind: "character",
  lifecycle: "canonical",
  capsuleVersion: 2,
  summary: "Gérante de la laverie, rêve de la lune depuis l'enfance.",
};
const MENTIONS: MentionEntity[] = [
  MIRA,
  {
    id: "1c7a4d2f-2e3b-4d66-8b4a-6a2e3b7c8d02",
    name: "Gus",
    kind: "character",
    lifecycle: "approved",
  },
  {
    id: "2d8b5e3a-3f4c-4e77-9c5b-7b3f4c8d9e03",
    name: "Nouveau personnage",
    kind: "character",
    lifecycle: "draft",
  },
  {
    id: "3e9c6f4b-4a5d-4f88-8d6c-8c4a5d9eaf04",
    name: "La laverie",
    kind: "location",
    lifecycle: "candidate",
  },
  {
    id: "4fad7a5c-5b6e-4a99-9e7d-9d5b6eaf0a05",
    name: "Vieux tablier",
    kind: "outfit",
    lifecycle: "archived",
  },
];

const MENTION_SOURCE = staticMentionSource(MENTIONS);
const PROMPT: PromptDoc = {
  language: "fr",
  segments: [
    { kind: "mention", entity: { entity_id: MIRA.id, slug: "mira" }, label: "Mira" },
    { kind: "text", text: " plie le linge pendant que " },
    { kind: "mention", entity: { entity_id: MENTIONS[1]!.id, slug: "gus" }, label: "Gus" },
    { kind: "text", text: " lit le journal, cadré comme " },
    { kind: "ref", asset_id: "5abe8b6d-6c7f-4baa-8f8e-ae6c7fb01b06" },
  ],
};
const noopCommand = () => undefined;
const MENU_STATES: { label: string; state: MentionMenuState; noUniverse?: boolean }[] = [
  {
    label: "Résultats",
    state: {
      query: "",
      items: MENTIONS.slice(0, 4),
      loading: false,
      rect: null,
      command: noopCommand,
    },
  },
  {
    label: "Recherche",
    state: { query: "mi", items: [], loading: true, rect: null, command: noopCommand },
  },
  {
    label: "Aucun résultat",
    state: { query: "zz", items: [], loading: false, rect: null, command: noopCommand },
  },
  {
    label: "Sans univers",
    state: { query: "", items: [], loading: false, rect: null, command: noopCommand },
    noUniverse: true,
  },
];

const JOBS: JobView[] = [
  { id: "job-queued", label: "Vidéo test 6 s", status: "queued", estimateUsd: 0.96 },
  { id: "job-submitted", label: "Expressions de Mira", status: "submitted", estimateUsd: 0.24 },
  {
    id: "job-running",
    label: "Planche Arthur",
    status: "running",
    progress: 0.7,
    done: 7,
    total: 10,
    estimateUsd: 0.4,
  },
  { id: "job-indeterminate", label: "Voix de Gus", status: "running", estimateUsd: 0.05 },
  {
    id: "job-completed",
    label: "Concepts de Mira",
    status: "completed",
    done: 4,
    total: 4,
    settledUsd: 0.16,
    resultHref: "#job-completed",
  },
  {
    id: "job-failed",
    label: "Mira de dos",
    status: "failed",
    estimateUsd: 0.04,
    reason: "Le fournisseur a refusé la consigne (contenu jugé ambigu).",
  },
  {
    id: "job-budget",
    label: "Plan 4 · prise 2",
    status: "budget_blocked",
    estimateUsd: 1.92,
    reason: "Plafond du Lab atteint : 29,10 $ sur 30 $ aujourd'hui.",
  },
  { id: "job-cancelled", label: "Variante nocturne", status: "cancelled", estimateUsd: 0.08 },
];

const noop = () => {};

const TILES: SelectedItem[] = [
  { kind: "reference", id: "ref-face", label: "Mira face", thumbUrl: null, ratio: 3 / 4 },
  { kind: "reference", id: "ref-profile", label: "Mira profil", thumbUrl: null, ratio: 3 / 4 },
  { kind: "output", id: "out-night", label: "Laverie nuit", thumbUrl: null, ratio: 9 / 16 },
  { kind: "output", id: "out-wide", label: "Rue large", thumbUrl: null, ratio: 16 / 9 },
];

function media(
  id: string,
  kind: MediaItem["kind"],
  label: string,
  w: number | null,
  h: number | null,
  durationMs: number | null = null,
): MediaItem {
  return {
    id,
    kind,
    label,
    src: "",
    thumbSrc: null,
    width: w,
    height: h,
    durationMs,
    fps: kind === "video" ? 24 : null,
    mime: null,
    bytes: null,
    sha256: null,
  };
}

const CARDS: MediaItem[] = [
  media("m-face", "image", "Mira face", 768, 1024),
  media("m-walk", "video", "Mira marche", 720, 1280, 4000),
  media("m-voice", "audio", "Voix de Mira", null, null, 133_000),
  media("m-street", "image", "Rue large", 1280, 720),
  media("m-square", "image", "Carré", 1024, 1024),
];

const MANY: MediaItem[] = Array.from({ length: 24 }, (_, i) => {
  const shape = i % 3;
  return media(
    `g-${i}`,
    shape === 1 ? "video" : "image",
    `Essai ${i + 1}`,
    shape === 2 ? 1280 : 720,
    shape === 2 ? 720 : 1280,
    shape === 1 ? 5000 : null,
  );
});

/** A deterministic waveform: two beats over a slow swell. */
const PEAKS = Array.from({ length: 200 }, (_, i) =>
  Number((Math.abs(Math.sin(i / 6)) * (0.35 + 0.65 * Math.abs(Math.sin(i / 40)))).toFixed(3)),
);

const MIXED: SelectedItem[] = [
  { kind: "entity", id: "ent-mira", label: "Mira", thumbUrl: null, ratio: null },
  ...TILES,
  { kind: "output", id: "out-square", label: "Carré", thumbUrl: null, ratio: 1 },
];

/** A solid image, inline: the gallery never asks the network for media. */
function solidImage(colour: string, width: number, height: number): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="${colour}"/></svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

function card(patch: Partial<LibraryEntity> & Pick<LibraryEntity, "id" | "name">): LibraryEntity {
  return {
    universe_id: "u",
    kind: "character",
    slug: patch.name.toLowerCase().replace(/\W+/g, "-"),
    description_short: "",
    created_at: "2026-01-01T00:00:00Z",
    created_by: "system",
    lifecycle: "canonical",
    thumbnail_asset_id: null,
    image_asset_id: null,
    thumbnail_width: null,
    thumbnail_height: null,
    tags: [],
    references: 0,
    anchors: 0,
    candidates: 0,
    capsule_version: null,
    ...patch,
  };
}

const LIBRARY_CARDS: { entity: LibraryEntity; image?: string }[] = [
  {
    entity: card({
      id: "card-mira",
      name: "Mira",
      thumbnail_asset_id: "img",
      thumbnail_width: 768,
      thumbnail_height: 1024,
      tags: ["ciré jaune", "cheveux bouclés", "chaussettes"],
      references: 14,
      anchors: 2,
      capsule_version: 2,
    }),
    image: solidImage("#e0a020", 768, 1024),
  },
  {
    entity: card({
      id: "card-laverie",
      name: "La laverie",
      kind: "location",
      thumbnail_asset_id: "img",
      thumbnail_width: 1920,
      thumbnail_height: 1080,
      tags: ["néons", "nuit"],
      references: 6,
      anchors: 1,
      lifecycle: "approved",
    }),
    image: solidImage("#2f6f8f", 1920, 1080),
  },
  {
    entity: card({
      id: "card-zoe",
      name: "Zoé",
      lifecycle: "candidate",
      references: 2,
      candidates: 4,
    }),
  },
  { entity: card({ id: "card-new", name: "Nouveau personnage", lifecycle: "draft" }) },
  {
    entity: card({
      id: "card-old",
      name: "Ancienne enseigne lumineuse de la laverie",
      kind: "prop",
      lifecycle: "archived",
      references: 1,
      tags: ["enseigne"],
    }),
  },
];

const LIBRARY_FACETS = {
  kinds: { character: 3, location: 1, prop: 1, creature: 1 },
  lifecycles: { draft: 1, candidate: 1, approved: 1, canonical: 1, archived: 1 },
  tags: [
    { tag: "ciré jaune", count: 1 },
    { tag: "nuit", count: 1 },
  ],
};

function LibraryFiltersDemo() {
  const [filters, setFilters] = useState<LibraryFilters>({
    ...DEFAULT_FILTERS,
    kind: "character",
    tags: ["ciré jaune"],
  });
  return <LibraryFilterBar filters={filters} facets={LIBRARY_FACETS} onChange={setFilters} />;
}

export function Gallery() {
  const [suggested, setSuggested] = useState(["sourire en coin", "tablier bleu"]);
  const [tags, setTags] = useState(["écharpe rouge", "cheveux courts"]);
  const [yaw, setYaw] = useState(45);
  const [expression, setExpression] = useState("joy");

  return (
    <main className="mx-auto max-w-5xl space-y-10 p-8">
      <GlobalViewer />
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold">Galerie de composants</h1>
        <p className="text-sm text-ink-muted">
          Chaque composant dans chaque état (docs/plan.md 17.4). Base des captures de non-régression
          ; absente en production.
        </p>
      </header>

      <Section id="tokens" title="Jetons" note="Surfaces, cycle de vie, Claude, coût et échec.">
        <div className="grid grid-cols-4 gap-3 sm:grid-cols-8">
          {[
            ["canvas", "bg-canvas"],
            ["panel", "bg-panel"],
            ["raised", "bg-raised"],
            ["overlay", "bg-overlay"],
            ["line", "bg-line"],
            ["ink", "bg-ink"],
            ["ink-muted", "bg-ink-muted"],
            ["ink-faint", "bg-ink-faint"],
            ["draft", "bg-draft"],
            ["candidate", "bg-candidate"],
            ["approved", "bg-approved"],
            ["canonical", "bg-canonical"],
            ["archived", "bg-archived"],
            ["claude", "bg-claude"],
            ["cost", "bg-cost"],
            ["danger", "bg-danger"],
          ].map(([name, swatch]) => (
            <figure key={name} className="space-y-1">
              <div className={`h-10 rounded-chip border border-line ${swatch}`} />
              <figcaption className="text-xs text-ink-muted">{name}</figcaption>
            </figure>
          ))}
        </div>
      </Section>

      <Section
        id="lifecycle-badge"
        title="LifecycleBadge"
        note="Seul l'état Canon montre la version de capsule. Format réduit pour les mentions."
      >
        <Row>
          {LIFECYCLES.map((lifecycle) => (
            <LifecycleBadge key={lifecycle} lifecycle={lifecycle} />
          ))}
          <LifecycleBadge lifecycle="canonical" capsuleVersion={2} />
        </Row>
        <Row>
          {LIFECYCLES.map((lifecycle) => (
            <LifecycleBadge key={lifecycle} lifecycle={lifecycle} size="mini" />
          ))}
          <LifecycleBadge lifecycle="canonical" capsuleVersion={2} size="mini" />
        </Row>
      </Section>

      <Section
        id="cost-chip"
        title="CostChip"
        note="Ambre avant la dépense (estimation), neutre après règlement."
      >
        <Row>
          <CostChip state="estimate" usd={0.16} />
          <CostChip state="estimate" usd={12.4} />
          <CostChip state="estimate" usd={0.004} />
          <CostChip state="pending" />
          <CostChip state="settled" usd={0.16} />
          <CostChip state="settled" usd={0} />
        </Row>
      </Section>

      <Section
        id="tag-chip"
        title="TagChip · SuggestedTagChip"
        note="Tag descriptif gris ; tag suggéré par Claude en violet pointillé, à accepter ou refuser."
      >
        <Row>
          <TagChip label="laverie" />
          {tags.map((tag) => (
            <TagChip
              key={tag}
              label={tag}
              onRemove={() => setTags((all) => all.filter((t) => t !== tag))}
            />
          ))}
        </Row>
        <Row>
          {suggested.map((tag) => (
            <SuggestedTagChip
              key={tag}
              label={tag}
              onAccept={() => {
                setSuggested((all) => all.filter((t) => t !== tag));
                setTags((all) => [...all, tag]);
              }}
              onReject={() => setSuggested((all) => all.filter((t) => t !== tag))}
            />
          ))}
        </Row>
      </Section>

      <Section
        id="mention-pill"
        title="MentionPill"
        note="Avatar, nom et badge réduit, liés à l'identifiant ; survol ou focus : carte d'identité."
      >
        <Row>
          {MENTIONS.map((entity) => (
            <MentionPill key={entity.id} entity={entity} />
          ))}
        </Row>
        <p className="max-w-xl text-sm leading-7 text-ink">
          Dans un prompt : <MentionPill entity={MIRA} /> plie le linge pendant que{" "}
          <MentionPill entity={MENTIONS[1]!} /> lit le journal.
        </p>
      </Section>

      <Section
        id="prompt-editor"
        title="PromptEditor et sélecteur @"
        note="Éditeur TipTap sérialisé en PromptDoc : vide avec son indication, avec pastilles et image ; lecture seule ; sélecteur @ (résultats, recherche, aucun résultat, sans univers)."
      >
        <MentionSourceProvider source={MENTION_SOURCE}>
          <div className="grid max-w-3xl gap-3 sm:grid-cols-2">
            <PromptEditor label="Prompt vide" placeholder="Décrivez la scène · @ pour mentionner" />
            <PromptEditor label="Prompt avec mentions" initial={PROMPT} language="fr" />
          </div>
          <PromptView prompt={PROMPT} className="max-w-xl leading-7" />
          <div className="grid max-w-3xl items-start gap-3 sm:grid-cols-2">
            {MENU_STATES.map(({ label, state, noUniverse }, i) => (
              <figure key={label} className="space-y-1">
                <figcaption className="text-xs text-ink-muted">{label}</figcaption>
                <MentionMenu
                  id={`menu-demo-${i}`}
                  state={state}
                  active={1}
                  onHover={() => undefined}
                  onChoose={() => undefined}
                  noUniverse={Boolean(noUniverse)}
                  inline
                />
              </figure>
            ))}
          </div>
        </MentionSourceProvider>
      </Section>

      <Section
        id="meta-row"
        title="MetaRow"
        note="Clé : valeur avec contrôle dédié ; liseré violet et « auto » quand Claude ou le planificateur l'a rempli."
      >
        <MetaList className="max-w-md rounded-card border border-line bg-panel px-2">
          <MetaRow label="Angle" origin="auto">
            <AngleControl yaw={yaw} label="Angle de vue" onChange={setYaw} />
          </MetaRow>
          <MetaRow label="Angle (lecture)">
            <AngleControl yaw={-90} label="Angle de vue en lecture seule" />
          </MetaRow>
          <MetaRow label="Expression">
            <ChoiceControl
              value={expression}
              choices={EXPRESSIONS}
              label="Expression"
              onChange={setExpression}
            />
          </MetaRow>
          <MetaRow label="Pose" origin="auto">
            <ChoiceControl value="danse" choices={POSES} label="Pose" onChange={noop} />
          </MetaRow>
          <MetaRow label="Lumière">
            <ChoiceControl value="dusk" choices={LIGHTINGS} label="Lumière" />
          </MetaRow>
          <MetaRow label="Tenue">
            <span className="text-ink">Tablier bleu, manches retroussées</span>
          </MetaRow>
        </MetaList>
      </Section>

      <Section
        id="image-model"
        title="StudioModelMenu"
        note="Le modèle des images, le même pour tout le studio, et sa qualité ; le prix d’une image à chaque choix."
      >
        <StudioModelDemo />
      </Section>

      <Section
        id="video-model"
        title="StudioModelMenu, vidéos"
        note="Le modèle des vidéos : celui que vous choisissez, partout, ou « Au choix du studio » ; le prix d’un clip de 5 s à chaque choix."
      >
        <VideoModelDemo />
      </Section>

      <Section
        id="ref-chip"
        title="RefChip"
        note="Auto (liseré violet), manuel (blanc), temporaire (hachuré, horloge)."
      >
        <Row>
          <RefChip
            assetId="a1"
            label="Mira face"
            role="identity"
            source="auto"
            scope="canonical"
            reason="Référence officielle, la plus proche de l'angle demandé"
          />
          <RefChip
            assetId="a2"
            label="Tablier bleu"
            role="outfit"
            source="manual"
            scope="approved"
          />
          <RefChip
            assetId="a3"
            label="Croquis de pose"
            role="detail"
            source="manual"
            scope="temporary"
            onRemove={noop}
          />
          <RefChip
            assetId="a4"
            label="Palette néon"
            role="style"
            source="pinned"
            scope="temporary"
          />
          <RefChip
            assetId="a5"
            label="Laverie nuit"
            role="location_plate"
            source="auto"
            scope="temporary"
            onRemove={noop}
          />
        </Row>
      </Section>

      <Section
        id="media"
        title="MediaCard, AudioPlayer, Gallery"
        note="Média entier à son ratio ; durée sur vidéo et audio ; forme d’onde ; grille virtualisée (double clic ou Espace : visionneuse)."
      >
        <div className="flex flex-wrap items-end gap-3">
          {CARDS.map((item, i) => (
            <MediaCard
              key={item.id}
              item={item}
              width={144}
              height={192}
              overlay={i === 0 ? <SelectedMark /> : undefined}
              className={i === 0 ? SELECTED_OUTLINE : undefined}
            />
          ))}
        </div>
        <AudioPlayer
          src={null}
          peaks={PEAKS}
          durationMs={8000}
          label="Voix de Mira"
          className="max-w-xl"
        />
        <SelectionProvider>
          <MediaGallery
            items={MANY}
            label="Galerie de démonstration"
            kind="output"
            minCell={120}
            className="h-[352px]"
          />
        </SelectionProvider>
      </Section>

      <Section
        id="selection"
        title="Sélection et ContextChip"
        note="Clic, Cmd/Ctrl + clic, Maj + clic ; contour blanc et coche ; contexte vide, l’image à l’écran et son sujet, entité ronde et +N."
      >
        <SelectionProvider initial={{ items: [TILES[0]!, TILES[2]!], anchorId: TILES[2]!.id }}>
          <SelectionDemo />
        </SelectionProvider>
        <div className="grid max-w-sm gap-2">
          <ContextChip items={[]} />
          <ContextChip items={[TILES[0]!]} subject="Arthur" onClear={noop} />
          <ContextChip items={MIXED} onClear={noop} />
        </div>
      </Section>

      <Section
        id="job-progress"
        title="JobProgress"
        note="Squelette en file, barre et % en cours, vignette terminé, rouge en échec, ambre au budget."
      >
        <div className="grid items-start gap-3 sm:grid-cols-2">
          {JOBS.map((job) => (
            <JobProgress
              key={job.id}
              job={job}
              when={job.status === "failed" ? "il y a 23 h" : null}
              onPause={noop}
              onCancel={noop}
              actions={
                job.status === "failed"
                  ? [
                      { label: "Reformuler", onClick: noop },
                      { label: "Changer de modèle", onClick: noop },
                    ]
                  : job.status === "budget_blocked"
                    ? [{ label: "Voir le budget", onClick: noop }]
                    : []
              }
            />
          ))}
        </div>
      </Section>

      <Section
        id="stream-status"
        title="StreamStatus"
        note="Flux des mises à jour du tiroir de jobs : connexion, en direct, coupé."
      >
        <div className="flex flex-wrap gap-6">
          <StreamStatus state="connecting" />
          <StreamStatus state="open" />
          <StreamStatus state="closed" />
        </div>
      </Section>

      <Section
        id="library"
        title="Bibliothèque : EntityCard et filtres"
        note="Carte d’entité (image principale à son ratio, badge, références, tags au pied) dans chaque cycle de vie ; filtres : types avec leurs nombres, recherche, cycles de vie cochés, tags."
      >
        <LibraryFiltersDemo />
        <ul aria-label="Cartes de démonstration" className={CARD_WALL}>
          {LIBRARY_CARDS.map(({ entity, image }) => (
            <li key={entity.id}>
              <EntityCard entity={entity} href="/dev/ui" imageSrc={image} />
            </li>
          ))}
        </ul>
      </Section>

      <Section
        id="lab-explorations"
        title="Lab : ExplorationCard"
        note="Explorations du Lab : couverture entière dans un cadre 4:3, type, nombre de générations, coût réglé ; sans couverture, initiales ; archivée, atténuée ; en chargement."
      >
        <ExplorationCardsDemo />
      </Section>

      <Section
        id="lab-composer"
        title="Lab : plateau de références et lancement"
        note="Choix du média : vidéo choisie ; image seule disponible (vidéo désactivée). Références prévues (auto en violet, import manuel hachuré), import en cours, point d’attention ; bouton payant : prêt, estimation, sans prompt, envoi, confirmation au-delà de 1 $, plafond atteint."
      >
        <MediaSwitchDemo />
        <ReferenceTrayDemo />
        <LaunchButtonsDemo />
      </Section>

      <Section
        id="lab-gallery"
        title="Lab : galerie par génération"
        note="Une génération terminée (une sortie gardée, une sélectionnée), une variation en cours, une en file, un échec du fournisseur, un plafond atteint. Vidéo de 6 s en 16:9 : en cours (attente au format), terminée."
      >
        <GenerationGroupsDemo />
        <VideoGroupsDemo />
      </Section>

      <Section
        id="journey-rail"
        title="Parcours : rail d’étapes et reprise"
        note="Phases du parcours « Nouveau personnage » et vues de chacune : Idée en cours ; Planche en cours, les phases franchies cochées ; ses références. Cartes des autres projets, avec et sans concept."
      >
        <JourneyRailDemo />
        <JourneyCardsDemo />
      </Section>

      <Section
        id="journey-place"
        title="Parcours : nouveau lieu"
        note="Phases d’un lieu (sans la voix) ; quatre directions de Claude, chacune sur un axe et chiffrée, une mise de côté, un prix en cours ; la barre du bas avec son action, puis sans."
      >
        <PlaceJourneyDemo />
      </Section>

      <Section
        id="journey-profile"
        title="Parcours : carte de profil"
        note="Proposition de Claude (violet) : autres noms, logline, noyau, palette en pastilles, surface, interdits, tags, prompt anglais, coût réglé, « Régénérer » chiffré ; profil appliqué, en lecture seule."
      >
        <ProfileCardDemo />
      </Section>

      <Section
        id="journey-compare"
        title="Parcours : concepts et comparaison"
        note="Cases « Comparer » de la galerie (deux cochées) ; trois concepts côte à côte, zoom synchronisé, le deuxième choisi."
      >
        <CompareTicksDemo />
        <CompareDemo />
      </Section>

      <Section
        id="journey-sheet"
        title="Parcours : progression de la planche"
        note="Vues en cours (4 sur 6) et expressions en attente avec une expression libre ; la même en pause ; des poses annulées après une case, avec une erreur de signal."
      >
        <SheetProgressDemo />
      </Section>

      <Section
        id="capsule-review"
        title="Références : jauge et revue"
        note="Jauge d’identité non mesurée, au-dessus et sous le seuil ; une candidate à valider (A, R, Maj A, J, K) ; une vue étrangère sous le seuil avec les raisons du rejet 1 à 9 ; la confirmation d’une ancre, sans ancre approuvée et avec une erreur."
      >
        <IdentityGaugeDemo />
        <ReviewPanelDemo />
      </Section>

      <Section
        id="capsule-board"
        title="Références : planche par rôle"
        note="Images de la planche à proposer, toutes cochées ; la planche : ancre, vues autour du personnage (candidates en pointillé, approuvées cochées, une vue sous le seuil en rouge), expressions."
      >
        <ProposalTrayDemo />
        <ReferenceBoardDemo />
      </Section>

      <Section
        id="journey-voice"
        title="Studio de voix"
        note="Voix prêtes filtrées et une comparaison (une voix entendue, une en cours, une refusée), avec « À qui donner cette voix ? » ; une conception en cours au-dessus de trois aperçus, le deuxième choisi ; une conception échouée ; un dialogue écrit et un dialogue dit ; aucun service de voix."
      >
        <VoiceStudioDemo />
      </Section>

      <Section
        id="journey-canon"
        title="Parcours : entrée au canon"
        note="Étapes 13 et 14 : un brouillon encore sans nom ; un brouillon prêt après une proposition retirée ; une proposition faite par un agent, en attente d’approbation, avec un manque accepté ; l’entité au canon avec son sceau. Puis les toasts."
      >
        <CanonStepDemo />
        <ToastDemo />
      </Section>

      <Section
        id="capsule-card"
        title="Capsule : liste de contrôle"
        note="Capsule pas encore vérifiée ; incomplète (vues 3/6, expressions 1/4, pas de voix) avec une vue signalée, « Générer les manquants » et un avertissement de changement ; complète avec sa voix, aucune vue sous le seuil, manifeste v1 et images conseillées en plus."
      >
        <CapsuleCardDemo />
      </Section>

      <Section
        id="review-queue"
        title="À valider : une décision de chaque sorte"
        note="Les onglets et la file ; un clip avec un défaut sûr et un doute, puis la question « Pourquoi ? » ; un script qui contredit une règle ; l’animatique et la publication, qui se confirme ; un arrêt de l’Autopilot à prolonger, un autre à ouvrir ; une entrée au canon ; la file vide."
      >
        <ReviewDemo />
      </Section>

      <Section
        id="add-reference"
        title="Ajouter aux références"
        note="Depuis n’importe quelle image de la visionneuse : l’entité, le rôle (angle d’une vue, expression), les références déjà actives, puis « Ajouter et approuver ». Prête pour Arthur ; les rôles d’un lieu ; faite ; une erreur ; un univers sans personnage ni lieu."
      >
        <AddReferenceDemo />
      </Section>

      <Section
        id="claude-chat"
        title="Claude : conversation et cartes"
        note="Deux images sélectionnées comparées (forces, faiblesses, la préférée) ; trois variantes chiffrées au-dessus du seuil, à lancer par « Lancer »."
      >
        <ChatConversationDemo />
      </Section>

      <Section
        id="claude-cards"
        title="Claude : états des cartes"
        note="Carte lancée (trois générations), Claude qui réfléchit ; carte hors exploration avec un problème bloquant ; un lancement refusé ; un message refusé."
      >
        <ChatCardStatesDemo />
      </Section>

      <Section
        id="autopilot"
        title="Autopilot : enveloppe, frise, arrêts"
        note="Avant le départ, les étapes et leur prix ; au travail, en pause ; les arrêts et ce que chacun demande ; la carte d’une série dans « Activité », celle du panneau de Claude, et la liste de « À valider »."
      >
        <AutopilotDemo />
      </Section>

      <Section
        id="episodes"
        title="Production : les épisodes"
        note="Une animatique à approuver, une idée sans script, un budget trop court, une pause ; la reprise depuis l’accueil ; le nouvel épisode ; un canon où il manque qui et où."
      >
        <EpisodeListDemo />
      </Section>

      <Section
        id="episode-script"
        title="Épisode : script"
        note="Les étapes et le budget, une étape arrêtée, une contradiction et ses deux voies, le script à corriger sur place, ce qu’il change au canon, une règle enfreinte, l’écriture en cours."
      >
        <EpisodeScriptDemo />
      </Section>

      <Section
        id="episode-chat"
        title="Épisode : ce que Claude propose"
        note="Un script comparé à celui de l’épisode, mots et canon ; un premier script ; une contradiction ; un plan à refaire, des clips relancés ; un script dépassé, un autre repris."
      >
        <EpisodeChatDemo />
      </Section>

      <Section
        id="episode-shots"
        title="Épisode : plans et clips"
        note="Un plan à dessiner, en cours, dessiné, dépassé par une correction, refusé ; ses références, dont une choisie ; un clip à générer, en cours, à regarder, choisi, en échec."
      >
        <EpisodeShotsDemo />
      </Section>

      <Section
        id="continuity"
        title="Épisode : continuité"
        note="La fiche en cours d’écriture, manquante, écrite et modifiable sur place ; les remarques : celles qui arrêtent l’épisode, celles à vérifier, celle à laquelle la personne a répondu « c’est voulu »."
      >
        <ContinuityDemo />
      </Section>

      <Section
        id="episode-repairs"
        title="Épisode : défauts et réparations"
        note="Un clip où quelqu’un manque, avec une note de la personne et un doute ; sa réparation, qui a réglé le défaut ; un clip que Claude n’a pas pu regarder ; les façons de réparer, chacune avec son prix ; « Signaler un défaut », à côté du film."
      >
        <EpisodeRepairsDemo />
      </Section>

      <Section
        id="shot-takes"
        title="Plan : ses prises côte à côte"
        note="Chaque prise sur son propre temps : ses plans, ses défauts et la ressemblance de chacun, image après image ; un clic va à ce moment. Une prise venue du Lab le dit. Dessous, ce qui a été vérifié, et les vidéos du Lab qui peuvent devenir une prise."
      >
        <ShotTakesDemo />
      </Section>

      <Section
        id="episode-montage"
        title="Épisode : montage"
        note="Le film avec ses trois ouvertures, dont une en préparation, ses plans à leur durée, le plan à l’écran et ce qu’on peut en faire ; le premier assemblage."
      >
        <EpisodeMontageDemo />
      </Section>

      <Section
        id="cutting-table"
        title="Épisode : table de montage"
        note="Le film dans les mains de la personne : ce qu’on peut ajouter, le film tel qu’il est monté, les réglages de ce qui est choisi, et la frise. Quatre morceaux dont un fond uni, un fondu, un titre ; au-dessus, ce que dit l’enregistrement."
      >
        <CuttingTableDemo />
      </Section>

      <Section
        id="episode-export"
        title="Épisode : export"
        note="Les trois vidéos à publier, les autres fichiers, puis les images proposées comme références : à décider, mesurée, approuvée, écartée."
      >
        <EpisodeExportDemo />
      </Section>

      <Section
        id="start-form"
        title="Départ : créer un univers"
        note="Formulaire vide ; rempli avec deux images de style, une durée hors bornes et un refus de l’API ; la carte de démo, au repos et pendant l’import."
      >
        <StartFormDemo />
      </Section>

      <Section
        id="home"
        title="Accueil : actions, budget, à valider"
        note="Reprise d’un personnage et d’une exploration libre ; actions rapides, l’une en cours d’ouverture ; rien à valider, 50+ références et une entrée au canon, chargement."
      >
        <HomePartsDemo />
      </Section>

      <Section
        id="library-gallery"
        title="Galerie de l’univers"
        note="Filtres enregistrés et en cours ; grille avec ce qui est gardé, rejeté ou sert de référence ; barre d’actions d’une sélection de deux ; « Plus comme celle-ci » avant lecture (prix) et après."
      >
        <LibraryGalleryDemo />
      </Section>

      <Section
        id="wardrobe"
        title="Garde-robe d’un personnage"
        note="Chaque tenue dit où elle en est et offre une seule suite : la porter dans une scène, ou continuer à la dessiner."
      >
        <WardrobeDemo />
      </Section>

      <Section
        id="zone"
        title="Zone à modifier"
        note="Dessinée sur l’image ou la vidéo dans la visionneuse (Z) : ce qui est hors de la zone s’assombrit. Le contour devient un masque de la taille de la source."
      >
        <ZoneDemo />
      </Section>

      <Section
        id="stage"
        title="Plateau d’un lieu"
        note="La maquette grise du lieu, en mètres : volumes, repères, caméra du plan et ce qu’elle voit. Un plan a sa vue, l’attend ou doit la refaire."
      >
        <StageDemo />
      </Section>

      <Section
        id="compare"
        title="Comparer deux résultats"
        note="Le panneau de la visionneuse quand deux médias sont côte à côte (C) : ce qui change dans la demande, les références et les réglages, puis la ressemblance aux références officielles, mesurée ou dite non mesurée."
      >
        <CompareChangesDemo />
      </Section>

      <Section
        id="story-map"
        title="La carte de l’histoire"
        note="Un épisode par colonne : les fils et le temps qu’ils restent ouverts, qui est là, ce qui change, à partir de quand vaut chaque version des références. En pointillés, ce qu’un épisode en cours apportera."
      >
        <StoryDemo />
      </Section>

      <Section
        id="canon-diff"
        title="Ce qu’une proposition change au canon"
        note="Pour chacun, ce qui était vrai et ce qui le devient. Les images d’une nouvelle version se montrent sous la phrase."
      >
        <CanonDiffDemo />
      </Section>

      <Section
        id="versions"
        title="Versions d’un personnage"
        note="Une version publiée ne change plus. Les références validées depuis attendent la suivante, publiée à partir d’un épisode ; une version se compare à une autre et se reprend comme brouillon."
      >
        <VersionsDemo />
      </Section>

      <Section
        id="lineage"
        title="Origine et suites d’une image"
        note="Sous l’image choisie dans le Lab : à gauche ce qui a servi, à droite ce qui en a été tiré. Trait épais : image retouchée."
      >
        <LineageDemo />
      </Section>

      <Section
        id="style"
        title="Style de l’univers"
        note="Quatre styles proposés par Claude, une image chacun ; de une à trois deviennent le style officiel, la première accompagne chaque nouvelle image."
      >
        <StyleDemo />
      </Section>

      <Section
        id="release-notice"
        title="Version : console et serveur"
        note="Pendant une mise en ligne, l’API passe d’abord : une page chargée entre les deux le dit et propose de recharger. Rien ne s’affiche quand les versions sont identiques ou inconnues."
      >
        <div className="max-w-3xl rounded-card border border-line">
          <ReleaseNoticeView
            consoleRelease="0c5f064a9d1e"
            apiRelease="288cc35b7f20"
            onReload={() => undefined}
          />
        </div>
      </Section>

      <Section
        id="costs"
        title="Coûts : jour par jour, par espace, par objet"
        note="Les lignes d’une répartition font le total, et le total est celui du registre. Chaque montant réglé dit sur quoi il repose : nos tarifs, le chiffre du fournisseur ou un test gratuit. Une correction s’écrit à part, avec sa raison ; le registre n’est jamais réécrit."
      >
        <CostDemo />
      </Section>

      <Section
        id="quality"
        title="Qualité : ce que valent les vérifications du studio"
        note="Avant trente décisions, le studio dit où il en est. Ensuite il montre à quel point il se croyait sûr, ce que la personne a gardé, et la correction qu’il en tire. Un point se lit à la souris ou aux flèches ; les chiffres sont dans le tableau."
      >
        <LearningDemo />
      </Section>

      <Section
        id="accounts"
        title="Comptes de diffusion"
        note="Avant les clés : les étapes, une fois. Ensuite chaque réseau avec le nom exact du compte, son état, et ce qui empêche d’y publier. Les comptes se connectent et se déconnectent chez le service, jamais ici."
      >
        <AccountsDemo />
      </Section>

      <Section
        id="publications"
        title="Diffusion : une carte par compte"
        note="Tout se change tant que rien n’est confirmé, et ce qui manque se dit à sa place. Une fois confirmée, la carte suit son envoi seule. Quand personne ne sait si c’est en ligne, le studio demande au lieu de renvoyer."
      >
        <PublicationsDemo />
      </Section>

      <Section
        id="send"
        title="Diffusion : la confirmation, et ce qui n’est pas parti"
        note="Une seule confirmation, qui montre le compte exact, la vidéo, le texte, la visibilité et l’heure de chaque envoi. Un envoi refusé se reprend seul, depuis « À valider » ou sa carte."
      >
        <SendDemo />
      </Section>

      <Section
        id="model-trials"
        title="Qualité : quel modèle de vidéo filme le mieux ?"
        note="Les mêmes plans pour chaque modèle, jugés comme les clips d’un épisode. Le premier filme tout tant qu’un autre ne fait pas nettement mieux à un prix proche. Rien ne se lance tout seul : le prix d’abord, et un montant autorisé pour la nuit."
      >
        <ModelTrialsDemo />
      </Section>
    </main>
  );
}

function Section({
  id,
  title,
  note,
  children,
}: {
  id: string;
  title: string;
  note: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-labelledby={`${id}-title`}
      data-testid={`section-${id}`}
      className="space-y-3 rounded-card border border-line bg-canvas p-4"
    >
      <div>
        <h2 id={`${id}-title`} className="text-base font-semibold">
          {title}
        </h2>
        <p className="text-sm text-ink-muted">{note}</p>
      </div>
      {children}
    </section>
  );
}

function SelectionDemo() {
  const { listProps, itemProps, isSelected } = useSelectableGrid(TILES);
  const items = useSelection((s) => s.items);
  const clear = useSelection((s) => s.clear);
  return (
    <div className="space-y-3">
      <ul {...listProps} aria-label="Grille de démonstration" className="flex items-end gap-3">
        {TILES.map((tile, index) => (
          <li
            key={tile.id}
            {...itemProps(tile, index)}
            className={cn(
              "relative w-[90px] cursor-pointer rounded-chip select-none",
              isSelected(tile.id) && SELECTED_OUTLINE,
            )}
          >
            <Thumb alt={tile.label} seed={tile.id} ratio={String(tile.ratio)} />
            {isSelected(tile.id) && <SelectedMark />}
          </li>
        ))}
      </ul>
      <div className="max-w-sm">
        <ContextChip items={items} onClear={clear} />
      </div>
    </div>
  );
}

function Row({ children }: { children: ReactNode }) {
  return <div className="flex flex-wrap items-center gap-2">{children}</div>;
}
