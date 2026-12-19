"use client";

import { describeEvent, storyTimeLabel, type Names, type StoredEvent } from "@/lib/canon";

/** Events of the entity, most recent decision first; retconned events are struck out. */
export function HistoryList({ events, names }: { events: StoredEvent[]; names: Names }) {
  if (events.length === 0) return <p className="text-sm text-ink-muted">Aucun événement.</p>;
  return (
    <ol data-testid="entity-history" className="space-y-1 text-sm">
      {events.map((e) => (
        <li
          key={e.id}
          className="grid grid-cols-[7rem_1fr_auto] gap-3 border-t border-neutral-800 py-1.5"
        >
          <span className="font-mono text-xs text-ink-muted">{storyTimeLabel(e.at)}</span>
          <span className={e.superseded_by ? "text-ink-muted line-through" : ""}>
            {describeEvent(e.event, names)}
          </span>
          <span className="font-mono text-xs text-ink-muted">#{e.seq}</span>
        </li>
      ))}
    </ol>
  );
}
