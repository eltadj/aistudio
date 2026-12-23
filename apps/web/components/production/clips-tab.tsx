"use client";

import { Check, CircleAlert, Clock, LoaderCircle, RefreshCw, X } from "lucide-react";
import { type ReactNode, useMemo } from "react";
import { MediaCard } from "@/components/media/media-card";
import { Zoomable } from "@/components/media/zoomable";
import { CostChip } from "@/components/studio/cost-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type Clip,
  type Episode,
  type StoryboardShot,
  TAKE_LABELS,
  type Take,
  clipName,
  isClosed,
  seconds,
  shotNumber,
  shotsLabel,
  shownTake,
  takeWorking,
} from "@/lib/episode";
import { useClips, useLaunchStep, useReviewTakes, useStoryboard } from "@/lib/episode-queries";
import { assetMedia } from "@/lib/lab";
import { useViewer } from "@/lib/viewer";
import { cn } from "@/lib/utils";
import { ChangeRequest } from "./change-request";

/** Where a clip is, in a few words. */
export function clipState(clip: Clip): {
  text: string;
  tone: "done" | "ask" | "work" | "wait" | "bad";
} {
  const last = clip.takes[0];
  if (clip.unit.status === "approved") return { text: "Choisi", tone: "done" };
  if (last && takeWorking(last)) return { text: TAKE_LABELS[last.status], tone: "work" };
  if (clip.takes.some((t) => t.status === "needs_review"))
    return { text: "À regarder", tone: "ask" };
  if (clip.launched && clip.waits_for_previous && clip.after)
    return { text: `Attend le ${clipName(clip.after).toLowerCase()}`, tone: "wait" };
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
  shown,
  srcOf = assetContentUrl,
  busy,
  readOnly,
  redo,
  onOpen,
  onDecide,
}: {
  clip: Clip;
  /** Its shots as the storyboard draws them: what the clip is compared with. */
  plan?: readonly StoryboardShot[];
  aspect: string;
  shown: Take | null;
  srcOf?: (assetId: string) => string;
  busy: boolean;
  readOnly: boolean;
  /** « Refaire », with what to change and its price. */
  redo?: ReactNode;
  onOpen: (takeId: string) => void;
  onDecide: (take: Take, verdict: "accept" | "reject") => void;
}) {
  const { unit } = clip;
  const state = clipState(clip);
  const { icon: Icon, className: tone } = TONES[state.tone];
  const name = clipName(unit.key);
  const media = shown?.clip ? { ...assetMedia(shown.clip, name), src: srcOf(shown.clip.id) } : null;
  const blocking = unit.problems.find((p) => p.blocking);
  const failed = clip.takes[0]?.error;
  return (
    <article
      aria-label={name}
      data-testid="clip"
      data-unit={unit.key}
      data-status={unit.status}
      className="flex flex-wrap gap-5 rounded-card bg-panel p-4"
    >
      {media ? (
        <Zoomable label={`le ${name.toLowerCase()}`} onOpen={() => onOpen(shown!.id)}>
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
          <ol className="flex flex-wrap gap-3" aria-label={`Storyboard du ${name.toLowerCase()}`}>
            {plan.map((shot) => (
              <li
                key={shot.id}
                className="flex w-20 flex-col gap-1 text-xs"
                title={shot.shot.description}
              >
                <Thumb
                  src={shot.image ? srcOf(shot.image.thumbnail_asset_id ?? shot.image.id) : null}
                  alt=""
                  seed={shot.id}
                  ratio={aspect}
                  label={String(shotNumber(shot.key))}
                  className="w-full"
                />
                <span className="text-ink-muted">Plan {shotNumber(shot.key)}</span>
              </li>
            ))}
          </ol>
        )}
        {shown?.instruction && (
          <p className="text-sm text-ink-muted">Demandé : « {shown.instruction} »</p>
        )}
        {clip.takes.filter((t) => t.clip).length > 1 && (
          <ul className="flex flex-wrap gap-2" aria-label={`Prises du ${name.toLowerCase()}`}>
            {clip.takes
              .filter((t) => t.clip)
              .map((t, i, all) => (
                <li key={t.id}>
                  <button
                    type="button"
                    data-testid="take"
                    data-take-id={t.id}
                    data-status={t.status}
                    onClick={() => onOpen(t.id)}
                    aria-label={`Prise ${all.length - i}, ${TAKE_LABELS[t.status].toLowerCase()}`}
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
                      label={String(all.length - i)}
                      className="h-20"
                    />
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
            {redo}
          </div>
        )}
      </div>
    </article>
  );
}

/** Tab « Génération »: the clips of the episode, made one after the other, and their takes. */
export function ClipsTab({ episode }: { episode: Episode }) {
  const query = useClips(episode.id, true);
  const board = useStoryboard(episode.id, true);
  const review = useReviewTakes();
  const launch = useLaunchStep(episode.id);
  const clips = useMemo(() => query.data?.clips ?? [], [query.data]);
  const aspect = episode.aspect.replace(":", " / ");
  const readOnly = isClosed(episode);
  const shots = new Map((board.data?.shots ?? []).map((s) => [s.key, s]));
  const films = useMemo(
    () =>
      clips.flatMap((c) =>
        c.takes.flatMap((t) =>
          t.clip
            ? [
                {
                  ...assetMedia(
                    t.clip,
                    `${clipName(c.unit.key)}, ${TAKE_LABELS[t.status].toLowerCase()}`,
                  ),
                  id: t.id,
                },
              ]
            : [],
        ),
      ),
    [clips],
  );
  const decide = (take: Take, verdict: "accept" | "reject") =>
    review.mutate({ takeIds: [take.id], verdict });
  const open = useViewer(films, (item) => {
    const take = clips.flatMap((c) => c.takes).find((t) => t.id === item.id);
    if (!take || readOnly) return null;
    return (
      <>
        {take.status !== "accepted" && (
          <Button disabled={review.isPending} onClick={() => decide(take, "accept")}>
            <Check aria-hidden="true" />
            Garder cette prise
          </Button>
        )}
        {(take.status === "needs_review" || take.status === "accepted") && (
          <Button
            variant="outline"
            disabled={review.isPending}
            onClick={() => decide(take, "reject")}
          >
            <X aria-hidden="true" />
            Écarter
          </Button>
        )}
      </>
    );
  });

  if (query.isPending) {
    return (
      <div aria-busy="true" aria-label="Chargement des clips" className="flex flex-col gap-3">
        {[0, 1].map((i) => (
          <div key={i} className="h-72 animate-pulse rounded-card bg-panel" />
        ))}
      </div>
    );
  }
  if (query.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Les clips ne se chargent pas : {query.error.message}{" "}
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Réessayer
        </Button>
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      {query.data.model && (
        <p className="text-sm text-ink-muted" data-testid="clips-model">
          {clips.length} clip{clips.length > 1 ? "s" : ""} avec {query.data.model}, son compris. Les
          références de chaque plan partent avec lui.
        </p>
      )}
      {review.isError && (
        <p role="alert" className="text-sm text-danger">
          La décision n’est pas enregistrée : {review.error.message}
        </p>
      )}
      <ul className="grid gap-4 2xl:grid-cols-2">
        {clips.map((clip) => {
          const plan = clip.unit.shots.flatMap((k) => shots.get(k) ?? []);
          const ids = plan.map((s) => s.id);
          const made = clip.takes.length > 0;
          return (
            <li key={clip.unit.id}>
              <ClipCard
                clip={clip}
                plan={plan}
                aspect={aspect}
                shown={shownTake(clip)}
                busy={review.isPending}
                readOnly={readOnly}
                onOpen={(takeId) => open(films.findIndex((f) => f.id === takeId))}
                onDecide={decide}
                redo={
                  made && ids.length > 0 && !takeWorking(clip.takes[0]!) ? (
                    <ChangeRequest
                      episodeId={episode.id}
                      step="clips"
                      shots={ids}
                      title={`Que changer dans le ${clipName(clip.unit.key).toLowerCase()} ?`}
                      placeholder="Laissez vide pour une autre prise du même clip."
                      label="Refaire le clip"
                      testId="redo-clip"
                      optional
                      pending={launch.isPending}
                      error={launch.error?.message ?? null}
                      onLaunch={(note, usd, done) =>
                        launch.mutate({ step: "clips", shots: ids, note, usd }, { onSuccess: done })
                      }
                      trigger={
                        <>
                          <RefreshCw aria-hidden="true" />
                          Refaire
                        </>
                      }
                    />
                  ) : undefined
                }
              />
            </li>
          );
        })}
      </ul>
    </div>
  );
}
