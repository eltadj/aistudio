"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { type ReactNode, useMemo, useState } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";
import { initials } from "@/lib/entity";
import { useUniverses } from "@/lib/queries";
import {
  REVIEW_TABS,
  type ReviewCounts,
  type ReviewItem,
  type ReviewTab,
  currentItem,
  itemAfter,
  reviewTab,
  reviewTitle,
  waitingCount,
} from "@/lib/review";
import { useLeaveQueue, useReviewCounts, useReviewQueue } from "@/lib/review-queries";
import { replaceUrl } from "@/lib/url";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";
import { CanonReviewConnected } from "./canon-review";
import type { Walk } from "./decision";
import { GateReviewConnected } from "./gate-review";
import { PublicationReviewConnected } from "./publication-review";
import { ReferenceReviewConnected } from "./reference-review";
import type { Position } from "./review-parts";
import { StopReviewConnected } from "./stop-review";
import { TakeReviewConnected } from "./take-review";

const ALL = "all";

/** The kinds of decision, each with how many wait. */
export function ReviewTabs({
  current,
  counts,
  hrefOf,
}: {
  current: ReviewTab;
  counts: ReviewCounts | undefined;
  hrefOf: (tab: ReviewTab) => string;
}) {
  return (
    <nav aria-label="Ce qui attend" className="flex flex-wrap gap-1">
      {REVIEW_TABS.map((tab) => {
        const n = counts ? waitingCount(counts, tab.kind) : 0;
        const here = tab.key === current.key;
        return (
          <Link
            key={tab.key}
            href={hrefOf(tab)}
            data-testid="review-tab"
            data-tab={tab.key}
            aria-current={here ? "page" : undefined}
            className={cn(
              "inline-flex h-9 items-center gap-1.5 rounded-chip px-3 text-sm transition-colors",
              here
                ? "bg-overlay font-medium text-ink"
                : "text-ink-muted hover:bg-raised hover:text-ink",
            )}
          >
            {tab.label}
            {n > 0 && <span className="tabular-nums">{n}</span>}
          </Link>
        );
      })}
    </nav>
  );
}

/** What waits, side by side, under the item shown. */
export function ReviewStrip({
  items,
  current,
  more,
  srcOf = assetContentUrl,
  onPick,
}: {
  items: readonly ReviewItem[];
  current: string;
  more: boolean;
  srcOf?: (assetId: string) => string;
  onPick: (id: string) => void;
}) {
  if (items.length < 2) return null;
  return (
    <section aria-label="La file" className="flex flex-col gap-2">
      <h2 className="text-sm font-medium text-ink-muted">
        Dans la file{more ? ", et d’autres ensuite" : ""}
      </h2>
      <ul className="flex flex-wrap gap-2">
        {items.map((item) => (
          <li key={item.id}>
            <button
              type="button"
              data-testid="inbox-item"
              data-item-id={item.id}
              data-kind={item.kind}
              aria-pressed={item.id === current}
              onClick={(event) => {
                onPick(item.id);
                event.currentTarget.blur(); // the keys act on the item, not on this button
              }}
              className={cn(
                "flex w-28 flex-col gap-1 rounded-chip p-1.5 text-left hover:bg-raised",
                item.id === current && "bg-raised ring-2 ring-ink",
              )}
            >
              <Thumb
                src={item.thumbnail_asset_id ? srcOf(item.thumbnail_asset_id) : null}
                alt=""
                seed={item.id}
                ratio="4 / 3"
                label={
                  item.kind === "gate" ? String(item.episode.number) : initials(reviewTitle(item))
                }
                className="w-full object-cover"
              />
              <span className="line-clamp-2 text-xs text-ink-muted">{reviewTitle(item)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function ReviewEmpty({ tab, children }: { tab: ReviewTab; children?: ReactNode }) {
  return (
    <div
      data-testid="inbox-empty"
      className="flex flex-col items-center gap-3 rounded-card border border-dashed border-line p-10 text-center text-sm text-ink-muted"
    >
      <p>{tab.empty}</p>
      {children}
    </div>
  );
}

/**
 * S16 « À valider » (docs/plan.md 17.5 and 17.11; M7-01): everything that waits for a person in
 * one queue, what holds the studio back first, one item at a time, the keyboard for all of it.
 * The tab, the universe and the item a link names are in the URL.
 */
export function ReviewScreen() {
  const pathname = usePathname();
  const params = useSearchParams();
  const now = useNow();
  const { universe: frameUniverse } = useFrame();
  const universes = useUniverses();
  const tab = reviewTab(params.get("tab"));
  const slug = params.get("universe") ?? frameUniverse ?? ALL;
  const chosen = slug === ALL ? undefined : universes.data?.find((u) => u.slug === slug);
  const known = slug === ALL || chosen !== undefined;
  const universeId = chosen?.id ?? null;
  const linked = params.get("item");
  const [picked, setPicked] = useState<string | null>(linked);
  // The last decision, said where the eyes are: notices would pile up over the next item.
  const [said, setSaid] = useState<string | null>(null);
  const queue = useReviewQueue({ universeId, kind: tab.kind, item: linked, enabled: known });
  const counts = useReviewCounts(universeId, known);
  const leave = useLeaveQueue();
  const slugs = useMemo(
    () => new Map((universes.data ?? []).map((u) => [u.id, u.slug])),
    [universes.data],
  );

  const hrefWith = (changes: Record<string, string | null>) => {
    const query = new URLSearchParams(params.toString());
    query.delete("item");
    for (const [name, value] of Object.entries(changes)) {
      if (value === null) query.delete(name);
      else query.set(name, value);
    }
    const s = query.toString();
    return `${pathname}${s ? `?${s}` : ""}`;
  };

  const items = queue.data?.items ?? [];
  const item = currentItem(items, picked);
  const at = item ? items.indexOf(item) : -1;
  const total = counts.data
    ? Math.max(items.length, waitingCount(counts.data, tab.kind))
    : items.length;
  const next = items[at + 1];
  const previous = items[at - 1];
  const walk: Walk = {
    keyboard: true,
    onNext: next ? () => setPicked(next.id) : null,
    onPrevious: previous ? () => setPicked(previous.id) : null,
  };
  const position: Position = { at: at + 1, total };
  const done = (id: string) => (what: string) => {
    setSaid(what);
    setPicked(itemAfter(items, id));
    leave(id);
  };

  let body: ReactNode;
  if (universes.isSuccess && !known) {
    body = <p className="text-sm text-ink-muted">Univers « {slug} » introuvable.</p>;
  } else if (queue.isError) {
    body = (
      <p role="alert" className="text-sm text-danger">
        La file ne se charge pas : {queue.error.message}
      </p>
    );
  } else if (queue.isPending) {
    body = (
      <div
        role="status"
        aria-label="Chargement de la file"
        className="h-96 animate-pulse rounded-card bg-panel"
      />
    );
  } else if (!item) {
    body = (
      <ReviewEmpty tab={tab}>
        {tab.kind !== null && counts.data && waitingCount(counts.data) > 0 && (
          <Link href={hrefWith({ tab: null })} className="text-ink underline underline-offset-4">
            Voir tout ce qui attend
          </Link>
        )}
      </ReviewEmpty>
    );
  } else {
    const shared = {
      universe: slugs.get(item.universe_id),
      now,
      position,
      walk,
      onDone: done(item.id),
    };
    body = (
      <div className="flex flex-col gap-6" data-testid="review-queue" data-count={items.length}>
        {item.kind === "gate" ? (
          <GateReviewConnected key={item.id} item={item} {...shared} />
        ) : item.kind === "autopilot" ? (
          <StopReviewConnected key={item.id} item={item} {...shared} />
        ) : item.kind === "publication" ? (
          <PublicationReviewConnected key={item.id} item={item} {...shared} />
        ) : item.kind === "take" ? (
          <TakeReviewConnected key={item.id} item={item} {...shared} />
        ) : item.kind === "canon" ? (
          <CanonReviewConnected key={item.id} item={item} {...shared} />
        ) : (
          <ReferenceReviewConnected key={item.id} item={item} {...shared} />
        )}
        <ReviewStrip items={items} current={item.id} more={queue.data.more} onPick={setPicked} />
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-5 p-8">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">À valider</h1>
        <label className="flex items-center gap-2 text-sm text-ink-muted">
          Univers
          <select
            aria-label="Univers"
            value={slug}
            onChange={(event) => {
              setPicked(null);
              replaceUrl(hrefWith({ universe: event.target.value }));
              event.currentTarget.blur();
            }}
            className="h-9 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink"
          >
            <option value={ALL}>Tous</option>
            {(universes.data ?? []).map((u) => (
              <option key={u.id} value={u.slug}>
                {u.name}
              </option>
            ))}
          </select>
        </label>
      </header>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <ReviewTabs
          current={tab}
          counts={counts.data}
          hrefOf={(t) => hrefWith({ tab: t.key === "all" ? null : t.key })}
        />
        <p role="status" data-testid="review-said" className="text-sm text-approved">
          {said}
        </p>
      </div>
      <div data-testid="inbox-tab" data-tab={tab.key}>
        {body}
      </div>
    </div>
  );
}
