"use client";

import { Check, CircleAlert, Clock, LoaderCircle, MessageSquareWarning, X } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { MediaCard } from "@/components/media/media-card";
import { Zoomable } from "@/components/media/zoomable";
import { CostChip } from "@/components/studio/cost-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type Clip,
  type StoryboardShot,
  TAKE_LABELS,
  type Take,
  clipName,
  seconds,
  shotHref,
  shotNumber,
  shotsLabel,
  takeWorking,
  theClip,
} from "@/lib/episode";
import { assetMedia } from "@/lib/lab";
import { formatDuration } from "@/lib/media";
import { type Defect, isNotable } from "@/lib/quality";
import { shortName } from "@/lib/studio-model";
import { cn } from "@/lib/utils";
import { TakeVerdict } from "./take-verdict";

/** Where a clip is, in a few words. */
export function clipState(clip: Clip): {
  text: string;
  tone: "done" | "ask" | "work" | "wait" | "bad";
} {
  const last = clip.takes[0];
  if (last && takeWorking(last))
    return { text: last.repairs ? "Réparation en cours" : TAKE_LABELS[last.status], tone: "work" };
  if (clip.unit.status === "approved") {
    const kept = clip.takes.find((t) => t.status === "accepted");
    return { text: kept?.kept_by === "studio" ? "Gardé par l’Autopilot" : "Choisi", tone: "done" };
  }
  if (clip.takes.some((t) => t.status === "needs_review"))
    return { text: "À regarder", tone: "ask" };
  if (clip.launched && clip.waits_for_previous && clip.after)
    return { text: `Attend ${theClip(clip.after)}`, tone: "wait" };
  if (clip.launched) return { text: "En file", tone: "wait" };
  if (last?.error) return { text: last.error.title ?? "Échec", tone: "bad" };
  return { text: "À générer", tone: "wait" };
}

const TONES = {
  done: { icon: Check, className: "text-approved" },
  ask: { icon: CircleAlert, className: "text-candidate" },
  work: { icon: LoaderCircle, className: "text-ink [&>svg]:motion-safe:animate-spin" },
  wait: { icon: Clock, className: "text-ink-muted" },
  bad: { icon: CircleAlert, className: "text-danger" },
} as const;

/** One clip: the take shown in large, the others beside, and the person's decision. */
export function ClipCard({
  clip,
  plan = [],
  aspect,
  sayModel = false,
  shown,
  srcOf = assetContentUrl,
  busy,
  readOnly,
  repair,
  redo,
  onOpen,
  onDecide,
  onNote,
  onJudge,
}: {
  clip: Clip;
  /** Its shots as the storyboard draws them: what the clip is compared with. */
  plan?: readonly StoryboardShot[];
  aspect: string;
  /** Several models film this episode: say which one films this clip. */
  sayModel?: boolean;
  shown: Take | null;
  srcOf?: (assetId: string) => string;
  busy: boolean;
  readOnly: boolean;
  /** « Réparer », when the take shown has defects. */
  repair?: ReactNode;
  /** « Refaire », with what to change and its price. */
  redo?: ReactNode;
  onOpen: (takeId: string) => void;
  onDecide: (take: Take, verdict: "accept" | "reject") => void;
  /** « Signaler un défaut » on the take shown. */
  onNote?: (take: Take) => void;
  onJudge?: (defect: Defect, status: "open" | "wontfix") => void;
}) {
  const { unit } = clip;
  const state = clipState(clip);
  const { icon: Icon, className: tone } = TONES[state.tone];
  const name = clipName(unit.key);
  const media = shown?.clip ? { ...assetMedia(shown.clip, name), src: srcOf(shown.clip.id) } : null;
  const blocking = unit.problems.find((p) => p.blocking);
  const failed = clip.takes[0]?.error;
  const versions = clip.takes.filter((t) => t.clip);
  const several = new Set(versions.map((t) => t.model)).size > 1;
  return (
    <article
      aria-label={name}
      data-testid="clip"
      data-unit={unit.key}
      data-status={unit.status}
      className="flex flex-wrap gap-5 rounded-card bg-panel p-4"
    >
      {media ? (
        <Zoomable
          label={`${theClip(unit.key)}, ${formatDuration(media.durationMs)}`}
          onOpen={() => onOpen(shown!.id)}
        >
          <MediaCard item={media} width={200} height={300} />
        </Zoomable>
      ) : (
        <span
          style={{ aspectRatio: aspect }}
          className="flex h-60 items-center justify-center rounded-chip border border-dashed border-line-strong bg-canvas text-ink-muted"
        >
          {state.tone === "work" ? (
            <LoaderCircle aria-hidden="true" className="size-7 motion-safe:animate-spin" />
          ) : (
            <span className="px-3 text-center text-xs">Pas encore de clip</span>
          )}
        </span>
      )}
      <div className="flex min-w-56 flex-1 flex-col gap-3">
        <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h3 className="text-base font-semibold">{name}</h3>
          <p className="text-sm text-ink-muted">
            {shotsLabel(unit.shots)} · {seconds(unit.duration_s)}
            {sayModel && ` · ${shortName(clip.model)}`}
          </p>
          <span
            data-testid="clip-state"
            data-tone={state.tone}
            className={cn("ml-auto inline-flex items-center gap-1.5 text-sm font-medium", tone)}
          >
            <Icon aria-hidden="true" className="size-4" />
            {state.text}
          </span>
        </header>
        {failed && state.tone === "bad" && failed.hint && (
          <p className="text-sm text-ink-muted">{failed.hint}</p>
        )}
        {blocking && <p className="text-sm text-danger">{blocking.message}</p>}
        {!clip.launched && unit.status !== "approved" && unit.estimate && (
          <p className="flex items-center gap-2 text-sm text-ink-muted">
            <CostChip usd={unit.estimate.estimated_usd} state="estimate" />
          </p>
        )}
        {plan.length > 0 && (
          <ol className="flex flex-wrap gap-3" aria-label={`Storyboard, ${name}`}>
            {plan.map((shot) => (
              <li key={shot.id} className="w-20 text-xs">
                <Link
                  href={shotHref(unit.episode_id, shot.id)}
                  data-testid="open-shot"
                  title={`Plan ${shotNumber(shot.key)} : ${shot.shot.description}`}
                  className="group flex flex-col gap-1 rounded-chip"
                >
                  <Thumb
                    src={shot.image ? srcOf(shot.image.thumbnail_asset_id ?? shot.image.id) : null}
                    alt=""
                    seed={shot.id}
                    ratio={aspect}
                    label={String(shotNumber(shot.key))}
                    className="w-full"
                  />
                  <span className="text-ink-muted underline-offset-2 group-hover:text-ink group-hover:underline">
                    Plan {shotNumber(shot.key)}
                  </span>
                </Link>
              </li>
            ))}
          </ol>
        )}
        {shown?.clip && <TakeVerdict take={shown} onJudge={readOnly ? undefined : onJudge} />}
        {shown?.instruction && (
          <p className="text-sm text-ink-muted">Demandé : « {shown.instruction} »</p>
        )}
        {versions.length > 1 && (
          <ul className="flex flex-wrap gap-2" aria-label={`Prises, ${name}`}>
            {versions.map((t, i, all) => (
              <li key={t.id}>
                <button
                  type="button"
                  data-testid="take"
                  data-take-id={t.id}
                  data-status={t.status}
                  onClick={() => onOpen(t.id)}
                  className={cn(
                    "flex flex-col gap-1 rounded-chip p-1 text-xs hover:bg-raised",
                    t.id === shown?.id && "bg-raised",
                  )}
                >
                  <Thumb
                    src={t.clip!.thumbnail_asset_id ? srcOf(t.clip!.thumbnail_asset_id) : null}
                    alt=""
                    seed={t.id}
                    ratio={aspect}
                    label=""
                    className="h-20"
                  />
                  <span>Prise {all.length - i}</span>
                  {several && (
                    <span className="max-w-20 text-ink-muted" data-testid="take-model">
                      {shortName(t.model)}
                    </span>
                  )}
                  <span
                    className={
                      t.status === "accepted" ? "font-medium text-approved" : "text-ink-muted"
                    }
                  >
                    {TAKE_LABELS[t.status]}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {!readOnly && (
          <div className="mt-auto flex flex-wrap items-center gap-2">
            {shown?.clip && shown.status !== "accepted" && (
              <Button
                variant="outline"
                disabled={busy}
                data-testid="keep-take"
                onClick={() => onDecide(shown, "accept")}
              >
                <Check aria-hidden="true" />
                Garder
              </Button>
            )}
            {shown?.clip && (shown.status === "needs_review" || shown.status === "accepted") && (
              <Button
                variant="ghost"
                disabled={busy}
                data-testid="reject-take"
                onClick={() => onDecide(shown, "reject")}
              >
                <X aria-hidden="true" />
                Écarter
              </Button>
            )}
            {repair}
            {onNote && shown && isNotable(shown) && (
              <Button variant="ghost" data-testid="note-open" onClick={() => onNote(shown)}>
                <MessageSquareWarning aria-hidden="true" />
                Signaler un défaut
              </Button>
            )}
            {redo}
          </div>
        )}
      </div>
    </article>
  );
}
