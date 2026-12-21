"use client";

import { ArrowRight, Clapperboard, Compass, MapPinPlus, Plus, UserRoundPlus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { JourneyCard } from "@/components/lab/resume-journeys";
import { ExplorationCard } from "@/components/lab/exploration-card";
import { MediaCard } from "@/components/media/media-card";
import { Button } from "@/components/ui/button";
import { useInboxReferences } from "@/lib/capsule-queries";
import { formatUsd, formatUsdShort } from "@/lib/format";
import { capLevel } from "@/lib/frame";
import { formatDuration } from "@/lib/media";
import { FIRST_STEP, isJourneyKind } from "@/lib/journey";
import { type Exploration, type Generation, outputMedia } from "@/lib/lab";
import { useCreateExploration, useExplorations } from "@/lib/lab-queries";
import { useBudget, useUniverses } from "@/lib/queries";
import { greeting, loglineOf } from "@/lib/start";
import { usePendingChangeSets, useRecentGenerations } from "@/lib/start-queries";
import { cn } from "@/lib/utils";

const RESUME = 6; // explorations under « Reprendre »
const RECENT_OUTPUTS = 12;
const NO_SUBSCRIPTION = () => () => {};

// ------------------------------------------------------------------ quick actions
export function QuickActions({
  pending = null,
  onNewCharacter,
  onNewLocation,
  onNewExploration,
}: {
  /** The action on its way, its button disabled. */
  pending?: "character" | "location" | "free" | null;
  onNewCharacter: () => void;
  onNewLocation: () => void;
  onNewExploration: () => void;
}) {
  return (
    <div className="flex flex-wrap gap-2" aria-label="Actions rapides" role="group">
      <Button onClick={onNewCharacter} disabled={pending !== null} data-testid="home-new-character">
        <UserRoundPlus aria-hidden="true" />
        {pending === "character" ? "Ouverture…" : "Nouveau personnage"}
      </Button>
      <Button
        variant="outline"
        onClick={onNewLocation}
        disabled={pending !== null}
        data-testid="home-new-location"
      >
        <MapPinPlus aria-hidden="true" />
        {pending === "location" ? "Ouverture…" : "Nouveau lieu"}
      </Button>
      <Button
        variant="outline"
        onClick={onNewExploration}
        disabled={pending !== null}
        data-testid="home-new-exploration"
      >
        <Compass aria-hidden="true" />
        {pending === "free" ? "Ouverture…" : "Nouvelle exploration"}
      </Button>
      <Button
        variant="outline"
        disabled
        title="Le studio de production arrive avec le compilateur d’épisodes (M4)."
        data-testid="home-new-episode"
      >
        <Clapperboard aria-hidden="true" />
        Nouvel épisode
      </Button>
    </div>
  );
}

// ------------------------------------------------------------------ budget
interface Cap {
  cap_usd: number;
  spent_usd: number;
  reserved_usd: number;
  remaining_usd: number;
}

const BAR = { ok: "bg-approved", warn: "bg-cost", full: "bg-danger" } as const;

function CapBar({ label, cap }: { label: string; cap: Cap }) {
  const used = cap.spent_usd + cap.reserved_usd;
  const level = capLevel(used, cap.cap_usd);
  const ratio = cap.cap_usd > 0 ? Math.min(1, used / cap.cap_usd) : 1;
  return (
    <div className="flex flex-col gap-1" data-testid="budget-bar" data-level={level}>
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span>{label}</span>
        <span className="text-ink-muted tabular-nums">
          {formatUsd(used)} / {formatUsdShort(cap.cap_usd)}
        </span>
      </div>
      <div
        role="meter"
        aria-label={`${label} : ${formatUsd(used)} sur ${formatUsdShort(cap.cap_usd)}`}
        aria-valuemin={0}
        aria-valuemax={cap.cap_usd}
        aria-valuenow={used}
        className="h-1.5 overflow-hidden rounded-full bg-overlay"
      >
        <div
          className={cn("h-full rounded-full", BAR[level])}
          style={{ width: `${ratio * 100}%` }}
        />
      </div>
    </div>
  );
}

export function BudgetBars({ lab, daily }: { lab: Cap; daily: Cap }) {
  return (
    <div className="flex flex-col gap-3">
      <CapBar label="Creative Lab" cap={lab} />
      <CapBar label="Toutes dépenses du jour" cap={daily} />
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
    return <p className="text-sm text-ink-muted">Chargement…</p>;
  }
  if (lines.length === 0) {
    return (
      <p className="text-sm text-ink-muted" data-testid="nothing-to-validate">
        Rien n’attend votre décision.
      </p>
    );
  }
  return (
    <ul className="flex flex-col gap-1">
      {lines.map((l) => (
        <li key={l.key} data-testid={`to-validate-${l.key}`}>
          <Link
            href={l.href}
            className="flex items-center justify-between gap-2 rounded-chip px-2 py-1.5 text-sm hover:bg-raised"
          >
            <span>
              <span className="font-medium tabular-nums">
                {l.count}
                {l.more ? "+" : ""}
              </span>{" "}
              {l.label(l.count!)}
            </span>
            <ArrowRight aria-hidden="true" className="size-4 text-ink-muted" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ sections
function Panel({
  title,
  children,
  className,
  testId,
}: {
  title: string;
  children: React.ReactNode;
  className?: string;
  testId?: string;
}) {
  return (
    <section
      aria-label={title}
      data-testid={testId}
      className={cn("flex flex-col gap-3 rounded-card border border-line bg-panel p-4", className)}
    >
      <h2 className="text-sm font-medium text-ink-muted">{title}</h2>
      {children}
    </section>
  );
}

function Resume({ items, slug }: { items: Exploration[]; slug: string }) {
  if (items.length === 0) {
    return (
      <p className="text-sm text-ink-muted">
        Aucune exploration pour l’instant : commencez par un personnage.
      </p>
    );
  }
  return (
    <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {items.map((e) => (
        <li key={e.id}>
          {isJourneyKind(e.kind) ? (
            <JourneyCard exploration={e} slug={slug} />
          ) : (
            <ExplorationCard exploration={e} href={`/u/${slug}/lab/${e.id}`} className="max-h-60" />
          )}
        </li>
      ))}
    </ul>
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
    <ul className="flex flex-wrap items-end gap-2" aria-label="Générations récentes">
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
              <MediaCard item={item} width={140} height={120} />
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * S1 Home (docs/plan.md 17.5 and 17.6): quick actions for the current universe, what to
 * resume, what waits for a decision, today's budget and the latest generations. An empty
 * studio goes to S2 Start.
 */
export function HomeScreen() {
  const router = useRouter();
  const { universe, universeId } = useFrame();
  const universes = useUniverses();
  const budget = useBudget();
  const [pending, setPending] = useState<"character" | "location" | "free" | null>(null);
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

  const open = (kind: "character" | "location" | "free") => {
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
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6 p-8" data-testid="home">
      <header className="flex flex-col gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{hello ?? "Bonjour"}. Où en étions-nous ?</h1>
          <p className="text-sm text-ink-muted" data-testid="home-universe">
            {current.name}
            {current.bible_md.trim() ? ` · ${loglineOf(current.bible_md)}` : ""}
          </p>
        </div>
        <QuickActions
          pending={pending}
          onNewCharacter={() => open("character")}
          onNewLocation={() => open("location")}
          onNewExploration={() => open("free")}
        />
        {create.isError && (
          <p role="alert" className="text-sm text-danger">
            {create.error.message}
          </p>
        )}
      </header>
      <Panel title="Reprendre" testId="home-resume">
        <Resume items={resume} slug={current.slug} />
      </Panel>
      <div className="grid gap-6 md:grid-cols-2">
        <Panel title="À valider" testId="home-to-validate">
          <ToValidate
            references={firstPage ? firstPage.items.length : null}
            moreReferences={Boolean(firstPage?.next_cursor)}
            changeSets={changeSets.data ? changeSets.data.length : null}
          />
        </Panel>
        <Panel title="Budget du jour" testId="home-budget">
          {budget.data ? (
            <BudgetBars lab={budget.data.lab} daily={budget.data.daily} />
          ) : (
            <p className="text-sm text-ink-muted">Chargement du budget…</p>
          )}
        </Panel>
      </div>
      <Panel title="Générations récentes" testId="home-recent">
        <RecentOutputs generations={recent.data ?? []} slug={current.slug} />
      </Panel>
    </div>
  );
}
