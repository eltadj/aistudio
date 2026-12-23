"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { Button } from "@/components/ui/button";
import { type InboxReference, referenceLabel } from "@/lib/capsule";
import { useApproveReference, useInboxReferences, useRetireReference } from "@/lib/capsule-queries";
import { isLifecycle } from "@/lib/lifecycle";
import { useUniverses } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { replaceUrl } from "@/lib/url";
import { IdentityAnalysis } from "./identity-analysis";
import { type AssetSrc, RefImage, ReviewPanel, storedSrc } from "./reference-review";

/** The candidate shown: the one picked if it still waits, else the first. */
export function inboxCurrent(
  items: readonly InboxReference[],
  picked: string | null,
): InboxReference | null {
  return items.find((r) => r.item.id === picked) ?? items[0] ?? null;
}

/**
 * S16 Validation, Références (docs/plan.md 17.5; minimal version, L1-08): every candidate
 * reference of every character, oldest first, each judged against its character's anchors;
 * the same keys as the board (A, R then 1-9, Maj A, J and K).
 */
export function InboxReferencesView({
  items,
  picked,
  onPick,
  universeSlug,
  busy,
  error,
  hasMore,
  onMore,
  srcOf = storedSrc,
  keyboard = true,
  analysis,
  onApprove,
  onAnchor,
  onReject,
}: {
  items: readonly InboxReference[];
  picked: string | null;
  onPick: (id: string) => void;
  /** The library path of an entity's universe, when known. */
  universeSlug: (universeId: string) => string | undefined;
  busy: boolean;
  error: string | null;
  hasMore: boolean;
  onMore: () => void;
  srcOf?: AssetSrc;
  keyboard?: boolean;
  /** Claude's analysis of the reference under review (ST-17). */
  analysis?: (ref: InboxReference) => ReactNode;
  onApprove: (ref: InboxReference) => void;
  onAnchor: (ref: InboxReference) => void;
  onReject: (ref: InboxReference, reason: string) => void;
}) {
  const current = inboxCurrent(items, picked);
  if (!current) {
    return (
      <p
        data-testid="inbox-empty"
        className="rounded-card border border-dashed border-line p-8 text-center text-sm text-ink-muted"
      >
        Aucune référence à valider.
      </p>
    );
  }
  const at = items.indexOf(current);
  const next = items[at + 1];
  const previous = items[at - 1];
  const slug = universeSlug(current.entity.universe_id);
  const { entity } = current;
  return (
    <div className="flex flex-col gap-4" data-testid="inbox-references" data-count={items.length}>
      <ReviewPanel
        key={current.item.id}
        item={current.item}
        anchors={current.anchors}
        identity={current.identity}
        threshold={current.threshold}
        measured={current.measured}
        analysis={analysis?.(current)}
        position={{ at: at + 1, total: items.length }}
        heading={
          <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="inbox-entity">
            {slug ? (
              <Link
                href={`/u/${slug}/library/${entity.slug}?tab=references`}
                className="font-semibold hover:underline"
              >
                {entity.name}
              </Link>
            ) : (
              <span className="font-semibold">{entity.name}</span>
            )}
            {isLifecycle(entity.lifecycle) && (
              <LifecycleBadge lifecycle={entity.lifecycle} size="mini" />
            )}
          </div>
        }
        busy={busy}
        error={error}
        keyboard={keyboard}
        srcOf={srcOf}
        onApprove={() => onApprove(current)}
        onAnchor={() => onAnchor(current)}
        onReject={(reason) => onReject(current, reason)}
        onNext={next ? () => onPick(next.item.id) : hasMore ? onMore : null}
        onPrevious={previous ? () => onPick(previous.item.id) : null}
      />
      <section aria-label="File des références">
        <h2 className="mb-2 text-xs font-medium text-ink-muted">
          File · {items.length}
          {hasMore ? "+" : ""}
        </h2>
        <ul className="flex flex-wrap gap-2">
          {items.map((r) => (
            <li key={r.item.id}>
              <button
                type="button"
                data-testid="inbox-item"
                data-item-id={r.item.id}
                aria-pressed={r.item.id === current.item.id}
                aria-label={`${r.entity.name} : ${referenceLabel(r.item)}`}
                onClick={() => onPick(r.item.id)}
                className={cn(
                  "flex flex-col items-start gap-1 rounded-chip p-0.5",
                  r.item.id === current.item.id && "ring-2 ring-ink",
                )}
              >
                <span
                  className={cn(
                    "rounded-chip border-2",
                    r.below ? "border-danger" : "border-transparent",
                  )}
                >
                  <RefImage asset={r.item.asset} alt="" height={72} srcOf={srcOf} />
                </span>
                <span className="max-w-24 truncate text-[0.6875rem] text-ink-muted">
                  {r.entity.name}
                </span>
              </button>
            </li>
          ))}
          {hasMore && (
            <li className="self-center">
              <Button variant="outline" size="sm" onClick={onMore}>
                Plus
              </Button>
            </li>
          )}
        </ul>
      </section>
    </div>
  );
}

/** The inbox's references, with their data and decisions; `?universe=` (a slug) keeps one
 * universe's candidates. */
export function InboxReferences() {
  const pathname = usePathname();
  const params = useSearchParams();
  const universes = useUniverses();
  const slug = params.get("universe");
  const filtered = slug ? universes.data?.find((u) => u.slug === slug) : undefined;
  const query = useInboxReferences(filtered?.id, Boolean(!slug || filtered));
  const approve = useApproveReference();
  const retire = useRetireReference();
  // A link may name the reference to open (`?item=`): the queue is read until it is found.
  const wanted = params.get("item");
  const [picked, setPicked] = useState<string | null>(wanted);
  const items = useMemo(() => query.data?.pages.flatMap((p) => p.items) ?? [], [query.data]);
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = query;
  const looking = wanted !== null && picked === wanted && !items.some((r) => r.item.id === wanted);
  useEffect(() => {
    if (looking && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [looking, hasNextPage, isFetchingNextPage, fetchNextPage]);
  const slugs = useMemo(
    () => new Map((universes.data ?? []).map((u) => [u.id, u.slug])),
    [universes.data],
  );

  const setUniverse = (next: string) => {
    const query = new URLSearchParams(params.toString());
    if (next) query.set("universe", next);
    else query.delete("universe");
    query.delete("item");
    const s = query.toString();
    setPicked(null);
    replaceUrl(`${pathname}${s ? `?${s}` : ""}`);
  };
  const filter = (
    <label className="flex items-center gap-2 text-xs text-ink-muted">
      Univers
      <select
        aria-label="Univers"
        value={slug ?? ""}
        onChange={(event) => setUniverse(event.target.value)}
        className="h-7 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink"
      >
        <option value="">Tous</option>
        {(universes.data ?? []).map((u) => (
          <option key={u.id} value={u.slug}>
            {u.name}
          </option>
        ))}
      </select>
    </label>
  );
  if (slug && universes.isSuccess && !filtered) {
    return (
      <div className="flex flex-col gap-4">
        {filter}
        <p className="text-sm text-ink-muted">Univers « {slug} » introuvable.</p>
      </div>
    );
  }
  if (query.isPending) {
    return (
      <div className="flex flex-col gap-4">
        {filter}
        <p className="text-sm text-ink-muted">Chargement de la file…</p>
      </div>
    );
  }
  if (query.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Impossible de charger la file : {query.error.message}
      </p>
    );
  }
  // After a decision the candidate leaves the queue: the next one takes its place.
  const after = (id: string) => () => {
    const at = items.findIndex((r) => r.item.id === id);
    setPicked(items[at + 1]?.item.id ?? items[at - 1]?.item.id ?? null);
  };
  const failure = approve.error ?? retire.error;
  return (
    <div className="flex flex-col gap-4">
      {filter}
      <InboxReferencesView
        items={items}
        picked={picked}
        onPick={setPicked}
        universeSlug={(id) => slugs.get(id)}
        busy={approve.isPending || retire.isPending}
        error={failure ? `La décision n’est pas enregistrée : ${failure.message}` : null}
        hasMore={query.hasNextPage}
        onMore={() => void query.fetchNextPage()}
        analysis={(r) => (
          <IdentityAnalysis
            entityId={r.entity.id}
            assetId={r.item.asset.id}
            disabledReason={null}
          />
        )}
        onApprove={(r) =>
          approve.mutate({ itemId: r.item.id, anchor: false }, { onSuccess: after(r.item.id) })
        }
        onAnchor={(r) =>
          approve.mutate({ itemId: r.item.id, anchor: true }, { onSuccess: after(r.item.id) })
        }
        onReject={(r, reason) =>
          retire.mutate({ itemId: r.item.id, reason }, { onSuccess: after(r.item.id) })
        }
      />
    </div>
  );
}
