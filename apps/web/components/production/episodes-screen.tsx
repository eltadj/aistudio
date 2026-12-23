"use client";

import { MapPinPlus, Plus, UserRoundPlus } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useId, useState } from "react";
import { useScreenContext } from "@/components/selection-provider";
import { Button } from "@/components/ui/button";
import type { Episodes } from "@/lib/episode";
import { useCreateEpisode, useEpisodes } from "@/lib/episode-queries";
import { FIRST_STEP } from "@/lib/journey";
import { useCreateExploration } from "@/lib/lab-queries";
import { useUniverseBySlug } from "@/lib/queries";
import { EpisodeCard } from "./episode-card";

const FIELD =
  "rounded-chip border border-line-strong bg-canvas px-3 text-sm text-ink focus-visible:border-ink-muted";
/** Lengths offered; the usual one of the universe is always among them. */
const LENGTHS = [15, 30, 45, 60, 90];
const MISSING = {
  character: {
    words: "un personnage",
    label: "Créer un personnage",
    icon: UserRoundPlus,
  },
  location: { words: "un lieu", label: "Créer un lieu", icon: MapPinPlus },
} as const;

/** « Nouvel épisode »: what happens, how long; everything else is decided along the way. */
export function NewEpisodeForm({
  number,
  targetSeconds,
  pending,
  error,
  onCreate,
  onCancel,
}: {
  number: number;
  targetSeconds: number;
  pending: boolean;
  error: string | null;
  onCreate: (body: { intent: string; target_seconds: number }) => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const [intent, setIntent] = useState("");
  const [seconds, setSeconds] = useState(targetSeconds);
  const lengths = [...new Set([...LENGTHS, targetSeconds])].sort((a, b) => a - b);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (intent.trim()) onCreate({ intent: intent.trim(), target_seconds: seconds });
  };
  return (
    <form
      onSubmit={submit}
      data-testid="new-episode"
      className="flex max-w-3xl flex-col gap-4 rounded-card bg-panel p-6"
    >
      <h2 className="text-lg font-semibold">Épisode {number}</h2>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-intent`} className="text-sm font-medium">
          Que se passe-t-il ?
        </label>
        <textarea
          id={`${id}-intent`}
          value={intent}
          autoFocus
          rows={3}
          maxLength={2000}
          placeholder="Une ou deux phrases suffisent : qui, où, et ce qui change."
          onChange={(event) => setIntent(event.target.value)}
          className={`${FIELD} py-2`}
        />
        <p className="text-xs text-ink-muted">
          Claude écrira le script avec les personnages et les lieux de votre canon. Vous le relisez
          avant toute image.
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          Durée
          <select
            value={seconds}
            onChange={(event) => setSeconds(Number(event.target.value))}
            className={`${FIELD} h-9 font-normal`}
          >
            {lengths.map((s) => (
              <option key={s} value={s}>
                {s} secondes
              </option>
            ))}
          </select>
        </label>
        <div className="ml-auto flex items-center gap-2">
          {onCancel && (
            <Button variant="ghost" onClick={onCancel}>
              Annuler
            </Button>
          )}
          <Button type="submit" disabled={pending || !intent.trim()} data-testid="create-episode">
            {pending ? "Création…" : "Créer l’épisode"}
          </Button>
        </div>
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          L’épisode n’est pas créé : {error}
        </p>
      )}
    </form>
  );
}

/** What the canon lacks before an episode can be written, and the way to it. */
export function MissingCast({
  missing,
  pending,
  error,
  onNew,
}: {
  missing: Episodes["missing"];
  pending: boolean;
  error: string | null;
  onNew: (kind: Episodes["missing"][number]) => void;
}) {
  return (
    <section
      data-testid="missing-cast"
      className="flex max-w-3xl flex-col items-start gap-4 rounded-card bg-panel p-6"
    >
      <h2 className="text-lg font-semibold">
        Il manque {missing.map((m) => MISSING[m].words).join(" et ")} au canon
      </h2>
      <p className="text-sm text-ink-muted">
        Un épisode se joue avec des personnages et des lieux entrés au canon : c’est ce qui les
        garde identiques d’un plan à l’autre.
      </p>
      <div className="flex flex-wrap gap-2">
        {missing.map((m, i) => {
          const { label, icon: Icon } = MISSING[m];
          return (
            <Button
              key={m}
              variant={i === 0 ? "default" : "outline"}
              disabled={pending}
              onClick={() => onNew(m)}
              data-testid={`missing-${m}`}
            >
              <Icon aria-hidden="true" />
              {label}
            </Button>
          );
        })}
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </section>
  );
}

/** S13: the episodes of a universe. */
export function EpisodesScreen({ universeSlug }: { universeSlug: string }) {
  const router = useRouter();
  const universe = useUniverseBySlug(universeSlug);
  const list = useEpisodes(universe.data?.id);
  const create = useCreateEpisode(universe.data?.id);
  const journey = useCreateExploration(universe.data?.id);
  // The home's « Nouvel épisode » leads here, the form open.
  const [opened, setOpened] = useState(useSearchParams().has("new"));
  useScreenContext([]);

  if (universe.isSuccess && universe.data === null) {
    return <p className="p-8 text-sm text-ink-muted">Univers « {universeSlug} » introuvable.</p>;
  }
  const error = universe.error ?? list.error;
  const data = list.data;
  const ready = data !== undefined && data.missing.length === 0;
  const first = ready && data.episodes.length === 0;
  const open = ready && (opened || first);
  const ratio = data?.aspect.replace(":", " / ");
  return (
    <div className="flex flex-col gap-6 p-8">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">Production</h1>
        {ready && !open && (
          <Button onClick={() => setOpened(true)} data-testid="open-new-episode">
            <Plus aria-hidden="true" />
            Nouvel épisode
          </Button>
        )}
      </header>
      {error && (
        <p role="alert" className="text-sm text-danger">
          Impossible de charger les épisodes : {error.message}{" "}
          <Button variant="outline" size="sm" onClick={() => void list.refetch()}>
            Réessayer
          </Button>
        </p>
      )}
      {data === undefined && !error && (
        <div aria-busy="true" aria-label="Chargement des épisodes" className="grid gap-3">
          {[0, 1].map((i) => (
            <div key={i} className="h-40 max-w-3xl animate-pulse rounded-card bg-panel" />
          ))}
        </div>
      )}
      {data && data.missing.length > 0 && (
        <MissingCast
          missing={data.missing}
          pending={journey.isPending || journey.isSuccess}
          error={journey.error?.message ?? null}
          onNew={(kind) =>
            journey.mutate(kind, {
              onSuccess: (x) => router.push(`/u/${universeSlug}/lab/${x.id}?step=${FIRST_STEP}`),
            })
          }
        />
      )}
      {open && (
        <NewEpisodeForm
          number={data.next_number}
          targetSeconds={data.target_seconds}
          pending={create.isPending || create.isSuccess}
          error={create.error?.message ?? null}
          onCancel={first ? undefined : () => setOpened(false)}
          onCreate={(body) =>
            create.mutate(body, { onSuccess: (episode) => router.push(`/e/${episode.id}`) })
          }
        />
      )}
      {data && data.episodes.length > 0 && (
        <ul
          aria-label="Épisodes"
          className="grid grid-cols-[repeat(auto-fill,minmax(22rem,1fr))] gap-3"
        >
          {data.episodes.map((e) => (
            <li key={e.id} className="*:h-full">
              <EpisodeCard episode={e} aspect={ratio} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
