"use client";

import { ArrowLeft, Check, Ellipsis } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { parseBudget } from "@/lib/autopilot";
import {
  EPISODE_TABS,
  type Episode,
  type EpisodeCosts,
  type EpisodeTab,
  enoughBudget,
  isClosed,
  makes,
  tabOpen,
  workTab,
} from "@/lib/episode";
import { formatUsd, formatUsdShort } from "@/lib/format";
import { capLevel } from "@/lib/frame";
import { cn } from "@/lib/utils";

const LEVEL = { ok: "text-ink", warn: "text-cost", full: "text-danger" } as const;

/** What the episode costs in all, and the most it may; a click details and changes it. */
export function EpisodeBudget({
  episode,
  costs,
  pending,
  error,
  onBudget,
}: {
  episode: Episode;
  /** What is left to pay to finish it; undefined before its shots are known. */
  costs: EpisodeCosts | undefined;
  pending: boolean;
  error: string | null;
  onBudget: (usd: number) => void;
}) {
  const id = useId();
  const { cap_usd, spent_usd, reserved_usd } = episode.budget;
  const used = spent_usd + reserved_usd;
  const total = costs?.total_usd ?? used;
  const level = capLevel(total, cap_usd);
  const [text, setText] = useState(formatBudget(cap_usd));
  const wanted = parseBudget(text);
  const left = costs
    ? [
        { label: "Images et voix", said: makes({ ...costs, clips: 0 }), usd: costs.storyboard_usd },
        {
          label: "Clips",
          said: makes({ clips: costs.clips, images: 0, lines: 0 }),
          usd: costs.clips_usd,
        },
      ].filter((l) => l.said)
    : [];
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (wanted !== null) onBudget(wanted);
  };
  return (
    <Popover onOpenChange={(open) => open && setText(formatBudget(cap_usd))}>
      <PopoverTrigger
        data-testid="episode-budget"
        className="flex h-9 items-center gap-1.5 rounded-chip px-2.5 text-sm whitespace-nowrap tabular-nums hover:bg-raised"
      >
        <span className="text-ink-muted">{left.length ? "Prévu" : "Dépensé"}</span>
        <span data-testid="episode-total" className={cn("font-semibold", LEVEL[level])}>
          {formatUsd(total)}
        </span>
        <span className="text-ink-muted">/ {formatUsdShort(cap_usd)}</span>
      </PopoverTrigger>
      <PopoverContent aria-label="Budget de l’épisode" className="w-80">
        <dl className="flex flex-col gap-1.5 tabular-nums">
          <Amount label="Déjà dépensé" usd={spent_usd} />
          {reserved_usd > 0 && <Amount label="En cours" usd={reserved_usd} />}
          {left.map((l) => (
            <Amount key={l.label} label={`${l.label} à faire : ${l.said}`} usd={l.usd} />
          ))}
          {left.length > 0 && (
            <div className="border-t border-line pt-1.5">
              <Amount label="Estimation de l’épisode" usd={total} strong />
            </div>
          )}
        </dl>
        {!isClosed(episode) && (
          <form onSubmit={submit} className="mt-4 flex flex-col gap-1.5">
            <label htmlFor={id} className="text-sm font-medium">
              Ne jamais dépasser
            </label>
            <div className="flex items-center gap-2">
              <input
                id={id}
                value={text}
                inputMode="decimal"
                onChange={(event) => setText(event.target.value)}
                className="h-9 w-24 rounded-chip border border-line-strong bg-canvas px-2 text-right"
              />
              <span aria-hidden="true">$</span>
              <Button
                type="submit"
                variant="outline"
                disabled={pending || wanted === null || wanted === cap_usd}
              >
                Changer
              </Button>
              {total > cap_usd && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setText(formatBudget(enoughBudget(total)))}
                >
                  Il faudrait {formatUsdShort(enoughBudget(total))}
                </Button>
              )}
            </div>
            {error && (
              <p role="alert" className="text-xs text-danger">
                {error}
              </p>
            )}
          </form>
        )}
      </PopoverContent>
    </Popover>
  );
}

const formatBudget = (usd: number) => String(usd).replace(".", ",");

function Amount({ label, usd, strong = false }: { label: string; usd: number; strong?: boolean }) {
  return (
    <div className={cn("flex justify-between gap-3", strong ? "font-semibold" : "text-sm")}>
      <dt className={strong ? undefined : "text-ink-muted"}>{label}</dt>
      <dd>{formatUsd(usd)}</dd>
    </div>
  );
}

/** The tabs of an episode: a check where the work is over, closed until there is something. */
export function EpisodeTabs({
  episode,
  tab,
  onTab,
}: {
  episode: Episode;
  tab: EpisodeTab;
  onTab: (tab: EpisodeTab) => void;
}) {
  const at = EPISODE_TABS.findIndex((t) => t.key === workTab(episode));
  const finished = ["final_review", "publishing", "published"].includes(episode.status);
  return (
    <nav aria-label="Étapes de l’épisode" data-testid="episode-tabs">
      <ol className="flex flex-wrap items-center gap-1">
        {EPISODE_TABS.map((t, i) => {
          const done = i < at || (i === at && finished);
          const open = tabOpen(t.key, episode);
          return (
            <li key={t.key} className="flex items-center gap-1">
              {i > 0 && <span aria-hidden="true" className="h-px w-4 bg-line-strong" />}
              <button
                type="button"
                data-tab={t.key}
                data-state={done ? "done" : i === at ? "current" : "todo"}
                aria-current={t.key === tab ? "step" : undefined}
                disabled={!open}
                onClick={() => onTab(t.key)}
                className={cn(
                  "flex h-9 items-center gap-2 rounded-chip px-2 text-sm enabled:hover:bg-raised disabled:opacity-50",
                  t.key === tab ? "bg-raised font-semibold text-ink" : "text-ink-muted",
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "flex size-5 items-center justify-center rounded-full text-xs tabular-nums",
                    done
                      ? "bg-approved-soft text-approved"
                      : i === at
                        ? "bg-ink font-bold text-canvas"
                        : "ring-1 ring-line-strong ring-inset",
                  )}
                >
                  {done ? <Check className="size-3" strokeWidth={3} /> : i + 1}
                </span>
                {t.label}
                {done && <span className="sr-only"> (fait)</span>}
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Its name, its tabs, its budget, and what is rarely needed behind « … ». */
export function EpisodeHeader({
  episode,
  universeSlug,
  tab,
  costs,
  pending,
  error,
  onTab,
  onBudget,
  onAbandon,
}: {
  episode: Episode;
  universeSlug: string | null;
  tab: EpisodeTab;
  costs: EpisodeCosts | undefined;
  pending: boolean;
  error: string | null;
  onTab: (tab: EpisodeTab) => void;
  onBudget: (usd: number) => void;
  onAbandon: () => void;
}) {
  const [leaving, setLeaving] = useState(false);
  return (
    <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 px-6 pt-4 pb-3">
      <Button asChild variant="ghost" size="icon" aria-label="Retour aux épisodes">
        <Link href={universeSlug ? `/u/${universeSlug}/production` : "/"}>
          <ArrowLeft aria-hidden="true" />
        </Link>
      </Button>
      <h1 className="min-w-0 truncate text-xl font-semibold" data-testid="episode-title">
        <span className={cn(episode.title && "font-normal text-ink-muted")}>
          Épisode {episode.number}
        </span>
        {episode.title && ` · ${episode.title}`}
      </h1>
      <EpisodeBudget
        episode={episode}
        costs={costs}
        pending={pending}
        error={error}
        onBudget={onBudget}
      />
      {!isClosed(episode) && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" aria-label="Autres actions">
              <Ellipsis aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent>
            <DropdownMenuItem onSelect={() => setLeaving(true)} data-testid="abandon-episode">
              Abandonner l’épisode…
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {leaving && (
        <div
          role="alertdialog"
          aria-label="Abandonner l’épisode"
          className="flex items-center gap-2 rounded-chip bg-danger-soft px-2 py-1 text-sm"
        >
          Rien n’entrera au canon.
          <Button
            variant="danger"
            size="sm"
            disabled={pending}
            onClick={() => {
              setLeaving(false);
              onAbandon();
            }}
          >
            Abandonner
          </Button>
          <Button variant="ghost" size="sm" autoFocus onClick={() => setLeaving(false)}>
            Annuler
          </Button>
        </div>
      )}
      <span className="flex-1" />
      <EpisodeTabs episode={episode} tab={tab} onTab={onTab} />
    </header>
  );
}
