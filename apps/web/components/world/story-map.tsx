"use client";

import { Check } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";
import {
  cellOf,
  cellText,
  columnLabel,
  episodeHeading,
  mapGroups,
  type MapEpisode,
  type MapRow,
  openThreadsLabel,
  type StoryMap as Story,
  type StoryThread,
  threadSpan,
  threadStory,
} from "@/lib/story-map";
import { cn } from "@/lib/utils";

/** First column: it stays while the episodes scroll. */
const HEAD =
  "sticky left-0 z-10 w-60 min-w-60 max-w-60 bg-canvas py-1.5 pr-4 text-left font-normal";
const COLUMN = "w-20 min-w-20 p-0 text-center";

/** A thread's part of one column: before it opens nothing, then its line, then where it closes. */
function ThreadCell({
  thread,
  index,
  episodes,
}: {
  thread: StoryThread;
  index: number;
  episodes: readonly MapEpisode[];
}) {
  const { from, to, planned } = threadSpan(thread, episodes);
  if (index < from || index > to) return null;
  const starts = index === from;
  const ends = thread.closed !== null && index === to;
  // An episode not published yet opens or closes it: that part is only foreseen.
  const foreseen = planned.opens || (planned.closes && index === to);
  return (
    <span aria-hidden="true" className="relative block h-9">
      {!(starts && ends) && (
        <span
          className={cn(
            "absolute top-1/2 h-0 -translate-y-1/2 border-t-2",
            thread.open ? "border-series-1" : "border-line-strong",
            foreseen && "border-dashed",
            starts ? "left-1/2" : "left-0",
            ends ? "right-1/2" : "right-0",
          )}
        />
      )}
      {starts && !ends && (
        <span
          className={cn(
            "absolute top-1/2 left-1/2 size-3 -translate-1/2 rounded-full border-2 bg-canvas",
            thread.open ? "border-series-1" : "border-line-strong",
          )}
        />
      )}
      {ends && (
        <span
          className={cn(
            "absolute top-1/2 left-1/2 flex size-5 -translate-1/2 items-center justify-center rounded-full border-2",
            planned.closes
              ? "border-dashed border-series-1 bg-canvas text-ink-muted"
              : "border-line-strong bg-raised text-ink",
          )}
        >
          <Check className="size-3" />
        </span>
      )}
    </span>
  );
}

function RowCell({ row, episode }: { row: MapRow; episode: MapEpisode }) {
  const { here, changes, version } = cellOf(row, episode.number);
  const text = cellText(row, episode);
  if (!text) return null;
  return (
    <span
      data-testid="map-cell"
      data-changes={changes}
      data-version={version?.version}
      title={text}
      className="flex h-9 items-center justify-center gap-1.5"
    >
      <span className="sr-only">{text}</span>
      {(here || changes > 0) && (
        <span
          aria-hidden="true"
          className={cn(
            "rounded-full",
            changes > 0 ? "size-2.5 bg-ink" : "size-1.5 bg-ink-faint",
            !episode.published && changes > 0 && "bg-canvas ring-2 ring-ink-muted",
          )}
        />
      )}
      {version && (
        <span
          aria-hidden="true"
          className={cn(
            "rounded-chip border px-1.5 text-xs leading-5 text-canonical",
            version.planned ? "border-dashed border-canonical/60" : "border-canonical/60",
          )}
        >
          v{version.version}
        </span>
      )}
    </span>
  );
}

function Group({ label, span, children }: { label: string; span: number; children: ReactNode }) {
  return (
    <tbody className="before:block before:h-4">
      <tr>
        <th scope="rowgroup" className={cn(HEAD, "pb-1 text-xs font-semibold text-ink-muted")}>
          {label}
        </th>
        <td colSpan={span} />
      </tr>
      {children}
    </tbody>
  );
}

/**
 * The map of the story (S12, M7-04), episode after episode: the threads and how long they stay
 * open, who is there, what changes for them, and from when each version of their references is in
 * force. A column opens its episode below.
 */
export function StoryMap({
  story,
  slug,
  selected,
  onSelect,
}: {
  story: Story;
  slug: string;
  selected: number | null;
  onSelect: (episode: number) => void;
}) {
  const [closedShown, setClosedShown] = useState(false);
  const { episodes } = story;
  const scroller = useRef<HTMLDivElement>(null);
  // The episode read below is on screen, even in a long season.
  useLayoutEffect(() => {
    const box = scroller.current;
    const column = box?.querySelector<HTMLElement>('th[data-selected="true"]');
    if (!box || !column) return;
    const left = column.offsetLeft - (box.clientWidth - column.offsetWidth) / 2;
    if (column.offsetLeft + column.offsetWidth > box.scrollLeft + box.clientWidth || left < 0)
      box.scrollLeft = left;
  }, [selected]);
  const open = story.threads.filter((t) => t.open);
  const closed = story.threads.filter((t) => !t.open);
  const threads = closedShown ? story.threads : open;
  const column = (e: MapEpisode) =>
    cn(COLUMN, "border-l border-line/60", e.number === selected && "bg-panel");
  return (
    <div className="flex flex-col gap-3">
      <div ref={scroller} className="overflow-x-auto pb-2">
        <table data-testid="story-map" className="border-separate border-spacing-0 text-sm">
          <caption className="sr-only">
            L’histoire, épisode par épisode : fils, personnages, lieux et accessoires
          </caption>
          <thead>
            <tr>
              <td className={HEAD} />
              {episodes.map((e) => (
                <th
                  key={e.number}
                  scope="col"
                  data-selected={e.number === selected}
                  className={cn(column(e), "font-normal")}
                >
                  <button
                    type="button"
                    data-testid="map-episode"
                    data-episode={e.number}
                    aria-pressed={e.number === selected}
                    title={episodeHeading(e)}
                    onClick={() => onSelect(e.number)}
                    className={cn(
                      "flex h-12 w-full flex-col items-center justify-center rounded-t-chip text-sm hover:bg-raised",
                      e.number === selected ? "font-semibold text-ink" : "text-ink-muted",
                    )}
                  >
                    {columnLabel(e)}
                    {!e.published && (
                      <span className="text-xs font-normal text-ink-muted">en cours</span>
                    )}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          {story.threads.length > 0 && (
            <Group label={openThreadsLabel(story.threads)} span={episodes.length}>
              {threads.map((t) => (
                <tr key={t.thread_id} data-testid="story-thread" data-open={t.open}>
                  <th scope="row" className={HEAD}>
                    <span className={cn("block", !t.open && "text-ink-muted")}>{t.setup}</span>
                    <span className="block text-xs text-ink-muted">
                      {t.payoff && !t.open ? t.payoff : threadStory(t)}
                    </span>
                  </th>
                  {episodes.map((e, i) => (
                    <td key={e.number} className={column(e)}>
                      <ThreadCell thread={t} index={i} episodes={episodes} />
                    </td>
                  ))}
                </tr>
              ))}
              {closed.length > 0 && (
                <tr>
                  <th scope="row" className={HEAD}>
                    <button
                      type="button"
                      data-testid="closed-threads"
                      aria-expanded={closedShown}
                      onClick={() => setClosedShown((v) => !v)}
                      className="text-xs text-ink-muted underline-offset-4 hover:text-ink hover:underline"
                    >
                      {closedShown ? "Masquer" : "Voir"} les fils résolus ({closed.length})
                    </button>
                  </th>
                  {episodes.map((e) => (
                    <td key={e.number} className={column(e)} />
                  ))}
                </tr>
              )}
            </Group>
          )}
          {mapGroups(story.rows).map((group) => (
            <Group key={group.label} label={group.label} span={episodes.length}>
              {group.rows.map((row) => (
                <tr key={row.entity.id} data-testid="map-row" data-entity={row.entity.slug}>
                  <th scope="row" className={HEAD}>
                    <Link
                      href={`/u/${slug}/library/${row.entity.slug}`}
                      className="flex items-center gap-2.5 hover:underline"
                    >
                      <Thumb
                        src={
                          row.entity.thumbnail_asset_id
                            ? assetContentUrl(row.entity.thumbnail_asset_id)
                            : null
                        }
                        alt=""
                        label={row.entity.name.slice(0, 1)}
                        seed={row.entity.slug}
                        className="size-7 shrink-0 text-base"
                      />
                      <span className="truncate">{row.entity.name}</span>
                    </Link>
                  </th>
                  {episodes.map((e) => (
                    <td key={e.number} className={column(e)}>
                      <RowCell row={row} episode={e} />
                    </td>
                  ))}
                </tr>
              ))}
            </Group>
          ))}
        </table>
      </div>
      <ul aria-hidden="true" className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink-muted">
        <li className="flex items-center gap-1.5">
          <span className="size-1.5 rounded-full bg-ink-faint" /> présent
        </li>
        <li className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-full bg-ink" /> quelque chose change
        </li>
        <li className="flex items-center gap-1.5">
          <span className="rounded-chip border border-canonical/60 px-1 text-canonical">v2</span>
          nouvelle version de ses références
        </li>
        {episodes.some((e) => !e.published) && (
          <li className="flex items-center gap-1.5">
            <span className="w-5 border-t-2 border-dashed border-ink-muted" /> prévu, dans un
            épisode en cours
          </li>
        )}
      </ul>
    </div>
  );
}
