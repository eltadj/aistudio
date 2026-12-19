"use client";

import { storyTimeLabel, type GoldenRecord, type StoredEvent } from "@/lib/canon";

function value(v: unknown): string {
  return typeof v === "string" ? v : JSON.stringify(v);
}

/** Identity of the entity: core attributes, each with the event that set it. */
export function GoldenRecordCard({
  record,
  history,
}: {
  record: GoldenRecord;
  history: StoredEvent[];
}) {
  const { entity, state } = record;
  const byId = new Map(history.map((e) => [e.id, e]));
  const core = Object.entries(state.core);
  return (
    <section className="space-y-3">
      <header>
        <p className="text-xs uppercase tracking-wide text-neutral-500">
          {entity.kind} · <span className="font-mono normal-case">{entity.slug}</span>
        </p>
        <h1 className="text-2xl font-semibold">{entity.name}</h1>
        {entity.description_short && (
          <p className="text-sm text-neutral-400">{entity.description_short}</p>
        )}
      </header>
      {core.length > 0 && (
        <table className="w-full text-sm" aria-label="Attributs de base">
          <tbody>
            {core.map(([attr, v]) => {
              const prov = state.provenance[`core.${attr}`];
              const event = prov ? byId.get(prov.event_id) : undefined;
              return (
                <tr key={attr} className="border-t border-neutral-800">
                  <th scope="row" className="w-40 py-1.5 text-left font-normal text-neutral-500">
                    {attr}
                  </th>
                  <td className="py-1.5">{value(v)}</td>
                  <td className="py-1.5 text-right text-xs text-neutral-500">
                    {event ? storyTimeLabel(event.at) : prov ? `#${prov.seq}` : ""}
                    {prov?.source?.kind ? ` · ${String(prov.source.kind)}` : ""}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
