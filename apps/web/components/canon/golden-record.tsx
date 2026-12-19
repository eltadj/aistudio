"use client";

import { storyTimeLabel, type GoldenRecord, type StoredEvent } from "@/lib/canon";

function value(v: unknown): string {
  return typeof v === "string" ? v : JSON.stringify(v);
}

/** Core attributes of the entity, each with the event that set it (where and how). */
export function CoreAttributes({
  record,
  history,
}: {
  record: GoldenRecord;
  history: StoredEvent[];
}) {
  const { state } = record;
  const byId = new Map(history.map((e) => [e.id, e]));
  const core = Object.entries(state.core);
  if (core.length === 0) {
    return <p className="text-sm text-ink-muted">Aucun attribut de base.</p>;
  }
  return (
    <table className="w-full text-sm" aria-label="Attributs de base">
      <tbody>
        {core.map(([attr, v]) => {
          const prov = state.provenance[`core.${attr}`];
          const event = prov ? byId.get(prov.event_id) : undefined;
          return (
            <tr key={attr} className="border-t border-line">
              <th scope="row" className="w-40 py-1.5 text-left font-normal text-ink-muted">
                {attr}
              </th>
              <td className="py-1.5">{value(v)}</td>
              <td className="py-1.5 text-right text-xs text-ink-muted">
                {event ? storyTimeLabel(event.at) : prov ? `#${prov.seq}` : ""}
                {prov?.source?.kind ? ` · ${String(prov.source.kind)}` : ""}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
