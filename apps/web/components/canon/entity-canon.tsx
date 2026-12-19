"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { episodeRange, episodeStops, type Names } from "@/lib/canon";
import {
  useCapsule,
  useEntities,
  useEntityHistory,
  useEntityState,
  useGoldenRecord,
  useUniverseBySlug,
} from "@/lib/queries";
import { CapsuleGrid } from "@/components/canon/capsule-grid";
import { GoldenRecordCard } from "@/components/canon/golden-record";
import { HistoryList } from "@/components/canon/history-list";
import { QueryState } from "@/components/canon/query-state";
import { StatePanel } from "@/components/canon/state-panel";
import { WorldTimeScrubber } from "@/components/canon/world-time-scrubber";

/** `/u/[universe]/library/[entity]`: golden record, state at a story time, capsule, history. */
export function EntityCanon({
  universeSlug,
  entitySlug,
}: {
  universeSlug: string;
  entitySlug: string;
}) {
  const universe = useUniverseBySlug(universeSlug);
  const entities = useEntities(universe.data?.id);
  const entity = entities.data?.find((e) => e.slug === entitySlug);
  const names: Names = useMemo(
    () => new Map((entities.data ?? []).map((e) => [e.id, e.name])),
    [entities.data],
  );

  const record = useGoldenRecord(entity?.id);
  const history = useEntityHistory(entity?.id);
  const capsule = useCapsule(entity?.id);
  const range = episodeRange(history.data ?? []);
  const stops = episodeStops(history.data ?? []);
  const [chosen, setChosen] = useState<number | null>(null);
  const episode = chosen ?? range[1];
  const state = useEntityState(entity?.id, history.isSuccess ? episode : undefined);

  if (universe.isSuccess && universe.data === null) {
    return <p className="p-8 text-sm text-neutral-400">Univers « {universeSlug} » introuvable.</p>;
  }
  if (entities.isSuccess && !entity) {
    return <p className="p-8 text-sm text-neutral-400">Entité « {entitySlug} » introuvable.</p>;
  }
  return (
    <div className="space-y-8 p-8">
      <nav aria-label="Fil d'Ariane" className="text-xs text-neutral-500">
        <Link href={`/u/${universeSlug}/library`} className="hover:underline">
          {universe.data?.name ?? universeSlug} · Bibliothèque
        </Link>
      </nav>
      <QueryState query={record} label="données de l'entité">
        {(data) => <GoldenRecordCard record={data} history={history.data ?? []} />}
      </QueryState>

      <section className="space-y-3" aria-label="Temps d'histoire">
        <WorldTimeScrubber range={range} stops={stops} value={episode} onChange={setChosen} />
        <QueryState query={state} label="états">
          {(data) => (
            <StatePanel
              state={data}
              episode={episode}
              names={names}
              stale={state.isPlaceholderData}
            />
          )}
        </QueryState>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-medium">Capsule</h2>
        <QueryState query={capsule} label="références">
          {(items) => <CapsuleGrid items={items} />}
        </QueryState>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-medium">Historique</h2>
        <QueryState query={history} label="événements">
          {(events) => <HistoryList events={events} names={names} />}
        </QueryState>
      </section>
    </div>
  );
}
