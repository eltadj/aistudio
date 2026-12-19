"use client";

import { Archive, ArchiveRestore, ArrowLeft } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { Viewer } from "@/components/media/viewer";
import { Button } from "@/components/ui/button";
import {
  EXPLORATION_KIND_LABELS,
  GALLERY_FILTERS,
  type GalleryFilter,
  type Generation,
  type GenerationOutput,
  type OutputState,
  galleryParamsToSearch,
  modelLabel,
  neighbourOutput,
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
import { useUniverseBySlug } from "@/lib/queries";
import { isTypingTarget } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";
import { Composer } from "./composer";
import { GenerationGroup } from "./generation-group";
import { Inspector } from "./inspector";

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
  const setGallery = useCallback(
    (nextFilter: GalleryFilter, nextOutput: string | null) =>
      router.replace(`${pathname}${galleryParamsToSearch(nextFilter, nextOutput)}`, {
        scroll: false,
      }),
    [router, pathname],
  );

  const universe = useUniverseBySlug(universeSlug);
  const exploration = useExploration(explorationId);
  const update = useUpdateExploration(explorationId);
  const capabilities = useCapabilities();
  const models = useMemo(() => capabilities.data ?? [], [capabilities.data]);
  const feed = useGenerationFeed(explorationId, filter);
  const setOutput = useUpdateOutput();

  const generations = useMemo(() => (feed.data?.pages ?? []).flatMap((p) => p.items), [feed.data]);
  const outputs = useMemo(
    () => generations.flatMap((g) => g.outputs.map((o) => ({ output: o, total: g.n_outputs }))),
    [generations],
  );
  const ids = useMemo(() => outputs.map((o) => o.output.id), [outputs]);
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
      name: title,
      mode,
      onChange: (next) => changeMode({ mode: next }),
    });
    return () => setModeContext(null);
  }, [title, mode, changeMode, setModeContext]);

  const select = useCallback(
    (outputId: string | null) => {
      setVariationOpen(false);
      setGallery(filter, outputId);
    },
    [filter, setGallery],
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
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (viewerIndex !== null || !selected) return;
      if (event.metaKey || event.ctrlKey || event.altKey || isTypingTarget(event.target)) return;
      const target = event.target as HTMLElement | null;
      const onControl =
        target?.closest?.("button, a, summary, [role='button'], [role='menuitem']") &&
        !target.closest("[data-output-button]");
      const key = event.key.toLowerCase();
      if (key === "k") decide(selected, "kept");
      else if (key === "x") decide(selected, "rejected");
      else if (key === "v") setVariationOpen(true);
      else if (key === " " && !onControl) open(selected);
      else if (key === "arrowright" || key === "arrowleft") {
        const at = ids.indexOf(selected.id);
        const next = ids[at + (key === "arrowright" ? 1 : -1)];
        if (!next) return;
        select(next);
        document
          .querySelector<HTMLElement>(`[data-output-id="${next}"] [data-output-button]`)
          ?.focus();
      } else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [viewerIndex, selected, decide, open, select, ids]);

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
            modelName={modelName(g)}
            onSelect={(o) => select(o.id)}
            onOpen={open}
            onKeep={(o) => decide(o, "kept")}
            onReject={(o) => decide(o, "rejected")}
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
        {universe.data && (
          <Composer
            universeId={universe.data.id}
            explorationId={explorationId}
            disabled={archived}
            onLaunched={launched}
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
      </section>
      <div className="w-80 shrink-0 overflow-y-auto border-l border-line bg-panel">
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
        hasMore={feed.hasNextPage}
        onLoadMore={() => void feed.fetchNextPage()}
      />
    </div>
  );
}
