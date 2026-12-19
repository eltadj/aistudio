"use client";

import { Archive, Plus } from "lucide-react";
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
import {
  EXPLORATION_KINDS,
  EXPLORATION_KIND_LABELS,
  type ExplorationFilters,
  type ExplorationKind,
  NEW_EXPLORATION_LABELS,
  explorationFiltersToSearch,
  parseExplorationFilters,
} from "@/lib/lab";
import { useCreateExploration, useExplorations } from "@/lib/lab-queries";
import { useUniverseBySlug } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { ExplorationCard, ExplorationCardSkeleton } from "./exploration-card";

const GRID = "grid grid-cols-[repeat(auto-fill,minmax(13rem,1fr))] gap-4";

function Notice({ children }: { children: ReactNode }) {
  return (
    <div
      data-testid="explorations-empty"
      className="rounded-card border border-dashed border-line p-10 text-center text-sm text-ink-muted"
    >
      {children}
    </div>
  );
}

function FilterTab({
  pressed,
  onClick,
  children,
  value,
}: {
  pressed: boolean;
  onClick: () => void;
  children: ReactNode;
  value: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      data-value={value}
      onClick={onClick}
      className={cn(
        "inline-flex h-8 items-center gap-1.5 rounded-chip border px-2.5 text-sm transition-colors",
        pressed
          ? "border-line-strong bg-overlay text-ink"
          : "border-transparent text-ink-muted hover:bg-raised hover:text-ink",
      )}
    >
      {children}
    </button>
  );
}

/** "+ Nouveau…": creates the exploration (and the draft of a new character, location, prop
 * or outfit), then opens it. */
function NewExplorationMenu({
  universeId,
  universeSlug,
}: {
  universeId?: string;
  universeSlug: string;
}) {
  const router = useRouter();
  const create = useCreateExploration(universeId);
  const start = (kind: ExplorationKind) =>
    create.mutate(kind, {
      onSuccess: (exploration) => router.push(`/u/${universeSlug}/lab/${exploration.id}`),
    });
  return (
    <div className="flex items-center gap-2">
      {create.isError && (
        <p role="alert" className="text-xs text-danger">
          Création impossible : {create.error.message}
        </p>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="outline"
            data-testid="lab-new"
            disabled={!universeId || create.isPending}
          >
            <Plus aria-hidden="true" />
            Nouveau…
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-60">
          <DropdownMenuLabel className="font-normal text-ink-muted">
            Tout ce qui naît ici reste un brouillon.
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          {EXPLORATION_KINDS.map((kind) => (
            <DropdownMenuItem key={kind} onSelect={() => start(kind)} data-kind={kind}>
              {NEW_EXPLORATION_LABELS[kind]}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

/**
 * `/u/[universe]/lab` (docs/plan.md 17.5, S3): the explorations, most recently worked on
 * first, filtered by kind and by state. The filters are the URL's query.
 */
export function Explorations({ universeSlug }: { universeSlug: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const search = params.toString();
  const filters = useMemo(() => parseExplorationFilters(new URLSearchParams(search)), [search]);
  const setFilters = useCallback(
    (next: ExplorationFilters) =>
      router.replace(`${pathname}${explorationFiltersToSearch(next)}`, { scroll: false }),
    [router, pathname],
  );

  const universe = useUniverseBySlug(universeSlug);
  const universeId = universe.data?.id;
  const list = useExplorations(universeId, filters);
  const items = (list.data?.pages ?? []).flatMap((p) => p.items);

  if (universe.isSuccess && universe.data === null) {
    return <p className="p-8 text-sm text-ink-muted">Univers « {universeSlug} » introuvable.</p>;
  }

  let body: ReactNode;
  if (list.isError) {
    body = (
      <p role="alert" className="text-sm text-danger">
        Impossible de charger les explorations : {list.error.message}{" "}
        <Button variant="outline" size="sm" onClick={() => void list.refetch()}>
          Réessayer
        </Button>
      </p>
    );
  } else if (list.isPending) {
    body = (
      <div className={GRID} aria-busy="true" aria-label="Chargement des explorations">
        {Array.from({ length: 6 }, (_, i) => (
          <ExplorationCardSkeleton key={i} />
        ))}
      </div>
    );
  } else if (items.length === 0) {
    body = (
      <Notice>
        {filters.archived
          ? "Aucune exploration archivée."
          : filters.kind
            ? `Aucune exploration « ${EXPLORATION_KIND_LABELS[filters.kind]} » pour l’instant.`
            : "Aucune exploration pour l’instant. « Nouveau… » en commence une : un personnage, un lieu, une scène, ou une idée libre."}
      </Notice>
    );
  } else {
    body = (
      <>
        <ul
          className={GRID}
          aria-label="Explorations"
          aria-busy={list.isPlaceholderData || list.isFetchingNextPage}
          data-testid="explorations-grid"
        >
          {items.map((exploration) => (
            <li key={exploration.id}>
              <ExplorationCard
                exploration={exploration}
                href={`/u/${universeSlug}/lab/${exploration.id}`}
              />
            </li>
          ))}
        </ul>
        {list.hasNextPage && (
          <div className="flex justify-center">
            <Button
              variant="outline"
              onClick={() => void list.fetchNextPage()}
              disabled={list.isFetchingNextPage}
            >
              {list.isFetchingNextPage ? "Chargement…" : "Afficher la suite"}
            </Button>
          </div>
        )}
      </>
    );
  }

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-5 p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Creative Lab</h1>
          <p className="text-sm text-ink-muted">
            Explorations libres : rien n’entre au canon sans votre décision.
          </p>
        </div>
        <NewExplorationMenu universeId={universeId} universeSlug={universeSlug} />
      </header>
      <nav aria-label="Filtres des explorations" className="flex flex-wrap items-center gap-1">
        <FilterTab
          value="all"
          pressed={filters.kind === null}
          onClick={() => setFilters({ ...filters, kind: null })}
        >
          Toutes
        </FilterTab>
        {EXPLORATION_KINDS.map((kind) => (
          <FilterTab
            key={kind}
            value={kind}
            pressed={filters.kind === kind}
            onClick={() => setFilters({ ...filters, kind: filters.kind === kind ? null : kind })}
          >
            {EXPLORATION_KIND_LABELS[kind]}
          </FilterTab>
        ))}
        <span className="mx-1 h-5 w-px bg-line" aria-hidden="true" />
        <FilterTab
          value="archived"
          pressed={filters.archived}
          onClick={() => setFilters({ ...filters, archived: !filters.archived })}
        >
          <Archive aria-hidden="true" className="size-3.5" />
          Archivées
        </FilterTab>
      </nav>
      {body}
    </div>
  );
}
