"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import {
  Archive,
  ArchiveRestore,
  ArrowLeft,
  Check,
  Clapperboard,
  Columns2,
  Film,
  Shuffle,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { animatePrompt, parseAnimate, withAnimate } from "@/lib/animate";
import { parseOutfit } from "@/lib/wardrobe";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { useScreenContext, useSelection, useSelectionStore } from "@/components/selection-provider";
import { AddReference } from "@/components/capsule/add-reference";
import { Viewer } from "@/components/media/viewer";
import { Button } from "@/components/ui/button";
import { Splitter } from "@/components/ui/splitter";
import { useCapsuleBoard, useLastBuild } from "@/lib/capsule-queries";
import { STAGE_WIDTH } from "@/lib/frame";
import { isConducting } from "@/lib/autopilot";
import { shotHref, shotNumber } from "@/lib/episode";
import { useAutopilot } from "@/lib/autopilot-queries";
import { journeyFacts } from "@/lib/journey-next";
import {
  EXPLORATION_KIND_LABELS,
  type Exploration,
  GALLERY_FILTERS,
  type GalleryFilter,
  type Generation,
  type GenerationOutput,
  type OutputState,
  galleryParamsToSearch,
  modelLabel,
  neighbourOutput,
  outputLabel,
  outputMedia,
  parseGalleryParams,
  pendingOutputs,
  startOverrides,
} from "@/lib/lab";
import {
  useAssets,
  useCapabilities,
  useExploration,
  useGenerationFeed,
  useUpdateExploration,
  useUpdateOutput,
} from "@/lib/lab-queries";
import {
  COMPARE_MAX,
  canCompare,
  parseCompare,
  parseStep,
  journeyPhases,
  phaseIndex,
  railEntry,
  sheetBoard,
  toggleCompare,
  withCompare,
  awaitsAnswer,
  withReferences,
  withStep,
} from "@/lib/journey";
import { useChooseConcept, useProfiles, useSheetChoices } from "@/lib/journey-queries";
import { isEmptyPrompt } from "@/lib/prompt-doc";
import { useUniverseBySlug } from "@/lib/queries";
import { subjectKind } from "@/lib/copilot";
import { isJourneyKind, journeyWords } from "@/lib/journey-words";
import { type SelectedItem, clickIntent, mediaSelection } from "@/lib/selection";
import { isTypingTarget } from "@/lib/shortcuts";
import { designs as voiceDesigns, hasVoices } from "@/lib/voice";
import { spokenGroups } from "@/lib/voices";
import { cn } from "@/lib/utils";
import { replaceUrl } from "@/lib/url";
import { AutopilotBar } from "./autopilot/autopilot-bar";
import { Composer } from "./composer";
import { GenerationGroup } from "./generation-group";
import { Inspector } from "./inspector";
import { CanonStep } from "./journey/canon-step";
import { CapsuleStep } from "./journey/capsule-step";
import { CompareStep } from "./journey/compare-step";
import { DescribeStep } from "./journey/describe-step";
import { LocationDirections, StyleDirections } from "./journey/directions-panel";
import { StyleEditor } from "@/components/world/style-editor";
import { MAX_STYLE_IMAGES, type StyleImage } from "@/lib/start";
import { styleFacts, styleImages, universeFrame } from "@/lib/style";
import { JourneyPhases, JourneyViews, NextBar, type NextAction } from "./journey/journey-rail";
import { NextSlotProvider } from "./journey/next-slot";
import { ProfileStep } from "./journey/profile-step";
import { ReferencesStep } from "./journey/references-step";
import { VoiceStudio } from "./voice/voice-studio";
import { SheetStep } from "./journey/sheet-step";
import { type TagItem, TagsStep } from "./journey/tags-step";

/** Whether an output in `state` still shows under `filter`. */
function shownUnder(filter: GalleryFilter, state: OutputState): boolean {
  return filter === "all" ? state !== "rejected" : state === filter;
}

function Notice({ children }: { children: ReactNode }) {
  return (
    <div
      data-testid="gallery-empty"
      className="rounded-card border border-dashed border-line p-8 text-center text-sm text-ink-muted"
    >
      {children}
    </div>
  );
}

/**
 * `/u/[universe]/lab/[exploration]` (docs/plan.md 17.5, S4): the composer, the gallery grouped
 * by generation, and the inspector of the selected output. The gallery filter and the selected
 * output are the URL's query; K keeps, X rejects, V opens a variation, Space opens the viewer,
 * ← and → move through the outputs.
 *
 * A character exploration is the guided journey (S5, docs/plan.md 17.7): the step rail, then
 * the step's panel; the composer, gallery and inspector are step 4. The step is `?step=`, else
 * the one recorded on the exploration, and every change of step is recorded so the journey
 * reopens where it was left.
 */
export function ExplorationScreen({
  universeSlug,
  explorationId,
}: {
  universeSlug: string;
  explorationId: string;
}) {
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const { filter, output: outputInUrl } = useMemo(
    () => parseGalleryParams(new URLSearchParams(search)),
    [search],
  );
  // The image picked counts at once, before the address follows (ST-23): « Choisir ce concept »
  // clicked right after must act on it. Forgotten as soon as the address has changed.
  const [picking, setPicking] = useState<{ from: string | null; to: string | null } | null>(null);
  if (picking && picking.from !== outputInUrl) setPicking(null);
  const outputParam = picking ? picking.to : outputInUrl;
  // « Animer cette image » (ST-11): the composer opens on a video of this image.
  const animate = useMemo(() => parseAnimate(new URLSearchParams(search)), [search]);
  const animateImage = useCallback(
    (assetId: string) => replaceUrl(`${pathname}${withAnimate(search, assetId)}`),
    [pathname, search],
  );
  const setGallery = useCallback(
    (nextFilter: GalleryFilter, nextOutput: string | null) => {
      setPicking(nextOutput === outputInUrl ? null : { from: outputInUrl, to: nextOutput });
      // The journey's step and comparison stay in the query.
      const params = new URLSearchParams(search);
      params.delete("state");
      params.delete("output");
      new URLSearchParams(galleryParamsToSearch(nextFilter, nextOutput)).forEach((v, k) =>
        params.set(k, v),
      );
      const query = params.toString();
      replaceUrl(`${pathname}${query ? `?${query}` : ""}`);
    },
    [pathname, search, outputInUrl],
  );

  const universe = useUniverseBySlug(universeSlug);
  const exploration = useExploration(explorationId);
  const update = useUpdateExploration(explorationId);
  const capabilities = useCapabilities();
  const models = useMemo(() => capabilities.data ?? [], [capabilities.data]);

  // ----- the guided journey (character explorations)
  const kind = exploration.data?.kind ?? "free";
  const journey = isJourneyKind(kind);
  const words = journeyWords(kind);
  const recorded = exploration.data?.step;
  const step = useMemo(() => parseStep(new URLSearchParams(search), recorded), [search, recorded]);
  const compareIds = useMemo(() => parseCompare(new URLSearchParams(search)), [search]);
  // A voice exploration is the voice studio itself (S10, L2-07): no prompt, no gallery.
  const voicing = kind === "voice";
  const showGallery = !voicing && (!journey || step === 4);
  const goTo = useCallback(
    (next: number, drop: readonly string[] = []) =>
      replaceUrl(`${pathname}${withStep(search, next, drop)}`),
    [pathname, search],
  );
  const setCompare = useCallback(
    (ids: readonly string[]) => replaceUrl(`${pathname}${withCompare(search, ids)}`),
    [pathname, search],
  );
  // Every step shown is recorded (once per step), so the journey reopens there.
  const recordStep = update.mutate;
  const asked = useRef<number | null>(null);
  useEffect(() => {
    if (!journey || recorded === undefined || recorded === step || asked.current === step) return;
    asked.current = step;
    recordStep({ step });
  }, [journey, recorded, step, recordStep]);
  const profiles = useProfiles(journey ? exploration.data?.entity_id : null);
  const latestProfile = profiles.data?.items[0];
  // The composer opens with the profile's prompt: shown before it is read, it would start over
  // and lose the words typed meanwhile.
  const profileReady = !journey || !exploration.data?.entity_id || !profiles.isPending;
  const profilePrompt =
    latestProfile &&
    latestProfile.revision > 1 &&
    !isEmptyPrompt(latestProfile.profile.generation_prompt as PromptDoc)
      ? (latestProfile.profile.generation_prompt as PromptDoc)
      : undefined;
  const chooseConcept = useChooseConcept(explorationId);
  const sheetChoices = useSheetChoices(explorationId);
  // Outside the journey the composer opens with the brief (« Expérimenter avec Arthur »).
  const briefPrompt = exploration.data?.brief.prompt as PromptDoc | undefined;
  const openingPrompt = briefPrompt && !isEmptyPrompt(briefPrompt) ? briefPrompt : undefined;
  // A shot opened in the Lab (S14) starts from its storyboard image: a reference, and its frame.
  const starting = useAssets(kind === "scene" ? (exploration.data?.brief.asset_ids ?? []) : []);
  const composerReady = profileReady && !starting.pending;

  // ----- « Auto » (L2-09): the Autopilot conducts the journey, and says where a person decides
  const autopilot = useAutopilot(explorationId, journey && exploration.data?.mode === "autopilot");
  const auto =
    journey && exploration.data?.mode === "autopilot" && exploration.data.status !== "archived";
  const run = auto ? (autopilot.data ?? null) : null;
  const described =
    !isEmptyPrompt((briefPrompt ?? { segments: [] }) as PromptDoc) ||
    (exploration.data?.brief.asset_ids?.length ?? 0) > 0 ||
    (latestProfile?.revision ?? 1) > 1;

  const capsule = useCapsuleBoard(journey ? exploration.data?.entity_id : null);
  const build = useLastBuild(journey ? exploration.data?.entity_id : null);
  // ----- the universe's style (L2-06): looks to compare, then the ones a person adopts
  const styling = kind === "style";
  const [adopting, setAdopting] = useState<StyleImage[] | null>(null);
  const { frame, setModeContext, setStageWidth } = useFrame();

  // Outside step 4 the journey reads every output not rejected (comparison, sheet, tags).
  const whole = (journey || voicing) && !showGallery;
  const feed = useGenerationFeed(explorationId, showGallery ? filter : "all", whole);
  const setOutput = useUpdateOutput();

  const generations = useMemo(() => (feed.data?.pages ?? []).flatMap((p) => p.items), [feed.data]);
  // The journey's gallery holds its concepts: sheet images and voices have their own phase.
  const concepts = useMemo(
    () => (journey ? generations.filter((g) => !g.sheet && g.media !== "audio") : generations),
    [journey, generations],
  );
  const { hasNextPage, isFetching, isFetchNextPageError, fetchNextPage } = feed;
  // A page of nothing but sheet images: the concepts are further back. A step reads them all.
  const wanting = whole || concepts.length === 0;
  useEffect(() => {
    if (wanting && hasNextPage && !isFetching && !isFetchNextPageError) void fetchNextPage();
  }, [wanting, hasNextPage, isFetching, isFetchNextPageError, fetchNextPage]);
  const outputs = useMemo(
    () => concepts.flatMap((g) => g.outputs.map((o) => ({ output: o, total: g.n_outputs }))),
    [concepts],
  );
  const ids = useMemo(() => outputs.map((o) => o.output.id), [outputs]);
  // Outputs as items of the global selection, in the gallery's order (⇧ click ranges).
  const choices = useMemo<SelectedItem[]>(
    () => outputs.map((o) => mediaSelection("output", outputMedia(o.output, o.total))),
    [outputs],
  );
  const selectionStore = useSelectionStore();
  const pickedItems = useSelection((s) => s.items);
  const pickedIds = useMemo(() => new Set(pickedItems.map((i) => i.id)), [pickedItems]);
  const selected =
    outputs.find((o) => o.output.id === outputParam)?.output ?? outputs[0]?.output ?? null;
  const animated = useMemo(
    () =>
      animate
        ? (generations.flatMap((g) => g.outputs).find((o) => o.asset.id === animate)?.asset ?? null)
        : null,
    [animate, generations],
  );
  const [viewerIndex, setViewerIndex] = useState<number | null>(null);
  const [compareWith, setCompareWith] = useState<string | null>(null);
  const [variationOpen, setVariationOpen] = useState(false);

  // The mode selector of the top bar belongs to this exploration while it is open.
  const title = exploration.data?.title;
  const mode = exploration.data?.mode;
  const changeMode = update.mutate;
  // What the exploration is about, by its name: Claude knows it without a mention.
  const subjectName = exploration.data?.entity_id
    ? (latestProfile?.profile.name ?? title ?? null)
    : null;
  const about = subjectKind(kind);
  // Null outside a journey: a free exploration has no step.
  const view = journey ? railEntry(step, kind).key : undefined;
  useEffect(() => {
    if (title === undefined || mode === undefined) return;
    setModeContext({
      kind: "exploration",
      id: explorationId,
      name: title,
      subject: subjectName === null ? null : { name: subjectName, kind: about },
      view,
      mode,
      conducts: journey,
      onChange: (next) => changeMode({ mode: next }),
    });
    return () => setModeContext(null);
  }, [explorationId, title, subjectName, about, view, mode, journey, changeMode, setModeContext]);

  // What the step shows in large is what Claude sees while nothing is picked (ST-22): the image
  // on the stage, the ones compared, the chosen concept; the sheet sets its own cell.
  const chosenConcept = exploration.data?.concept_asset_id ?? null;
  const onScreen = useMemo<SelectedItem[] | null>(() => {
    if (view === "sheet" && !showGallery) return null;
    const shown = showGallery
      ? [selected?.id]
      : view === "compare"
        ? compareIds
        : [outputs.find((o) => o.output.asset.id === chosenConcept)?.output.id];
    return shown.flatMap((id) => choices.find((c) => c.id === id) ?? []);
  }, [view, showGallery, selected?.id, compareIds, outputs, choices, chosenConcept]);
  useScreenContext(onScreen);
  const past = !showGallery && view !== "compare";
  useEffect(() => {
    // Past the gallery its picks are out of sight: they must not stay Claude's context.
    if (past) selectionStore.getState().unpick();
  }, [past, view, selectionStore]);

  const select = useCallback(
    (outputId: string | null) => {
      setVariationOpen(false);
      setGallery(filter, outputId);
    },
    [filter, setGallery],
  );

  /**
   * A click on an output: alone, it becomes the selection Claude receives and the inspector
   * shows it; ⌘/Ctrl click adds or removes it, ⇧ click takes the range from the last one
   * clicked. The output in the inspector counts as already picked.
   */
  const pick = useCallback(
    (output: GenerationOutput, event: Pick<MouseEvent, "shiftKey" | "metaKey" | "ctrlKey">) => {
      const item = choices.find((c) => c.id === output.id);
      if (!item) return;
      const actions = selectionStore.getState();
      const intent = clickIntent(event);
      if (intent === "select") {
        actions.select(item);
        select(output.id);
        return;
      }
      const current = selected && choices.find((c) => c.id === selected.id);
      if (current && current.id !== item.id && !actions.items.some((i) => i.id === current.id)) {
        actions.toggle(current);
      }
      if (intent === "extend") selectionStore.getState().extend(item, choices);
      else selectionStore.getState().toggle(item);
      const now = selectionStore.getState().items;
      if (now.some((i) => i.id === item.id)) select(output.id);
      else {
        const last = now.findLast((i) => i.kind === "output" && ids.includes(i.id));
        if (last && selected?.id === output.id) select(last.id);
      }
    },
    [choices, ids, select, selected, selectionStore],
  );

  const decide = useCallback(
    (output: GenerationOutput, state: "kept" | "rejected") => {
      // The inspector moves on before the output leaves the filtered gallery, and what
      // Claude is shown moves with it.
      if (selected?.id === output.id && !shownUnder(filter, state)) {
        const { items, unpick } = selectionStore.getState();
        if (items.length === 1 && items[0]!.id === output.id) unpick();
        select(neighbourOutput(ids, output.id));
      }
      setOutput.mutate({ outputId: output.id, state });
    },
    [filter, ids, select, selected?.id, selectionStore, setOutput],
  );
  const rate = (output: GenerationOutput, rating: number | null) =>
    setOutput.mutate({ outputId: output.id, rating });
  const open = useCallback(
    (output: GenerationOutput) => {
      const at = ids.indexOf(output.id);
      if (at >= 0) setViewerIndex(at);
    },
    [ids],
  );
  // A new generation leads the gallery: the "all" view shows it at once.
  const launched = () => {
    if (filter !== "all") setGallery("all", null);
    else if (animate) replaceUrl(`${pathname}${withAnimate(search, null)}`);
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!showGallery || viewerIndex !== null || !selected) return;
      if (event.metaKey || event.ctrlKey || event.altKey || isTypingTarget(event.target)) return;
      const target = event.target as HTMLElement | null;
      const onControl =
        target?.closest?.("button, a, summary, [role='button'], [role='menuitem']") &&
        !target.closest("[data-output-button]");
      const key = event.key.toLowerCase();
      if (key === "k") decide(selected, "kept");
      else if (key === "x") decide(selected, "rejected");
      else if (key === "v") setVariationOpen(true);
      else if (key === "a" && selected.asset.kind === "image") animateImage(selected.asset.id);
      else if (key === " " && !onControl) open(selected);
      else if (key === "arrowright" || key === "arrowleft") {
        const at = ids.indexOf(selected.id);
        const next = ids[at + (key === "arrowright" ? 1 : -1)];
        if (!next) return;
        const item = choices.find((c) => c.id === next);
        if (item) selectionStore.getState().select(item);
        select(next);
        document
          .querySelector<HTMLElement>(`[data-output-id="${next}"] [data-output-button]`)
          ?.focus();
      } else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    showGallery,
    viewerIndex,
    selected,
    decide,
    open,
    select,
    ids,
    choices,
    selectionStore,
    animateImage,
  ]);

  if (universe.isSuccess && universe.data === null) {
    return <p className="p-8 text-sm text-ink-muted">Univers « {universeSlug} » introuvable.</p>;
  }
  if (exploration.isError) {
    return (
      <div className="flex flex-col items-start gap-3 p-8">
        <p role="alert" className="text-sm text-danger">
          Impossible d’ouvrir cette exploration : {exploration.error.message}
        </p>
        <Button asChild variant="outline" size="sm">
          <Link href={`/u/${universeSlug}/lab`}>Retour aux explorations</Link>
        </Button>
      </div>
    );
  }

  const e = exploration.data;
  const archived = e?.status === "archived";
  const modelName = (g: Generation) => {
    const m = models.find((x) => x.backend_id === g.backend_id);
    return m ? modelLabel(m) : g.model;
  };

  const sheet = withReferences(
    sheetBoard(generations, sheetChoices.data ?? []),
    e && e.entity_id === null ? null : (capsule.data ?? []),
  );
  const sheetId = sheet.latestSheetId;
  const tagItems: TagItem[] = sheetId
    ? sheet.sets.flatMap((set) =>
        set.cells
          .filter((c) => c.output)
          .map((c) => ({ output: c.output!, label: c.label, group: set.label })),
      )
    : outputs
        .filter((o) => o.output.state === "kept")
        .map((o) => ({
          output: o.output,
          label: outputLabel(o.output.index, o.total),
          group: "Images gardées",
        }));
  const compared = compareIds.flatMap((id) => outputs.filter((o) => o.output.id === id));

  const feedError = feed.isError && (
    <p role="alert" className="text-sm text-danger">
      Impossible de charger les images : {feed.error.message}{" "}
      <Button variant="outline" size="sm" onClick={() => void feed.refetch()}>
        Réessayer
      </Button>
    </p>
  );
  const stepPanel = (x: Exploration): ReactNode => {
    const entry = railEntry(step, kind);
    if (!entry.available) {
      return <Notice>L’étape « {entry.label} » arrive prochainement.</Notice>;
    }
    // These steps show what exists: until all of it is here, they would say « Rien de lancé ».
    if (["compare", "sheet", "tags", "references"].includes(entry.key)) {
      if (feed.isError) return feedError;
      if (feed.isPending || feed.isPlaceholderData || hasNextPage) {
        return (
          <p role="status" data-testid="step-loading" className="text-sm text-ink-muted">
            Chargement des images…
          </p>
        );
      }
    }
    switch (entry.key) {
      case "describe":
        return <DescribeStep exploration={x} disabled={archived} />;
      case "structure":
        return (
          <ProfileStep
            exploration={x}
            disabled={archived}
            onEditDescription={() => goTo(2)}
            onApplied={() => goTo(4)}
          />
        );
      case "compare":
        return (
          <CompareStep
            items={compared}
            missing={compareIds.length - compared.length}
            conceptAssetId={x.concept_asset_id}
            explorationId={explorationId}
            models={models}
            disabled={archived}
            choosing={chooseConcept.isPending ? (chooseConcept.variables ?? null) : null}
            onKeep={(o) => setOutput.mutate({ outputId: o.id, state: "kept" })}
            onReject={(o) => {
              setOutput.mutate({ outputId: o.id, state: "rejected" });
              setCompare(compareIds.filter((id) => id !== o.id));
            }}
            onRemove={(o) => setCompare(compareIds.filter((id) => id !== o.id))}
            onChoose={(o) => chooseConcept.mutate(o.id, { onSuccess: () => goTo(7) })}
            onLaunched={launched}
            onBack={() => goTo(4)}
          />
        );
      case "sheet":
        return (
          <SheetStep
            exploration={x}
            generations={generations}
            models={models}
            disabled={archived}
            conducted={isConducting(run)}
            onChooseConcept={() => goTo(compareIds.length ? 5 : 4)}
          />
        );
      case "tags":
        return (
          <TagsStep items={tagItems} disabled={archived} source={sheetId ? "sheet" : "kept"} />
        );
      case "references":
        return (
          <ReferencesStep
            exploration={x}
            generations={generations}
            disabled={archived}
            onSheet={() => goTo(7)}
          />
        );
      case "voice":
        return (
          <VoiceStudio
            exploration={x}
            models={models}
            generations={generations}
            disabled={archived}
            guided
          />
        );
      case "capsule":
        return (
          <CapsuleStep
            exploration={x}
            models={models}
            disabled={archived}
            onGenerated={() => goTo(7)}
          />
        );
      case "canon":
        return (
          <CanonStep
            exploration={x}
            universeSlug={universeSlug}
            disabled={archived}
            onDone={() => goTo(14)}
            onBack={() => goTo(12)}
          />
        );
      default:
        return null;
    }
  };

  let gallery: ReactNode;
  if (feed.isError) {
    gallery = feedError;
  } else if (feed.isPending) {
    gallery = (
      <div aria-busy="true" aria-label="Chargement de la galerie" className="flex gap-3">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="h-44 w-32 animate-pulse rounded-chip bg-raised" />
        ))}
      </div>
    );
  } else if (concepts.length === 0) {
    gallery = (
      <Notice>
        {filter === "kept"
          ? "Aucune image gardée pour l’instant."
          : filter === "rejected"
            ? "Aucune image rejetée."
            : styling
              ? "Les styles dessinés apparaîtront ici, côte à côte."
              : "Vos images et vidéos apparaîtront ici. Écrivez un prompt ci-dessous, mentionnez un personnage ou un lieu avec @, puis « Générer »."}
      </Notice>
    );
  } else {
    gallery = (
      <div
        className="flex flex-col gap-6"
        aria-busy={feed.isPlaceholderData || feed.isFetchingNextPage}
        data-testid="gallery"
      >
        {concepts.map((g) => (
          <GenerationGroup
            key={g.id}
            generation={g}
            selectedOutput={selected?.id ?? null}
            isPicked={(o) => pickedIds.has(o.id)}
            modelName={modelName(g)}
            onSelect={pick}
            onOpen={open}
            onKeep={(o) => decide(o, "kept")}
            onReject={(o) => decide(o, "rejected")}
            compareOf={
              journey
                ? (o) => ({
                    picked: compareIds.includes(o.id),
                    full: compareIds.length >= COMPARE_MAX,
                    onToggle: () => setCompare(toggleCompare(compareIds, o.id)),
                  })
                : undefined
            }
          />
        ))}
        {feed.hasNextPage && (
          <div className="flex justify-center">
            <Button
              variant="outline"
              onClick={() => void feed.fetchNextPage()}
              disabled={feed.isFetchingNextPage}
            >
              {feed.isFetchingNextPage ? "Chargement…" : "Générations précédentes"}
            </Button>
          </div>
        )}
      </div>
    );
  }

  // ----- the foot of the journey: what is done, what remains, the one next action (ST-21)
  const phases = journeyPhases(kind);
  const following = phases[phaseIndex(step, kind) + 1];
  const chosenId = e?.concept_asset_id ?? null;
  const onConcept = Boolean(selected && chosenId && selected.asset.id === chosenId);
  const cells = sheet.sets.flatMap((set) => set.cells);
  const references = capsule.data ?? [];
  const voiceChosen = references.some((i) => i.role === "voice" && i.status === "approved");
  const voicesProposed =
    voiceDesigns(generations).length + spokenGroups(generations, "audition").length;
  const waiting = cells.filter(awaitsAnswer).map((c) => c.label);
  const nextBar = (): NextAction => {
    const facts = journeyFacts({
      step,
      kind,
      name: e?.title ?? "",
      described:
        !isEmptyPrompt((briefPrompt ?? { segments: [] }) as PromptDoc) ||
        (e?.brief.asset_ids?.length ?? 0) > 0,
      profiled: (latestProfile?.revision ?? 1) > 1,
      images: outputs.length,
      coming: concepts.reduce((n, g) => n + pendingOutputs(g), 0),
      kept: outputs.filter((o) => o.output.state === "kept").length,
      comparing: compared.length,
      concept: chosenId !== null,
      onConcept,
      sheet: {
        total: cells.length,
        made: cells.filter((c) => c.output).length,
        validated: cells.filter((c) => c.reference === "approved").length,
        waiting,
        running: sheet.running,
      },
      references: {
        approved: references.filter((i) => i.status === "approved").length,
        candidates: references.filter((i) => i.status === "candidate").length,
      },
      voice: voiceChosen,
      voiceModel: hasVoices(models),
      voices: voicesProposed,
      check: build.data
        ? {
            complete: build.data.complete,
            missing: build.data.checks.filter((c) => c.required && !c.ok).map((c) => c.label),
          }
        : null,
      inCanon: step >= 14,
    });
    const move = (label: string, to: number, testId?: string) => ({
      label,
      step: to,
      testId,
      onClick: () => goTo(to),
    });
    const onward = following
      ? move(
          following.key === "voice" ? "Passer à la voix" : "Passer au canon",
          following.entries[0]!.step,
        )
      : undefined;
    switch (railEntry(step, kind).key) {
      case "describe":
        return { ...facts, action: move("Passer à la fiche", 3) };
      case "structure":
        return {
          ...facts,
          action: { ...move("Passer aux images", 4), skipLabel: "Passer sans fiche" },
        };
      case "concepts":
        if (onConcept) return { ...facts, action: move("Continuer", 7) };
        // Nothing to choose yet: the prompt, or Claude's directions, are the thing to do.
        if (outputs.length === 0) return facts;
        return {
          ...facts,
          action: {
            label: chooseConcept.isPending ? "Un instant…" : "Choisir ce concept",
            testId: "choose-selected",
            disabled:
              archived || chooseConcept.isPending || !selected || selected.asset.kind !== "image",
            onClick: () =>
              selected && chooseConcept.mutate(selected.id, { onSuccess: () => goTo(7) }),
          },
        };
      case "compare":
        return { ...facts, action: chosenId ? move("Continuer", 7) : undefined };
      case "sheet":
        return {
          ...facts,
          action:
            chosenId && onward
              ? {
                  ...onward,
                  skipLabel: cells.length ? "Continuer ainsi" : "Passer cette étape",
                  // Images are arriving or wait for an answer: that comes first.
                  quiet: sheet.running || waiting.length > 0,
                }
              : move("Choisir un concept", 4),
        };
      case "capsule":
        return {
          ...facts,
          action: {
            ...move("Faire entrer au canon", 13, "capsule-to-canon"),
            skipLabel: "Continuer ainsi",
            // « Ce concept est-il la référence officielle ? » comes first.
            quiet:
              references.some((i) => i.role === "anchor" && i.status === "candidate") &&
              !references.some((i) => i.is_anchor && i.status === "approved"),
          },
        };
      case "voice":
        return {
          ...facts,
          action: onward && {
            ...onward,
            skipLabel: "Passer sans voix",
            quiet: voicesProposed > 0 && !voiceChosen,
          },
        };
      case "canon":
        return facts;
      default:
        return { ...facts, action: onward };
    }
  };
  const styleNext = (): NextAction => {
    const official = styleImages(universe.data?.style);
    const picked = pickedItems.flatMap((i) => outputs.filter((o) => o.output.id === i.id));
    const taken = (picked.length > 1 ? picked.map((o) => o.output) : selected ? [selected] : [])
      .filter((o) => o.asset.kind === "image")
      .slice(0, MAX_STYLE_IMAGES);
    const already = taken.length === 1 && official.some((i) => i.asset_id === taken[0]!.asset.id);
    return {
      ...styleFacts({
        images: outputs.length,
        coming: concepts.reduce((n, g) => n + pendingOutputs(g), 0),
        official: already,
        chosen: taken.length,
      }),
      action:
        outputs.length === 0 || adopting
          ? undefined
          : {
              label: taken.length > 1 ? `Adopter ces ${taken.length} images` : "Adopter ce style",
              testId: "adopt-selected",
              disabled: archived || already || taken.length === 0,
              onClick: () =>
                setAdopting(
                  taken.map((o) => ({
                    asset_id: o.asset.id,
                    sha256: o.asset.sha256,
                    width: o.asset.width ?? null,
                    height: o.asset.height ?? null,
                  })),
                ),
            },
    };
  };
  // Two results picked (⌘/Ctrl click): the viewer opens on them, one beside the other (L2-04).
  const pickedPair = pickedItems.flatMap((i) => (ids.includes(i.id) ? [i.id] : []));
  const compareTwo = showGallery && pickedPair.length === 2 && (
    <Button
      variant="outline"
      size="sm"
      data-testid="compare-two"
      onClick={() => {
        const [first, second] = [...pickedPair].sort((x, y) => ids.indexOf(x) - ids.indexOf(y));
        setCompareWith(first!);
        setViewerIndex(ids.indexOf(second!));
      }}
    >
      <Columns2 aria-hidden="true" />
      Comparer les deux
    </Button>
  );
  const compareButton = journey && step === 4 && compareIds.length > 0 && (
    <Button
      variant="outline"
      size="lg"
      data-testid="open-compare"
      disabled={!canCompare(compareIds)}
      title={canCompare(compareIds) ? undefined : "Cochez au moins deux images"}
      onClick={() => goTo(5)}
    >
      <Columns2 aria-hidden="true" />
      Comparer ({compareIds.length})
    </Button>
  );
  const filters = showGallery && (concepts.length > 0 || filter !== "all") && (
    <div
      role="group"
      aria-label="Filtre de la galerie"
      className="flex rounded-chip bg-panel p-0.5"
    >
      {GALLERY_FILTERS.map((f) => (
        <button
          key={f.value}
          type="button"
          aria-pressed={filter === f.value}
          data-value={f.value}
          onClick={() => setGallery(f.value, null)}
          className={cn(
            "h-8 rounded-[calc(var(--radius-chip)-2px)] px-3 text-sm",
            filter === f.value
              ? "bg-overlay font-medium text-ink"
              : "text-ink-muted hover:text-ink",
          )}
        >
          {f.label}
        </button>
      ))}
    </div>
  );
  const staged = showGallery && selected !== null;

  return (
    <NextSlotProvider>
      <div className="flex h-full min-h-0 flex-col">
        <div className="flex shrink-0 flex-col gap-2 px-6 pt-4 pb-3">
          <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Button asChild variant="ghost" size="icon" aria-label="Retour au Creative Lab">
              <Link href={`/u/${universeSlug}/lab`}>
                <ArrowLeft aria-hidden="true" />
              </Link>
            </Button>
            <h1 className="min-w-0 truncate text-xl font-semibold" data-testid="exploration-title">
              {e?.title ?? "…"}
            </h1>
            {e && (
              <p className="text-sm text-ink-muted" data-testid="exploration-kind">
                {EXPLORATION_KIND_LABELS[e.kind]}
                {archived && " · archivé"}
              </p>
            )}
            {e?.shot && (
              <Button asChild variant="ghost" size="sm" data-testid="back-to-shot">
                <Link
                  href={shotHref(e.shot.episode_id, e.shot.id)}
                  title="Le plan d’où vient cette exploration : une vidéo d’ici peut y être adoptée"
                >
                  <Film aria-hidden="true" />
                  Revenir au plan {shotNumber(e.shot.key)}
                </Link>
              </Button>
            )}
            {e && (
              <Button
                variant="ghost"
                size={archived ? "sm" : "icon"}
                aria-label={archived ? undefined : "Archiver"}
                title={archived ? undefined : "Archiver"}
                disabled={update.isPending}
                onClick={() => update.mutate({ status: archived ? "active" : "archived" })}
              >
                {archived ? <ArchiveRestore aria-hidden="true" /> : <Archive aria-hidden="true" />}
                {archived && "Restaurer"}
              </Button>
            )}
            <span className="flex-1" />
            {!journey && compareTwo}
            {!journey && filters}
            {journey && e && (
              <JourneyPhases
                step={step}
                kind={kind}
                reached={e.step ?? step}
                onStep={(next) => goTo(next)}
              />
            )}
          </header>
          {journey && e && (
            <JourneyViews step={step} kind={kind} onStep={(next) => goTo(next)}>
              {compareTwo}
              {filters}
            </JourneyViews>
          )}
          {(update.isError || setOutput.isError || chooseConcept.isError) && (
            <p role="alert" className="text-sm text-danger">
              {chooseConcept.isError && "Le concept n’est pas choisi : "}
              {(update.error ?? setOutput.error ?? chooseConcept.error)?.message}
            </p>
          )}
        </div>

        <div className="flex min-h-0 flex-1 px-6">
          {staged && (
            <>
              <div className="min-h-0 shrink-0 pb-4" style={{ width: `${frame.stageWidth}%` }}>
                <Inspector
                  output={selected}
                  explorationId={explorationId}
                  models={models}
                  onKeep={(o) => decide(o, "kept")}
                  onReject={(o) => decide(o, "rejected")}
                  onRate={rate}
                  onOpen={open}
                  onLaunched={launched}
                  variationOpen={variationOpen}
                  onVariationOpen={setVariationOpen}
                  onAnimate={(o) => animateImage(o.asset.id)}
                />
              </div>
              <Splitter
                label="Largeur de l’image choisie"
                testId="stage-resize"
                value={frame.stageWidth}
                min={STAGE_WIDTH.min}
                max={STAGE_WIDTH.max}
                step={2}
                perPixel={(handle) => 100 / (handle.parentElement?.clientWidth || 1000)}
                onChange={setStageWidth}
              />
            </>
          )}
          <section
            aria-label={showGallery ? "Images" : voicing ? "Voix" : railEntry(step, kind).label}
            data-testid="work-area"
            // Focusable: it scrolls, and may hold nothing focusable.
            tabIndex={0}
            className="-mx-1 flex min-w-0 flex-1 flex-col gap-5 overflow-y-auto px-1 pt-1 pb-5 outline-none"
          >
            {showGallery ? (
              <>
                {styling && e && universe.data && adopting && (
                  <StyleEditor
                    universe={universe.data}
                    initial={adopting}
                    onDone={() => setAdopting(null)}
                    onCancel={() => setAdopting(null)}
                  />
                )}
                {styling && e && universe.data && !adopting && (
                  <StyleDirections
                    exploration={e}
                    models={models}
                    disabled={archived}
                    started={concepts.length > 0}
                    frame={universeFrame(universe.data.style)}
                    onLaunched={() => setGallery("all", null)}
                  />
                )}
                {journey && words.directions && e && (
                  <LocationDirections
                    exploration={e}
                    models={models}
                    disabled={archived}
                    started={concepts.length > 0}
                    onLaunched={() => setGallery("all", null)}
                  />
                )}
                {gallery}
              </>
            ) : (
              <>
                {voicing && e && (
                  <VoiceStudio
                    exploration={e}
                    models={models}
                    generations={generations}
                    disabled={archived}
                  />
                )}
                {/* Images made here before the studio existed are not lost. */}
                {voicing && concepts.some((g) => g.media !== "audio") && gallery}
                {journey && e && stepPanel(e)}
              </>
            )}
          </section>
        </div>

        {showGallery && universe.data && e && !composerReady && (
          <div
            aria-hidden="true"
            className="h-28 shrink-0 animate-pulse border-t border-line bg-panel"
          />
        )}
        {showGallery && universe.data && e && composerReady && !adopting && !isConducting(run) && (
          <Composer
            key={
              animate ? `animate:${animate}` : journey ? (latestProfile?.id ?? "none") : "composer"
            }
            universeId={universe.data.id}
            explorationId={explorationId}
            disabled={archived}
            onLaunched={launched}
            initialPrompt={
              animate ? animatePrompt(animate) : journey ? profilePrompt : openingPrompt
            }
            initialOutfits={parseOutfit(search)}
            initialReferences={animate ? undefined : startOverrides(starting.data)}
            initialMedia={
              animate || new URLSearchParams(search).get("media") === "video" ? "video" : "image"
            }
            frameOf={
              animated ??
              starting.data[0] ??
              (journey ? words.frame : styling ? universeFrame(universe.data.style) : null)
            }
            roomy={feed.isSuccess && concepts.length === 0 && filter === "all"}
            quiet={styling || auto || (journey && (words.directions || concepts.length > 0))}
          />
        )}
        {auto && e ? (
          <AutopilotBar
            explorationId={explorationId}
            described={described}
            view={step}
            onStep={goTo}
            onLeave={() => update.mutate({ mode: "copilot" })}
          >
            {compareButton}
          </AutopilotBar>
        ) : (
          journey && e && <NextBar next={nextBar()}>{compareButton}</NextBar>
        )}
        {styling && e && <NextBar next={styleNext()} />}
        <Viewer
          items={outputs.map((o) => ({
            ...outputMedia(o.output, o.total),
            entityId: exploration.data?.entity_id,
          }))}
          index={viewerIndex}
          onIndexChange={(i) => {
            setViewerIndex(i);
            const id = ids[i];
            if (id) select(id);
          }}
          onClose={() => {
            setViewerIndex(null);
            setCompareWith(null);
          }}
          start={{ compareWith }}
          actions={(item) => {
            const found = outputs.find((o) => o.output.id === item.id)?.output;
            if (!found) return null;
            return (
              <div className="flex items-center gap-1" role="group" aria-label="Décision">
                {found.state !== "kept" && (
                  <Button
                    size="sm"
                    variant="outline"
                    data-testid="viewer-keep"
                    onClick={() => decide(found, "kept")}
                  >
                    <Check aria-hidden="true" />
                    Garder
                  </Button>
                )}
                {found.state !== "rejected" && (
                  <Button
                    size="sm"
                    variant="outline"
                    data-testid="viewer-reject"
                    onClick={() => decide(found, "rejected")}
                  >
                    <X aria-hidden="true" />
                    Rejeter
                  </Button>
                )}
                {found.asset.kind === "image" && (
                  <>
                    <Button
                      size="sm"
                      variant="outline"
                      data-testid="viewer-variation"
                      onClick={() => {
                        setViewerIndex(null);
                        select(found.id);
                        setVariationOpen(true);
                      }}
                    >
                      <Shuffle aria-hidden="true" />
                      Variation
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      data-testid="viewer-animate"
                      onClick={() => {
                        setViewerIndex(null);
                        animateImage(found.asset.id);
                      }}
                    >
                      <Clapperboard aria-hidden="true" />
                      Animer cette image
                    </Button>
                    <AddReference media={item} />
                  </>
                )}
              </div>
            );
          }}
          hasMore={feed.hasNextPage}
          onLoadMore={() => void feed.fetchNextPage()}
        />
      </div>
    </NextSlotProvider>
  );
}
