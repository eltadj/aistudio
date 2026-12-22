"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { type ReactNode, useCallback, useMemo } from "react";
import { useSelection } from "@/components/selection-provider";
import { Button } from "@/components/ui/button";
import {
  EMPTY_GALLERY,
  type GalleryFilters,
  type GalleryItem,
  galleryToSearch,
  isGalleryFiltered,
  parseGallery,
} from "@/lib/gallery";
import {
  useForgetFilters,
  useReadSimilar,
  useSaveFilters,
  useSavedFilters,
  useSimilar,
  useSimilarEstimate,
  useUniverseGallery,
} from "@/lib/gallery-queries";
import { useBulkOutputs } from "@/lib/journey-queries";
import { modelLabel } from "@/lib/lab";
import { useCapabilities } from "@/lib/lab-queries";
import { DEFAULT_FILTERS, thumbnailUrl } from "@/lib/library";
import { useLibrary, useUniverseBySlug } from "@/lib/queries";
import { toast } from "@/lib/toast";
import { replaceUrl } from "@/lib/url";
import { type GalleryModelChoice, GalleryFilterBar, type GallerySubject } from "./gallery-filters";
import { GalleryGrid } from "./gallery-grid";
import { GalleryLike } from "./gallery-like";
import { SearchBox } from "./library-filters";
import { LibraryTabs } from "./library-tabs";

const DONE = { kept: "gardée", rejected: "rejetée", new: "remise à trier" } as const;

function Notice({ children }: { children: ReactNode }) {
  return (
    <div
      data-testid="gallery-empty"
      className="flex flex-col items-center gap-3 rounded-card border border-dashed border-line p-10 text-center text-sm text-ink-muted"
    >
      {children}
    </div>
  );
}

/**
 * `/u/[universe]/library/gallery` (docs/plan.md 17.5, S11; L2-11): everything the Lab made in
 * this universe, filtered, sorted by grouped actions, and « Plus comme celle-ci ». Filters and
 * the image compared are the URL's query.
 */
export function GalleryScreen({ universeSlug }: { universeSlug: string }) {
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const filters = useMemo(() => parseGallery(new URLSearchParams(search)), [search]);
  const like = new URLSearchParams(search).get("like");
  const unpick = useSelection((s) => s.unpick);
  const go = useCallback(
    (next: GalleryFilters, likeId: string | null = null) => {
      // A search typed just before leaving must not bring the person back here.
      if (window.location.pathname !== pathname) return;
      replaceUrl(`${pathname}${galleryToSearch(next, likeId)}`);
      unpick();
    },
    [pathname, unpick],
  );

  const universe = useUniverseBySlug(universeSlug);
  const universeId = universe.data?.id;
  const feed = useUniverseGallery(universeId, filters, like === null);
  const first = feed.data?.pages[0];
  const items = useMemo(() => feed.data?.pages.flatMap((p) => p.items) ?? [], [feed.data]);

  const entities = useLibrary(universeId, DEFAULT_FILTERS);
  const subjects = useMemo<GallerySubject[]>(
    () =>
      (entities.data?.pages.flatMap((p) => p.items) ?? []).map((e) => ({
        id: e.id,
        name: e.name,
        kind: e.kind,
        thumbUrl: thumbnailUrl(e),
      })),
    [entities.data],
  );
  const capabilities = useCapabilities();
  const models = useMemo<GalleryModelChoice[]>(
    () =>
      (first?.models ?? []).map((m) => {
        const known = capabilities.data?.find((c) => c.backend_id === m.backend_id);
        return {
          id: m.backend_id,
          label: known ? modelLabel(known) : m.backend_id,
          count: m.count,
        };
      }),
    [first, capabilities.data],
  );

  const saved = useSavedFilters(universeId);
  const save = useSaveFilters(universeId);
  const forget = useForgetFilters(universeId);

  const estimate = useSimilarEstimate(like);
  const free = estimate.data?.to_read === 0;
  const similar = useSimilar(like, free);
  const read = useReadSimilar(like);
  const found = like ? (similar.data ?? null) : null;

  const bulk = useBulkOutputs();
  const actions = {
    busy: bulk.isPending,
    onState: (ids: string[], state: "new" | "kept" | "rejected") =>
      bulk.mutate(
        { output_ids: ids, state },
        {
          onSuccess: () => {
            if (ids.length > 1) {
              toast(`${ids.length} créations ${DONE[state]}${state === "new" ? "" : "s"}.`);
            }
            // What the filter no longer shows must not stay picked.
            if (state === "rejected") unpick();
          },
        },
      ),
    onTag: (ids: string[], tag: string) =>
      bulk.mutate(
        { output_ids: ids, add_tags: [tag] },
        { onSuccess: () => toast(`Tag « ${tag} » ajouté.`) },
      ),
    onLike: (item: GalleryItem) => go(filters, item.output.id),
  };

  if (universe.isSuccess && universe.data === null) {
    return <p className="p-8 text-sm text-ink-muted">Univers « {universeSlug} » introuvable.</p>;
  }

  const grid = { universeSlug, actions };
  let body: ReactNode;
  if (like !== null) {
    body = (
      <>
        <GalleryLike
          source={estimate.data?.source ?? null}
          estimate={estimate}
          found={found}
          pending={read.isPending || (free && similar.isFetching)}
          error={read.error?.message ?? similar.error?.message ?? null}
          onRead={(usd) => read.mutate(usd)}
          onClose={() => go(filters)}
        />
        {found &&
          (found.items.length > 0 ? (
            <GalleryGrid
              {...grid}
              items={found.items}
              label="Créations les plus proches"
              compared={found.method === "image"}
            />
          ) : (
            <Notice>Rien d’autre à comparer dans cet univers pour l’instant.</Notice>
          ))}
      </>
    );
  } else {
    const total = first?.total ?? items.length;
    body = (
      <>
        <GalleryFilterBar
          filters={filters}
          subjects={subjects}
          models={models}
          saved={saved.data ?? []}
          saving={save.isPending}
          saveError={save.error?.message ?? null}
          onChange={(next) => go(next)}
          onSave={(name, done) => save.mutate({ name, filters }, { onSuccess: done })}
          onForget={(id) => forget.mutate(id)}
        />
        {feed.isError ? (
          <p role="alert" className="text-sm text-danger">
            Impossible de charger la galerie : {feed.error.message}{" "}
            <Button variant="outline" size="sm" onClick={() => void feed.refetch()}>
              Réessayer
            </Button>
          </p>
        ) : feed.isPending ? (
          <div
            aria-busy="true"
            aria-label="Chargement de la galerie"
            className="grid grid-cols-[repeat(auto-fill,minmax(12rem,1fr))] gap-3"
          >
            {Array.from({ length: 12 }, (_, i) => (
              <div key={i} className="aspect-square animate-pulse rounded-chip bg-raised" />
            ))}
          </div>
        ) : items.length > 0 ? (
          <GalleryGrid
            {...grid}
            items={items}
            label="Toutes les créations"
            hasMore={feed.hasNextPage}
            loadingMore={feed.isFetchingNextPage}
            onLoadMore={() => void feed.fetchNextPage()}
            status={`${total} création${total > 1 ? "s" : ""} · Cliquez pour choisir, double clic pour agrandir`}
          />
        ) : isGalleryFiltered(filters) ? (
          <Notice>
            Rien ne correspond à ces filtres.
            <Button variant="outline" size="sm" onClick={() => go(EMPTY_GALLERY)}>
              Effacer les filtres
            </Button>
          </Notice>
        ) : (
          <Notice>
            Tout ce que vous générez dans cet univers se retrouve ici.
            <Button asChild variant="outline" size="sm">
              <Link href={`/u/${universeSlug}/lab`}>Ouvrir le Creative Lab</Link>
            </Button>
          </Notice>
        )}
      </>
    );
  }

  return (
    <div className="space-y-5 p-8" data-testid="gallery-page">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <h1 className="text-2xl font-semibold">Bibliothèque</h1>
        <LibraryTabs universeSlug={universeSlug} current="gallery" />
        {like === null && (
          <div className="ml-auto">
            <SearchBox
              value={filters.q}
              onSearch={(q) => go({ ...filters, q })}
              label="Rechercher dans la galerie"
              placeholder="Mots demandés, tag…"
            />
          </div>
        )}
      </div>
      {bulk.isError && (
        <p role="alert" className="text-sm text-danger">
          {bulk.error.message}
        </p>
      )}
      {body}
    </div>
  );
}
