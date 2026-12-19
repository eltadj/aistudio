"use client";

import { Plus } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type ReactNode, useCallback, useMemo } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ENTITY_KIND_LABELS } from "@/lib/entity";
import {
  DEFAULT_FILTERS,
  type LibraryFilters,
  MAIN_KINDS,
  filtersToSearch,
  isFiltered,
  parseFilters,
} from "@/lib/library";
import { useLibrary, useUniverseBySlug } from "@/lib/queries";
import { EntityCard, EntityCardSkeleton } from "./entity-card";
import { LibraryFilterBar } from "./library-filters";

const GRID = "grid grid-cols-[repeat(auto-fill,minmax(10.5rem,1fr))] gap-4";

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

/** "+ Nouveau…": the guided creation arrives with the Creative Lab (L1); until then it says so. */
function NewEntityMenu() {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" data-testid="library-new">
          <Plus aria-hidden="true" />
          Nouveau…
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60">
        <DropdownMenuLabel className="font-normal text-ink-muted">
          Le parcours guidé arrive avec le Creative Lab.
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {MAIN_KINDS.map((kind) => (
          <DropdownMenuItem key={kind} disabled>
            {ENTITY_KIND_LABELS[kind]}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/**
 * `/u/[universe]/library` (docs/plan.md 17.5, S8): the universe's entities as cards, filtered
 * by kind, lifecycle, tags and text. The filters are the URL's query.
 */
export function Library({ universeSlug }: { universeSlug: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const search = params.toString();
  const filters = useMemo(() => parseFilters(new URLSearchParams(search)), [search]);
  const setFilters = useCallback(
    (next: LibraryFilters) => {
      // A search typed just before opening a card must not bring the user back here.
      if (window.location.pathname !== pathname) return;
      router.replace(`${pathname}${filtersToSearch(next)}`, { scroll: false });
    },
    [router, pathname],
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
    body = <Notice>Choisissez au moins un cycle de vie.</Notice>;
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
      <div className={GRID} aria-busy="true" aria-label="Chargement des entités">
        {Array.from({ length: 8 }, (_, i) => (
          <EntityCardSkeleton key={i} />
        ))}
      </div>
    );
  } else if (items.length === 0) {
    const universeEmpty = !isFiltered(filters) && Object.keys(facets?.kinds ?? {}).length === 0;
    body = universeEmpty ? (
      <Notice>
        Cet univers n’a pas encore d’entité. Elles naîtront dans le Creative Lab, à partir d’une
        description ou de croquis.
      </Notice>
    ) : (
      <Notice>
        Aucune entité ne correspond.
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
          className={GRID}
          aria-label="Entités"
          aria-busy={cards.isPlaceholderData || cards.isFetchingNextPage}
          data-testid="library-grid"
        >
          {items.map((entity) => (
            <li key={entity.id}>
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
      <header className="flex items-end justify-between gap-4">
        <div>
          <p className="text-xs tracking-wide text-ink-muted uppercase">
            {universe.data?.name ?? universeSlug}
          </p>
          <h1 className="text-2xl font-semibold">Bibliothèque</h1>
        </div>
        <NewEntityMenu />
      </header>
      <LibraryFilterBar filters={filters} facets={facets} onChange={setFilters} />
      {body}
    </div>
  );
}
