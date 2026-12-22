"use client";

import { ArrowRight, Compass, MapPinPlus, PackagePlus, Plus, UserRoundPlus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { JourneyCard } from "@/components/lab/resume-journeys";
import { MediaCard } from "@/components/media/media-card";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { useInboxReferences } from "@/lib/capsule-queries";
import { initials } from "@/lib/entity";
import { FIRST_STEP, journeyPhases, phaseIndex, phaseLabel } from "@/lib/journey";
import { isJourneyKind } from "@/lib/journey-words";
import {
  EXPLORATION_KIND_LABELS,
  type Exploration,
  type Generation,
  formatDay,
  generationCount,
  outputMedia,
} from "@/lib/lab";
import { useCreateExploration, useExplorations } from "@/lib/lab-queries";
import { formatDuration, mediaRatio } from "@/lib/media";
import { useUniverses } from "@/lib/queries";
import { greeting, loglineOf } from "@/lib/start";
import { usePendingChangeSets, useRecentGenerations } from "@/lib/start-queries";
import { cn } from "@/lib/utils";

const RESUME = 4; // the last one large, then three others
const RECENT_OUTPUTS = 12;
const RECENT_HEIGHT = 168;
const NO_SUBSCRIPTION = () => () => {};

// ------------------------------------------------------------------ quick actions
/** What the home starts in one click; the first one is the main button. */
const STARTS = [
  { kind: "character", label: "Nouveau personnage", icon: UserRoundPlus, testId: "character" },
  { kind: "location", label: "Nouveau lieu", icon: MapPinPlus, testId: "location" },
  { kind: "prop", label: "Nouvel accessoire", icon: PackagePlus, testId: "prop" },
  { kind: "free", label: "Nouvelle exploration", icon: Compass, testId: "exploration" },
] as const;
export type StartKind = (typeof STARTS)[number]["kind"];

export function QuickActions({
  pending = null,
  onNew,
}: {
  /** The action on its way, its button disabled. */
  pending?: StartKind | null;
  onNew: (kind: StartKind) => void;
}) {
  return (
    <div className="flex flex-wrap gap-2" aria-label="Actions rapides" role="group">
      {STARTS.map(({ kind, label, icon: Icon, testId }, i) => (
        <Button
          key={kind}
          variant={i === 0 ? "default" : "outline"}
          onClick={() => onNew(kind)}
          disabled={pending !== null}
          data-testid={`home-new-${testId}`}
        >
          <Icon aria-hidden="true" />
          {pending === kind ? "Ouverture…" : label}
        </Button>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ to validate
export function ToValidate({
  references,
  moreReferences = false,
  changeSets,
}: {
  references: number | null;
  /** More references than counted (another page). */
  moreReferences?: boolean;
  changeSets: number | null;
}) {
  const lines = [
    {
      key: "references",
      count: references,
      more: moreReferences,
      label: (n: number) => (n > 1 ? "références à valider" : "référence à valider"),
      href: "/inbox",
    },
    {
      key: "canon",
      count: changeSets,
      more: false,
      label: (n: number) =>
        n > 1 ? "entrées au canon à approuver" : "entrée au canon à approuver",
      href: "/inbox?tab=canon",
    },
  ].filter((l) => (l.count ?? 0) > 0);
  if (references === null || changeSets === null) {
    return <p className="rounded-card bg-panel px-4 py-3 text-sm text-ink-muted">Chargement…</p>;
  }
  if (lines.length === 0) {
    return (
      <p
        className="rounded-card bg-panel px-4 py-3 text-sm text-ink-muted"
        data-testid="nothing-to-validate"
      >
        Rien n’attend votre décision.
      </p>
    );
  }
  return (
    <ul className="flex flex-col gap-3">
      {lines.map((l) => (
        <li key={l.key} data-testid={`to-validate-${l.key}`}>
          <Link
            href={l.href}
            className="flex items-center justify-between gap-2 rounded-card bg-candidate-soft px-4 py-3.5 text-sm font-medium hover:outline-1 hover:outline-candidate"
          >
            <span>
              <span className="font-medium tabular-nums">
                {l.count}
                {l.more ? "+" : ""}
              </span>{" "}
              {l.label(l.count!)}
            </span>
            <ArrowRight aria-hidden="true" className="size-4 text-candidate" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ sections
/** How far a journey is, one mark per phase (ST-21). */
function PhaseBar({ step, kind }: { step: number; kind: string }) {
  const at = phaseIndex(step, kind);
  return (
    <div className="flex gap-1" aria-hidden="true">
      {journeyPhases(kind).map((p, i) => (
        <span
          key={p.key}
          className={cn(
            "h-1.5 flex-1 rounded-full",
            i < at ? "bg-approved" : i === at ? "bg-ink" : "bg-overlay",
          )}
        />
      ))}
    </div>
  );
}

/** What was open last: its image large, where it was left, and one button to go on. */
export function ResumeHero({
  exploration,
  href,
  imageSrc,
}: {
  exploration: Exploration;
  href: string;
  /** The image's URL, when not the stored asset (the /dev/ui gallery). */
  imageSrc?: string;
}) {
  const e = exploration;
  const stored = e.concept_asset_id ?? e.cover_asset_id;
  const src = imageSrc ?? (stored ? assetContentUrl(stored) : null);
  const journey = isJourneyKind(e.kind);
  const step = e.step ?? FIRST_STEP;
  return (
    <article
      data-testid="resume-hero"
      data-exploration-id={e.id}
      className="flex min-h-80 overflow-hidden rounded-card bg-panel"
    >
      <Link
        href={href}
        tabIndex={-1}
        aria-hidden="true"
        className="relative w-2/5 min-w-44 shrink-0 bg-canvas"
      >
        {src ? (
          // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs
          <img
            src={src}
            alt=""
            data-testid="resume-image"
            draggable={false}
            className="absolute inset-0 size-full object-cover"
          />
        ) : (
          <Thumb
            alt=""
            seed={e.id}
            label={initials(e.title)}
            ratio="auto"
            rounded="rounded-none"
            className="absolute inset-0 size-full text-5xl"
          />
        )}
      </Link>
      <div className="flex min-w-0 flex-1 flex-col gap-4 p-6">
        <div className="flex flex-col gap-1">
          <p className="text-sm text-ink-muted">
            {EXPLORATION_KIND_LABELS[e.kind]} · {formatDay(e.updated_at)}
          </p>
          <h2 className="text-3xl leading-tight font-semibold text-balance">{e.title}</h2>
        </div>
        {journey ? (
          <div className="flex flex-col gap-2">
            <PhaseBar step={step} kind={e.kind} />
            <p className="text-sm" data-slot="resume-step">
              {phaseLabel(step, e.kind)}
            </p>
          </div>
        ) : (
          <p className="text-sm text-ink-muted">{generationCount(e.generations)}</p>
        )}
        <div className="mt-auto">
          <Button asChild size="lg">
            <Link href={href} data-testid="resume-continue">
              Continuer
              <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        </div>
      </div>
    </article>
  );
}

function RecentOutputs({ generations, slug }: { generations: Generation[]; slug: string }) {
  const outputs = generations
    .flatMap((g) => g.outputs.map((o) => ({ g, o })))
    .slice(0, RECENT_OUTPUTS);
  if (outputs.length === 0) {
    return (
      <p className="text-sm text-ink-muted">Les images et vidéos générées apparaîtront ici.</p>
    );
  }
  return (
    <ul className="flex flex-wrap gap-3" aria-label="Dernières images">
      {outputs.map(({ g, o }) => {
        const item = outputMedia(o, g.outputs.length);
        return (
          <li key={o.id} data-testid="recent-output" data-asset-id={o.asset.id}>
            <Link
              href={g.exploration_id ? `/u/${slug}/lab/${g.exploration_id}?output=${o.id}` : "#"}
              // The duration shown on a video is part of the name (WCAG 2.5.3, label in name).
              aria-label={
                item.kind === "image"
                  ? `Ouvrir ${item.label} dans le Lab`
                  : `Ouvrir ${item.label} dans le Lab, ${formatDuration(item.durationMs)}`
              }
              className="block rounded-chip focus-visible:outline-2"
            >
              <MediaCard
                item={item}
                width={Math.round(RECENT_HEIGHT * mediaRatio(item))}
                height={RECENT_HEIGHT}
              />
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * S1 Home (docs/plan.md 17.5, ST-21): the last project large with one button to go on, what
 * waits for a decision, the other projects, and the latest images. An empty
 * studio goes to S2 Start.
 */
export function HomeScreen() {
  const router = useRouter();
  const { universe, universeId } = useFrame();
  const universes = useUniverses();
  const [pending, setPending] = useState<StartKind | null>(null);
  const create = useCreateExploration(universeId ?? undefined);
  const explorations = useExplorations(universeId ?? undefined, { kind: null, archived: false });
  const references = useInboxReferences(universeId ?? undefined, Boolean(universeId));
  const changeSets = usePendingChangeSets(universeId);
  const recent = useRecentGenerations(universeId);
  // The visitor's clock, not the server's: « Bonjour » until hydrated.
  const hello = useSyncExternalStore(
    NO_SUBSCRIPTION,
    () => greeting(new Date()),
    () => "Bonjour",
  );

  const empty = universes.data?.length === 0;
  useEffect(() => {
    if (empty) router.replace("/welcome");
  }, [empty, router]);

  const current = universes.data?.find((u) => u.slug === universe) ?? null;
  if (universes.isPending || empty) {
    return <div className="p-8 text-sm text-ink-muted">Chargement du studio…</div>;
  }
  if (!current) {
    return (
      <div className="flex flex-col items-start gap-3 p-8">
        <h1 className="text-2xl font-semibold">Choisissez un univers</h1>
        <p className="text-sm text-ink-muted">
          Prenez-en un dans la barre du haut, ou créez-en un nouveau.
        </p>
        <Button asChild variant="outline">
          <Link href="/welcome">
            <Plus aria-hidden="true" />
            Nouvel univers
          </Link>
        </Button>
      </div>
    );
  }

  const open = (kind: StartKind) => {
    setPending(kind);
    create.mutate(kind, {
      onSuccess: (e) =>
        router.push(
          kind !== "free"
            ? `/u/${current.slug}/lab/${e.id}?step=${FIRST_STEP}`
            : `/u/${current.slug}/lab/${e.id}`,
        ),
      onError: () => setPending(null),
    });
  };
  const resume = (explorations.data?.pages ?? []).flatMap((p) => p.items).slice(0, RESUME);
  const firstPage = references.data?.pages[0];
  const [last, ...others] = resume;
  const hrefOf = (x: Exploration) => `/u/${current.slug}/lab/${x.id}`;
  return (
    <div className="mx-auto flex max-w-[88rem] flex-col gap-7 p-8" data-testid="home">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">{hello ?? "Bonjour"}. Où en étions-nous ?</h1>
          <p className="text-sm text-ink-muted" data-testid="home-universe">
            {current.name}
            {current.bible_md.trim() ? ` · ${loglineOf(current.bible_md)}` : ""}
          </p>
        </div>
        <QuickActions pending={pending} onNew={open} />
      </header>
      {create.isError && (
        <p role="alert" className="text-sm text-danger">
          {create.error.message}
        </p>
      )}
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <section aria-label="Reprendre" data-testid="home-resume" className="min-w-0">
          {last ? (
            <ResumeHero exploration={last} href={hrefOf(last)} />
          ) : (
            <div className="flex min-h-80 flex-col justify-center gap-2 rounded-card border border-dashed border-line p-8">
              <p className="text-lg font-semibold">Commencez par un personnage ou un lieu</p>
              <p className="max-w-prose text-sm text-ink-muted">
                Décrivez-le en une phrase, ou importez un croquis. Claude vous propose une fiche,
                puis des images à choisir.
              </p>
            </div>
          )}
        </section>
        <div className="flex min-w-0 flex-col gap-3">
          <section aria-label="À valider" data-testid="home-to-validate">
            <ToValidate
              references={firstPage ? firstPage.items.length : null}
              moreReferences={Boolean(firstPage?.next_cursor)}
              changeSets={changeSets.data ? changeSets.data.length : null}
            />
          </section>
          {others.length > 0 && (
            <ul className="flex flex-col gap-3" aria-label="Autres projets en cours">
              {others.map((x) => (
                <li key={x.id}>
                  <JourneyCard exploration={x} slug={current.slug} />
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      <section
        aria-label="Dernières images"
        data-testid="home-recent"
        className="flex flex-col gap-3"
      >
        <h2 className="text-base font-semibold">Dernières images</h2>
        <RecentOutputs generations={recent.data ?? []} slug={current.slug} />
      </section>
    </div>
  );
}
