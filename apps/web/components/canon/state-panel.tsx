"use client";

import { conditionLabel, stateRows, type EntityState, type Names } from "@/lib/canon";

/** The entity as the ledger projects it at the end of an episode. */
export function StatePanel({
  state,
  episode,
  names,
  stale,
}: {
  state: EntityState;
  episode: number;
  names: Names;
  stale: boolean;
}) {
  const rows = stateRows(state, names);
  const conditions = state.conditions.filter((c) => c.visible);
  return (
    <section
      data-testid="entity-state"
      aria-busy={stale}
      className={`rounded-xl border border-neutral-800 p-4 transition-opacity ${stale ? "opacity-60" : ""}`}
    >
      <h2 className="mb-3 text-sm font-medium text-neutral-300">
        État à la fin de l&apos;épisode {episode}
      </h2>
      {!state.exists ? (
        <p className="text-sm text-neutral-500">
          N&apos;existe pas encore à ce moment de l&apos;histoire.
        </p>
      ) : (
        <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-2 text-sm">
          {rows.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-neutral-500">{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
          <dt className="text-neutral-500">Conditions</dt>
          <dd data-testid="entity-conditions">
            {conditions.length === 0 ? (
              <span className="text-neutral-500">Aucune condition</span>
            ) : (
              <ul className="flex flex-wrap gap-2">
                {conditions.map((c) => (
                  <li
                    key={`${c.condition}.${c.body_part}.${c.side}`}
                    className="rounded bg-amber-900/40 px-2 py-0.5 text-amber-200"
                  >
                    {conditionLabel(c)}
                  </li>
                ))}
              </ul>
            )}
          </dd>
        </dl>
      )}
    </section>
  );
}
