"use client";

import { Check, CircleAlert, CircleCheck, CircleHelp, LoaderCircle } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { CostChip } from "@/components/studio/cost-chip";
import { assetContentUrl } from "@/lib/browser-api";
import { TAKE_LABELS, type Take, clipName, shotNumber, takeWorking } from "@/lib/episode";
import type { Defect } from "@/lib/quality";
import { type TakeReading, checkLines } from "@/lib/reading";
import { cn } from "@/lib/utils";
import { TakeTimeline } from "./take-timeline";
import { TakeVerdict } from "./take-verdict";

/** One take among the others (S15): its film, then its shots, defects and likeness under it, on
 * the same time, and what can be done with it. */
export function TakeColumn({
  take,
  number,
  aspect,
  shot,
  reading,
  selected,
  actions,
  srcOf = assetContentUrl,
  onSelect,
  onJudge,
}: {
  take: Take;
  /** « Prise 2 ». */
  number: number;
  aspect: string;
  /** The shot of the page (ep14.sh04). */
  shot: string;
  reading: TakeReading | undefined;
  /** Its request and its references are the ones shown below. */
  selected: boolean;
  actions?: ReactNode;
  srcOf?: (assetId: string) => string;
  onSelect: () => void;
  onJudge?: (defect: Defect, status: "open" | "wontfix") => void;
}) {
  const film = useRef<HTMLVideoElement>(null);
  const [nowS, setNowS] = useState(0);
  const name = `Prise ${number}`;
  const working = takeWorking(take);
  const seek = (seconds: number) => {
    setNowS(seconds);
    if (film.current) film.current.currentTime = seconds;
  };
  return (
    <article
      aria-label={name}
      data-testid="shot-take"
      data-take-id={take.id}
      data-status={take.status}
      data-selected={selected}
      className={cn(
        "flex min-w-0 flex-col gap-3 rounded-card bg-panel p-4",
        selected && "outline-1 outline-line-strong",
      )}
    >
      <header className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <h3 className="text-base font-semibold">{name}</h3>
        <span
          className={cn(
            "inline-flex items-center gap-1 text-sm",
            take.status === "accepted" ? "font-medium text-approved" : "text-ink-muted",
          )}
        >
          {take.status === "accepted" && <Check aria-hidden="true" className="size-4" />}
          {TAKE_LABELS[take.status]}
        </span>
        <span className="ml-auto">
          <CostChip usd={take.cost_usd} state="settled" />
        </span>
      </header>
      {take.clip ? (
        <video
          ref={film}
          src={srcOf(take.clip.id)}
          poster={take.clip.thumbnail_asset_id ? srcOf(take.clip.thumbnail_asset_id) : undefined}
          controls
          playsInline
          preload="metadata"
          aria-label={`${name}, film`}
          data-testid="shot-take-film"
          data-sha256={take.clip.sha256}
          onTimeUpdate={(event) => setNowS(event.currentTarget.currentTime)}
          style={{ aspectRatio: aspect }}
          className="mx-auto max-h-[22rem] max-w-full rounded-chip bg-canvas"
        />
      ) : (
        <span
          style={{ aspectRatio: aspect }}
          className="mx-auto flex h-[22rem] max-w-full flex-col items-center justify-center gap-2 rounded-chip border border-dashed border-line-strong bg-canvas px-3 text-center text-sm text-ink-muted"
        >
          {working ? (
            <LoaderCircle aria-hidden="true" className="size-6 motion-safe:animate-spin" />
          ) : (
            <CircleAlert aria-hidden="true" className="size-6 text-danger" />
          )}
          {take.error?.title ?? TAKE_LABELS[take.status]}
          {take.error?.hint && <span className="text-xs">{take.error.hint}</span>}
        </span>
      )}
      {take.clip && reading && (
        <TakeTimeline
          reading={reading}
          defects={take.defects}
          durationS={(take.clip.duration_ms ?? 0) / 1000}
          shot={shot}
          nowS={nowS}
          onSeek={seek}
          label={name.toLowerCase()}
        />
      )}
      {take.instruction && (
        <p className="text-sm text-ink-muted">Demandé : « {take.instruction} »</p>
      )}
      {take.clip && <TakeVerdict take={take} onJudge={onJudge} />}
      <div className="mt-auto flex flex-wrap items-center gap-1 pt-1">
        {actions}
        <button
          type="button"
          aria-pressed={selected}
          data-testid="select-take"
          onClick={onSelect}
          className={cn(
            "h-8 rounded-chip px-2.5 text-sm",
            selected ? "bg-overlay text-ink" : "text-ink-muted hover:bg-raised hover:text-ink",
          )}
        >
          Comment elle a été faite
        </button>
      </div>
    </article>
  );
}

const ANSWER = {
  yes: { icon: CircleCheck, className: "text-approved", word: "oui" },
  no: { icon: CircleAlert, className: "text-danger", word: "non" },
  unknown: { icon: CircleHelp, className: "text-ink-muted", word: "pas sûr" },
} as const;

/** « Ce que le studio a vérifié »: every check of a take in the creator's words, what is wrong
 * first; the questions as they were asked stay folded. */
export function LookedAt({ reading }: { reading: TakeReading }) {
  const lines = checkLines(reading.looked_at);
  const questions = reading.looked_at.filter((c) => c.question);
  return (
    <section aria-label="Ce que le studio a vérifié" className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold">Ce que le studio a vérifié</h3>
      {lines.length === 0 ? (
        <p className="text-sm text-ink-muted">Rien encore : la prise n’a pas été relue.</p>
      ) : (
        <ul className="flex flex-col gap-1.5 text-sm">
          {lines.map((line) => {
            const said =
              ANSWER[line.right === null ? "unknown" : line.right ? "yes" : ("no" as const)];
            return (
              <li
                key={line.text}
                data-testid="looked-at"
                data-right={String(line.right)}
                className="flex items-start gap-2"
              >
                <said.icon
                  aria-label={said.word}
                  role="img"
                  className={cn("mt-0.5 size-4 shrink-0", said.className)}
                />
                <span>
                  {line.text}
                  {line.shots.length > 0 && line.right !== true && (
                    <span className="text-ink-muted">
                      {" "}
                      · plan {line.shots.map(shotNumber).join(", ")}
                    </span>
                  )}
                  {line.right === null && <span className="text-ink-muted"> · pas sûr</span>}
                  {line.right === false && line.seen.length > 0 && (
                    <span className="block text-ink-muted">{line.seen.join(" ")}</span>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {reading.likeness.length === 0 && lines.length > 0 && (
        <p className="text-xs text-ink-muted" data-testid="no-likeness">
          La ressemblance image par image n’est pas mesurée : ce service n’est pas installé. Claude
          a comparé les personnages à leurs références.
        </p>
      )}
      {questions.length > 0 && (
        <details className="text-xs text-ink-muted">
          <summary className="cursor-pointer hover:text-ink">Détails techniques</summary>
          <ul className="mt-2 flex flex-col gap-1">
            {questions.map((c, i) => (
              <li key={i}>
                {c.shot ? `Plan ${shotNumber(c.shot)} · ` : ""}
                {c.question}{" "}
                <span className="text-ink">
                  {ANSWER[c.right === null ? "unknown" : c.right ? "yes" : "no"].word}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** « Clip A, plans 1 à 3 »: what a take films, when it is more than the shot of the page. */
export function sharedWith(unitKey: string, shots: readonly string[], shot: string): string | null {
  const others = shots.filter((s) => s !== shot).map(shotNumber);
  if (others.length === 0) return null;
  return `${clipName(unitKey)} filme aussi ${
    others.length > 1
      ? `les plans ${others.slice(0, -1).join(", ")} et ${others.at(-1)}`
      : `le plan ${others[0]}`
  }`;
}
