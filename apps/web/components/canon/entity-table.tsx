"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { KIND_LABELS, type Entity } from "@/lib/canon";
import { useEntities, useUniverseBySlug } from "@/lib/queries";
import { QueryState } from "@/components/canon/query-state";

function group(entities: Entity[], search: string): [string, Entity[]][] {
  const needle = search.trim().toLowerCase();
  const kept = needle
    ? entities.filter(
        (e) =>
          e.name.toLowerCase().includes(needle) ||
          e.slug.includes(needle) ||
          e.description_short.toLowerCase().includes(needle),
      )
    : entities;
  const byKind = new Map<string, Entity[]>();
  for (const e of kept) byKind.set(e.kind, [...(byKind.get(e.kind) ?? []), e]);
  const order = Object.keys(KIND_LABELS);
  return [...byKind.entries()].sort(([a], [b]) => order.indexOf(a) - order.indexOf(b));
}

/** `/u/[universe]/library`: entities by kind, with a search box. */
export function EntityTable({ universeSlug }: { universeSlug: string }) {
  const universe = useUniverseBySlug(universeSlug);
  const entities = useEntities(universe.data?.id);
  const [search, setSearch] = useState("");
  const groups = useMemo(() => group(entities.data ?? [], search), [entities.data, search]);

  if (universe.isSuccess && universe.data === null) {
    return <p className="p-8 text-sm text-neutral-400">Univers « {universeSlug} » introuvable.</p>;
  }
  return (
    <div className="space-y-6 p-8">
      <header className="flex items-end justify-between gap-4">
        <div>
          <p className="text-xs uppercase tracking-wide text-neutral-500">
            {universe.data?.name ?? universeSlug}
          </p>
          <h1 className="text-2xl font-semibold">Bibliothèque</h1>
        </div>
        <input
          type="search"
          aria-label="Rechercher une entité"
          placeholder="Rechercher…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="w-64 rounded-md border border-neutral-700 bg-neutral-900 px-3 py-1.5 text-sm"
        />
      </header>
      <QueryState query={entities} label="entités">
        {() =>
          groups.length === 0 ? (
            <p className="text-sm text-neutral-500">Aucune entité.</p>
          ) : (
            <div className="space-y-6">
              {groups.map(([kind, items]) => (
                <section key={kind}>
                  <h2 className="mb-2 text-sm font-medium text-neutral-300">
                    {KIND_LABELS[kind] ?? kind}
                  </h2>
                  <table className="w-full text-sm">
                    <tbody>
                      {items.map((e) => (
                        <tr key={e.id} className="border-t border-neutral-800">
                          <td className="w-48 py-2">
                            <Link
                              href={`/u/${universeSlug}/library/${e.slug}`}
                              className="font-medium text-neutral-100 hover:underline"
                            >
                              {e.name}
                            </Link>
                          </td>
                          <td className="w-40 py-2 font-mono text-xs text-neutral-500">{e.slug}</td>
                          <td className="py-2 text-neutral-400">{e.description_short}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
              ))}
            </div>
          )
        }
      </QueryState>
    </div>
  );
}
