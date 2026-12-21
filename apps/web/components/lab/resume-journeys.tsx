"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CostChip } from "@/components/studio/cost-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { initials } from "@/lib/entity";
import { FIRST_STEP, railEntry, stepLabel } from "@/lib/journey";
import { type Exploration, formatDay } from "@/lib/lab";
import { useCreateExploration, useExplorations } from "@/lib/lab-queries";
import { useUniverses } from "@/lib/queries";

/** Journeys shown per universe on the home page. */
const SHOWN = 6;

/** A journey in progress: its concept, name, step and cost; the whole card reopens it. */
export function JourneyCard({
  exploration,
  slug,
  imageSrc,
}: {
  exploration: Exploration;
  slug: string;
  /** The image's URL, when not the stored asset (the /dev/ui gallery). */
  imageSrc?: string;
}) {
  const e = exploration;
  const step = e.step ?? FIRST_STEP;
  const stored = e.concept_asset_id ?? e.cover_asset_id;
  const image = imageSrc ?? (stored ? assetContentUrl(stored) : null);
  return (
    <Link
      href={`/u/${slug}/lab/${e.id}`}
      data-testid="resume-card"
      data-exploration-id={e.id}
      data-step={step}
      className="flex items-center gap-3 rounded-card border border-line bg-panel p-2 pr-3 hover:border-line-strong hover:bg-raised"
    >
      <Thumb
        src={image}
        alt=""
        seed={e.id}
        label={initials(e.title)}
        ratio="3 / 4"
        className="w-10 shrink-0"
      />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-sm font-medium">{e.title}</span>
        <span className="truncate text-xs text-ink-muted" data-slot="resume-step">
          {stepLabel(step)} · {railEntry(step, e.kind).label} · {formatDay(e.updated_at)}
        </span>
      </span>
      {e.generations > 0 && <CostChip usd={e.cost_usd} state="settled" />}
    </Link>
  );
}

function UniverseJourneys({ id, slug, name }: { id: string; slug: string; name: string }) {
  const router = useRouter();
  const characters = useExplorations(id, { kind: "character", archived: false });
  const places = useExplorations(id, { kind: "location", archived: false });
  const create = useCreateExploration(id);
  const items = [characters, places]
    .flatMap((q) => (q.data?.pages ?? []).flatMap((p) => p.items))
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    .slice(0, SHOWN);
  return (
    <section aria-label={`Parcours en cours : ${name}`} className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-medium">{name}</h3>
        <Button
          size="sm"
          variant="outline"
          data-testid="new-character"
          disabled={create.isPending}
          onClick={() =>
            create.mutate("character", {
              onSuccess: (e) => router.push(`/u/${slug}/lab/${e.id}?step=${FIRST_STEP}`),
            })
          }
        >
          <Plus aria-hidden="true" />
          Nouveau personnage
        </Button>
        <Button
          size="sm"
          variant="outline"
          data-testid="new-location"
          disabled={create.isPending}
          onClick={() =>
            create.mutate("location", {
              onSuccess: (e) => router.push(`/u/${slug}/lab/${e.id}?step=${FIRST_STEP}`),
            })
          }
        >
          <Plus aria-hidden="true" />
          Nouveau lieu
        </Button>
      </div>
      {create.isError && (
        <p role="alert" className="text-xs text-danger">
          {create.error.message}
        </p>
      )}
      {items.length > 0 ? (
        <ul className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
          {items.map((e) => (
            <li key={e.id}>
              <JourneyCard exploration={e} slug={slug} />
            </li>
          ))}
        </ul>
      ) : (
        characters.isSuccess &&
        places.isSuccess && (
          <p className="text-xs text-ink-muted">
            Aucun personnage ni lieu en cours dans cet univers.
          </p>
        )
      )}
    </section>
  );
}

/**
 * Home: the character journeys in progress, to pick up where they were left (« Arthur,
 * étape 7/14 », docs/plan.md 17.7), and « Nouveau personnage » for each universe.
 */
export function ResumeJourneys() {
  const universes = useUniverses();
  const list = universes.data ?? [];
  if (list.length === 0) return null;
  return (
    <section aria-label="Reprendre" data-testid="resume-journeys" className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">Reprendre</h2>
      {list.map((u) => (
        <UniverseJourneys key={u.id} id={u.id} slug={u.slug} name={u.name} />
      ))}
    </section>
  );
}
