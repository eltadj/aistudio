"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import {
  Archive,
  ArchiveRestore,
  ArrowLeft,
  Check,
  Clapperboard,
  Columns2,
  Shuffle,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { animatePrompt, parseAnimate, withAnimate } from "@/lib/animate";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { useSelection, useSelectionStore } from "@/components/selection-provider";
import { AddReference } from "@/components/capsule/add-reference";
import { Viewer } from "@/components/media/viewer";
import { Button } from "@/components/ui/button";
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
} from "@/lib/lab";
import {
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
  isJourneyKind,
  railEntry,
  sheetBoard,
  stepLabel,
  toggleCompare,
  withCompare,
  withStep,
} from "@/lib/journey";
import { useChooseConcept, useProfiles, useSheetChoices } from "@/lib/journey-queries";
import { isEmptyPrompt } from "@/lib/prompt-doc";
import { useUniverseBySlug } from "@/lib/queries";
import { type SelectedItem, clickIntent, mediaSelection } from "@/lib/selection";
import { isTypingTarget } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";
import { Composer } from "./composer";
import { GenerationGroup } from "./generation-group";
import { Inspector } from "./inspector";
import { CanonStep } from "./journey/canon-step";
import { CapsuleStep } from "./journey/capsule-step";
import { CompareStep } from "./journey/compare-step";
import { DescribeStep } from "./journey/describe-step";
import { DirectionsPanel } from "./journey/directions-panel";
import { JourneyNext, JourneyRail } from "./journey/journey-rail";
import { ProfileStep } from "./journey/profile-step";
import { ReferencesStep } from "./journey/references-step";
import { VoiceStep } from "./journey/voice-step";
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
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const { filter, output: outputParam } = useMemo(
    () => parseGalleryParams(new URLSearchParams(search)),
    [search],
  );
  // « Animer cette image » (ST-11): the composer opens on a video of this image.
  const animate = useMemo(() => parseAnimate(new URLSearchParams(search)), [search]);
  const animateImage = useCallback(
    (assetId: string) =>
      router.replace(`${pathname}${withAnimate(search, assetId)}`, { scroll: false }),
    [router, pathname, search],
  );
  const setGallery = useCallback(
    (nextFilter: GalleryFilter, nextOutput: string | null) => {
      // The journey's step and comparison stay in the query.
      const params = new URLSearchParams(search);
      params.delete("state");
      params.delete("output");
      new URLSearchParams(galleryParamsToSearch(nextFilter, nextOutput)).forEach((v, k) =>
        params.set(k, v),
      );
      const query = params.toString();
      router.replace(`${pathname}${query ? `?${query}` : ""}`, { scroll: false });
    },
    [router, pathname, search],
  );

  const universe = useUniverseBySlug(universeSlug);
  const exploration = useExploration(explorationId);
  const update = useUpdateExploration(explorationId);
  const capabilities = useCapabilities();
  const models = useMemo(() => capabilities.data ?? [], [capabilities.data]);

  // ----- the guided journey (character explorations)
  const kind = exploration.data?.kind ?? "free";
  const journey = isJourneyKind(kind);
  const recorded = exploration.data?.step;
  const step = useMemo(() => parseStep(new URLSearchParams(search), recorded), [search, recorded]);
  const compareIds = useMemo(() => parseCompare(new URLSearchParams(search)), [search]);
  const showGallery = !journey || step === 4;
  const goTo = useCallback(
    (next: number, drop: readonly string[] = []) =>
      router.replace(`${pathname}${withStep(search, next, drop)}`, { scroll: false }),
    [router, pathname, search],
  );
  const setCompare = useCallback(
    (ids: readonly string[]) =>
      router.replace(`${pathname}${withCompare(search, ids)}`, { scroll: false }),
    [router, pathname, search],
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

  // Outside step 4 the journey reads every output not rejected (comparison, sheet, tags).
  const feed = useGenerationFeed(explorationId, showGallery ? filter : "all");
  const setOutput = useUpdateOutput();

  const generations = useMemo(() => (feed.data?.pages ?? []).flatMap((p) => p.items), [feed.data]);
  const outputs = useMemo(
    () => generations.flatMap((g) => g.outputs.map((o) => ({ output: o, total: g.n_outputs }))),
    [generations],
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
  const [viewerIndex, setViewerIndex] = useState<number | null>(null);
  const [variationOpen, setVariationOpen] = useState(false);

  // The mode selector of the top bar belongs to this exploration while it is open.
  const { setModeContext } = useFrame();
  const title = exploration.data?.title;
  const mode = exploration.data?.mode;
  const changeMode = update.mutate;
  useEffect(() => {
    if (title === undefined || mode === undefined) return;
    setModeContext({
      kind: "exploration",
      id: explorationId,
      name: title,
      mode,
      onChange: (next) => changeMode({ mode: next }),
    });
    return () => setModeContext(null);
  }, [explorationId, title, mode, changeMode, setModeContext]);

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
      // The inspector moves on before the output leaves the filtered gallery.
      if (selected?.id === output.id && !shownUnder(filter, state)) {
        select(neighbourOutput(ids, output.id));
      }
      setOutput.mutate({ outputId: output.id, state });
    },
    [filter, ids, select, selected?.id, setOutput],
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
    else if (animate) router.replace(`${pathname}${withAnimate(search, null)}`, { scroll: false });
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

  const sheet = sheetBoard(generations, sheetChoices.data ?? []);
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
          group: "Sorties gardées",
        }));
  const compared = compareIds.flatMap((id) => outputs.filter((o) => o.output.id === id));

  const stepPanel = (x: Exploration): ReactNode => {
    const entry = railEntry(step, kind);
    if (!entry.available) {
      return <Notice>L’étape « {entry.label} » arrive prochainement.</Notice>;
    }
    switch (entry.key) {
      case "describe":
        return <DescribeStep exploration={x} disabled={archived} onContinue={() => goTo(3)} />;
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
            onContinue={() => goTo(12)}
          />
        );
      case "voice":
        return (
          <VoiceStep
            exploration={x}
            models={models}
            generations={generations}
            disabled={archived}
            onContinue={() => goTo(12)}
          />
        );
      case "capsule":
        return (
          <CapsuleStep
            exploration={x}
            models={models}
            disabled={archived}
            onReview={() => goTo(10)}
            onGenerated={() => goTo(7)}
            onCanon={() => goTo(13)}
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
    gallery = (
      <p role="alert" className="text-sm text-danger">
        Impossible de charger la galerie : {feed.error.message}{" "}
        <Button variant="outline" size="sm" onClick={() => void feed.refetch()}>
          Réessayer
        </Button>
      </p>
    );
  } else if (feed.isPending) {
    gallery = (
      <div aria-busy="true" aria-label="Chargement de la galerie" className="flex gap-3">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="h-44 w-32 animate-pulse rounded-chip bg-raised" />
        ))}
      </div>
    );
  } else if (generations.length === 0) {
    gallery = (
      <Notice>
        {filter === "kept"
          ? "Aucune sortie gardée pour l’instant."
          : filter === "rejected"
            ? "Aucune sortie rejetée."
            : "Rien de généré encore. Écrivez un prompt, mentionnez un personnage avec @, puis « Générer »."}
      </Notice>
    );
  } else {
    gallery = (
      <div
        className="flex flex-col gap-4"
        aria-busy={feed.isPlaceholderData || feed.isFetchingNextPage}
        data-testid="gallery"
      >
        {generations.map((g) => (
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

  return (
    <div className="flex h-full min-h-0">
      <section
        aria-label="Exploration"
        className="flex min-w-0 flex-1 flex-col gap-4 overflow-y-auto p-6"
      >
        <header className="flex flex-wrap items-center gap-3">
          <Button asChild variant="ghost" size="icon" aria-label="Retour aux explorations">
            <Link href={`/u/${universeSlug}/lab`}>
              <ArrowLeft aria-hidden="true" />
            </Link>
          </Button>
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-lg font-semibold" data-testid="exploration-title">
              {e?.title ?? "…"}
            </h1>
            {e && (
              <p className="text-xs text-ink-muted">
                {EXPLORATION_KIND_LABELS[e.kind]}
                {journey && ` · ${stepLabel(step)} · ${railEntry(step, kind).label}`}
                {archived && " · archivée"}
              </p>
            )}
          </div>
          {e && (
            <Button
              variant="outline"
              size="sm"
              disabled={update.isPending}
              onClick={() => update.mutate({ status: archived ? "active" : "archived" })}
            >
              {archived ? <ArchiveRestore aria-hidden="true" /> : <Archive aria-hidden="true" />}
              {archived ? "Restaurer" : "Archiver"}
            </Button>
          )}
        </header>
        {update.isError && (
          <p role="alert" className="text-xs text-danger">
            {update.error.message}
          </p>
        )}
        {journey && e && (
          <JourneyRail
            step={step}
            kind={kind}
            reached={e.step ?? step}
            onStep={(next) => goTo(next)}
          />
        )}
        {showGallery && (
          <>
            {journey && (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold">4 · Concepts</h2>
                <span className="flex items-center gap-2 text-xs text-ink-muted">
                  Cochez « Comparer » sur 2 à 4 concepts
                  <Button
                    size="sm"
                    variant="outline"
                    data-testid="open-compare"
                    disabled={!canCompare(compareIds)}
                    onClick={() => goTo(5)}
                  >
                    <Columns2 aria-hidden="true" />
                    Comparer ({compareIds.length})
                  </Button>
                </span>
              </div>
            )}
            {journey && kind === "location" && e && (
              <DirectionsPanel
                exploration={e}
                models={models}
                disabled={archived}
                onLaunched={() => setGallery("all", null)}
              />
            )}
            {universe.data && e && (
              <Composer
                key={
                  animate
                    ? `animate:${animate}`
                    : journey
                      ? (latestProfile?.id ?? "none")
                      : "composer"
                }
                universeId={universe.data.id}
                explorationId={explorationId}
                disabled={archived}
                onLaunched={launched}
                initialPrompt={
                  animate ? animatePrompt(animate) : journey ? profilePrompt : openingPrompt
                }
                initialMedia={animate ? "video" : "image"}
              />
            )}
            <nav aria-label="Filtre de la galerie" className="flex items-center gap-1">
              {GALLERY_FILTERS.map((f) => (
                <button
                  key={f.value}
                  type="button"
                  aria-pressed={filter === f.value}
                  data-value={f.value}
                  onClick={() => setGallery(f.value, null)}
                  className={cn(
                    "inline-flex h-7 items-center rounded-chip border px-2.5 text-xs transition-colors",
                    filter === f.value
                      ? "border-line-strong bg-overlay text-ink"
                      : "border-transparent text-ink-muted hover:bg-raised hover:text-ink",
                  )}
                >
                  {f.label}
                </button>
              ))}
            </nav>
            {setOutput.isError && (
              <p role="alert" className="text-xs text-danger">
                {setOutput.error.message}
              </p>
            )}
            {gallery}
          </>
        )}
        {journey && e && !showGallery && stepPanel(e)}
        {journey && e && <JourneyNext step={step} kind={kind} onStep={(next) => goTo(next)} />}
        {chooseConcept.isError && (
          <p role="alert" className="text-xs text-danger">
            Le concept n’est pas choisi : {chooseConcept.error.message}
          </p>
        )}
      </section>
      <div
        className={cn(
          "w-80 shrink-0 overflow-y-auto border-l border-line bg-panel",
          !showGallery && "hidden",
        )}
      >
        <Inspector
          output={selected}
          explorationId={explorationId}
          models={models}
          onKeep={(o) => decide(o, "kept")}
          onReject={(o) => decide(o, "rejected")}
          onRate={rate}
          onOpen={open}
          onSelect={select}
          onLaunched={launched}
          variationOpen={variationOpen}
          onVariationOpen={setVariationOpen}
          onAnimate={(o) => animateImage(o.asset.id)}
        />
      </div>
      <Viewer
        items={outputs.map((o) => outputMedia(o.output, o.total))}
        index={viewerIndex}
        onIndexChange={(i) => {
          setViewerIndex(i);
          const id = ids[i];
          if (id) select(id);
        }}
        onClose={() => setViewerIndex(null)}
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
                  <AddReference media={{ ...item, entityId: exploration.data?.entity_id }} />
                </>
              )}
            </div>
          );
        }}
        hasMore={feed.hasNextPage}
        onLoadMore={() => void feed.fetchNextPage()}
      />
    </div>
  );
}
