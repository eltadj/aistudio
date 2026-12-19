"use client";

import Link from "next/link";
import { useUniverses } from "@/lib/queries";
import { QueryState } from "@/components/canon/query-state";

/** Home: one card per universe, leading to its canon. */
export function UniverseList() {
  const universes = useUniverses();
  return (
    <QueryState query={universes} label="univers">
      {(items) =>
        items.length === 0 ? (
          <section className="rounded-xl border border-dashed border-neutral-800 p-6 text-sm text-neutral-500">
            Aucun univers pour l&apos;instant. Lancez <code>scripts/seed_demo_universe.py</code>{" "}
            pour créer « Moon Laundromat ».
          </section>
        ) : (
          <ul className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {items.map((u) => (
              <li key={u.id} data-testid="universe-card">
                <Link
                  href={`/u/${u.slug}/canon`}
                  className="block rounded-xl border border-neutral-800 bg-neutral-900/50 p-5 hover:border-neutral-600"
                >
                  <h2 className="text-lg font-medium">{u.name}</h2>
                  <p className="mt-1 line-clamp-2 text-sm text-neutral-400">
                    {u.bible_md || u.slug}
                  </p>
                  <p className="mt-3 text-xs text-neutral-500">Canon →</p>
                </Link>
              </li>
            ))}
          </ul>
        )
      }
    </QueryState>
  );
}
