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
          <section className="rounded-card border border-dashed border-line p-6 text-sm text-ink-muted">
            Aucun univers pour l&apos;instant. Lancez <code>scripts/seed_demo_universe.py</code>{" "}
            pour créer « Moon Laundromat ».
          </section>
        ) : (
          <ul className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {items.map((u) => (
              <li key={u.id} data-testid="universe-card">
                <Link
                  href={`/u/${u.slug}/library`}
                  className="block rounded-card border border-line bg-panel p-5 hover:border-line-strong"
                >
                  <h2 className="text-lg font-medium">{u.name}</h2>
                  <p className="mt-1 line-clamp-2 text-sm text-ink-muted">{u.bible_md || u.slug}</p>
                  <p className="mt-3 text-xs text-ink-muted">Bibliothèque</p>
                </Link>
              </li>
            ))}
          </ul>
        )
      }
    </QueryState>
  );
}
