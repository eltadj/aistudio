"use client";

import { Plus } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type ReactNode, useCallback, useMemo } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { FIRST_STEP } from "@/lib/journey";
import { isJourneyKind } from "@/lib/journey-words";
import { EXPLORATION_KIND_LABELS } from "@/lib/lab";
import { useCreateExploration } from "@/lib/lab-queries";
import {
  DEFAULT_FILTERS,
  type LibraryFilters,
  filtersToSearch,
  isFiltered,
  parseFilters,
} from "@/lib/library";
import { useLibrary, useUniverseBySlug } from "@/lib/queries";
import { replaceUrl } from "@/lib/url";
import { CARD_WALL, EntityCard, EntityCardSkeleton } from "./entity-card";
import { LibraryFilterBar } from "./library-filters";
import { LibraryTabs } from "./library-tabs";

/** What « Nouveau » creates here. */
const CREATABLE_KINDS = ["character", "location", "prop", "outfit"] as const;

function Notice({ children }: { children: ReactNode }) {
  return (
    <div
      data-testid="library-empty"
      className="rounded-card border border-dashed border-line p-10 text-center text-sm text-ink-muted"
    >
      {children}
    </div>
  );
}

/** « Nouveau »: a kind with a guided journey opens it, another its exploration in the Lab. */
function NewEntityMenu({ universeId, slug }: { universeId?: string; slug: string }) {
  const router = useRouter();
  const create = useCreateExploration(universeId);
  return (
    <div className="flex items-center gap-2">
      {create.isError && (
        <p role="alert" className="text-xs text-danger">
          Création impossible : {create.error.message}
        </p>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button data-testid="library-new" disabled={!universeId || create.isPending}>
            <Plus aria-hidden="true" />
            Nouveau
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-60">
          {CREATABLE_KINDS.map((kind) => (
            <DropdownMenuItem
              key={kind}
              data-kind={kind}
              onSelect={() =>
                create.mutate(kind, {
                  onSuccess: (e) =>
                    router.push(
                      `/u/${slug}/lab/${e.id}${isJourneyKind(kind) ? `?step=${FIRST_STEP}` : ""}`,
                    ),
                })
              }
            >
              {EXPLORATION_KIND_LABELS[kind]}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

/**
 * `/u/[universe]/library` (docs/plan.md 17.5, S8): the universe's entities as cards, filtered
 * by kind, lifecycle, tags and text. The filters are the URL's query.
 */
export function Library({ universeSlug }: { universeSlug: string }) {
  const pathname = usePathname();
  const params = useSearchParams();
  const search = params.toString();
  const filters = useMemo(() => parseFilters(new URLSearchParams(search)), [search]);
  const setFilters = useCallback(
    (next: LibraryFilters) => {
      // A search typed just before opening a card must not bring the user back here.
      if (window.location.pathname !== pathname) return;
      replaceUrl(`${pathname}${filtersToSearch(next)}`);
    },
    [pathname],
  );

  const universe = useUniverseBySlug(universeSlug);
  const cards = useLibrary(universe.data?.id, filters);
  const pages = cards.data?.pages ?? [];
  const items = pages.flatMap((p) => p.items);
  const facets = pages[0]?.facets;

  if (universe.isSuccess && universe.data === null) {
    return <p className="p-8 text-sm text-ink-muted">Univers « {universeSlug} » introuvable.</p>;
  }

  let body: ReactNode;
  if (filters.lifecycles.length === 0) {
    body = <Notice>Choisissez ce que la bibliothèque doit montrer.</Notice>;
  } else if (cards.isError) {
    body = (
      <p role="alert" className="text-sm text-danger">
        Impossible de charger la bibliothèque : {cards.error.message}{" "}
        <Button variant="outline" size="sm" onClick={() => void cards.refetch()}>
          Réessayer
        </Button>
      </p>
    );
  } else if (cards.isPending) {
    body = (
      <div className={CARD_WALL} aria-busy="true" aria-label="Chargement des entités">
        {Array.from({ length: 8 }, (_, i) => (
          <EntityCardSkeleton key={i} />
        ))}
      </div>
    );
  } else if (items.length === 0) {
    const universeEmpty = !isFiltered(filters) && Object.keys(facets?.kinds ?? {}).length === 0;
    body = universeEmpty ? (
      <Notice>
        Rien ici pour l’instant. « Nouveau » crée un personnage, un lieu ou un accessoire à partir
        d’une description ou de croquis.
      </Notice>
    ) : (
      <Notice>
        Rien ne correspond.
        {isFiltered(filters) && (
          <>
            {" "}
            <Button
              variant="outline"
              size="sm"
              onClick={() => setFilters({ ...DEFAULT_FILTERS, kind: filters.kind })}
            >
              Effacer les filtres
            </Button>
          </>
        )}
      </Notice>
    );
  } else {
    body = (
      <>
        <ul
          className={CARD_WALL}
          aria-label="Entités"
          aria-busy={cards.isPlaceholderData || cards.isFetchingNextPage}
          data-testid="library-grid"
        >
          {items.map((entity) => (
            <li key={entity.id} className="max-w-full">
              <EntityCard entity={entity} href={`/u/${universeSlug}/library/${entity.slug}`} />
            </li>
          ))}
        </ul>
        {cards.hasNextPage && (
          <div className="flex justify-center">
            <Button
              variant="outline"
              onClick={() => void cards.fetchNextPage()}
              disabled={cards.isFetchingNextPage}
            >
              {cards.isFetchingNextPage ? "Chargement…" : "Afficher plus"}
            </Button>
          </div>
        )}
      </>
    );
  }

  return (
    <div className="space-y-6 p-8">
      <header className="flex items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
          <h1 className="text-2xl font-semibold">Bibliothèque</h1>
          <LibraryTabs universeSlug={universeSlug} current="entities" />
        </div>
        <NewEntityMenu universeId={universe.data?.id} slug={universeSlug} />
      </header>
      <LibraryFilterBar filters={filters} facets={facets} onChange={setFilters} />
      {body}
    </div>
  );
}
