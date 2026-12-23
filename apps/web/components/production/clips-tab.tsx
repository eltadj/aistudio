"use client";

import { Check, RefreshCw, X } from "lucide-react";
import { useMemo } from "react";
import { Button } from "@/components/ui/button";
import {
  type Episode,
  TAKE_LABELS,
  type Take,
  clipName,
  isClosed,
  shownTake,
  takeWorking,
  theClip,
} from "@/lib/episode";
import {
  useClips,
  useJudgeDefect,
  useLaunchStep,
  useReviewTakes,
  useStoryboard,
} from "@/lib/episode-queries";
import { assetMedia } from "@/lib/lab";
import { isClean, isNotable } from "@/lib/quality";
import { useViewer } from "@/lib/viewer";
import { ChangeRequest } from "./change-request";
import { ClipCard } from "./clip-card";
import { RepairTake } from "./repair-take";

/** Tab « Génération »: the clips of the episode, made one after the other, and their takes. */
export function ClipsTab({ episode }: { episode: Episode }) {
  const query = useClips(episode.id, true);
  const board = useStoryboard(episode.id, true);
  const review = useReviewTakes();
  const judge = useJudgeDefect();
  const launch = useLaunchStep(episode.id);
  const clips = useMemo(() => query.data?.clips ?? [], [query.data]);
  const aspect = episode.aspect.replace(":", " / ");
  const readOnly = isClosed(episode);
  const shots = new Map((board.data?.shots ?? []).map((s) => [s.key, s]));
  const films = useMemo(() => {
    const lines = new Map(
      (board.data?.shots ?? []).map((s) => [s.key, s.lines.map((l) => l.line)]),
    );
    return clips.flatMap((c) =>
      c.takes.flatMap((t) =>
        t.clip
          ? [
              {
                ...assetMedia(
                  t.clip,
                  `${clipName(c.unit.key)}, ${TAKE_LABELS[t.status].toLowerCase()}`,
                ),
                id: t.id,
                take:
                  !readOnly && isNotable(t)
                    ? {
                        id: t.id,
                        episodeId: episode.id,
                        lines: c.unit.shots.flatMap((k) => lines.get(k) ?? []),
                      }
                    : null,
              },
            ]
          : [],
      ),
    );
  }, [clips, board.data, episode.id, readOnly]);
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
      <div role="status" aria-label="Chargement des clips" className="flex flex-col gap-3">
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
      {(review.error ?? judge.error) && (
        <p role="alert" className="text-sm text-danger">
          La décision n’est pas enregistrée : {(review.error ?? judge.error)!.message}
        </p>
      )}
      <ul className="grid gap-4 2xl:grid-cols-2">
        {clips.map((clip) => {
          const plan = clip.unit.shots.flatMap((k) => shots.get(k) ?? []);
          const ids = plan.map((s) => s.id);
          const made = clip.takes.length > 0;
          const shown = shownTake(clip);
          const idle = made && !takeWorking(clip.takes[0]!);
          return (
            <li key={clip.unit.id}>
              <ClipCard
                clip={clip}
                plan={plan}
                aspect={aspect}
                shown={shown}
                busy={review.isPending}
                readOnly={readOnly}
                onOpen={(takeId) => open(films.findIndex((f) => f.id === takeId))}
                onDecide={decide}
                onNote={(take) =>
                  open(
                    films.findIndex((f) => f.id === take.id),
                    { zoning: true },
                  )
                }
                onJudge={(defect, status) => judge.mutate({ id: defect.id, status })}
                repair={
                  idle && shown?.clip && !isClean(shown) ? (
                    <RepairTake
                      key={shown.id}
                      episodeId={episode.id}
                      take={shown}
                      lines={plan.flatMap((s) => s.lines.map((l) => l.line))}
                    />
                  ) : undefined
                }
                redo={
                  idle && ids.length > 0 ? (
                    <ChangeRequest
                      episodeId={episode.id}
                      step="clips"
                      shots={ids}
                      title={`Que changer dans ${theClip(clip.unit.key)} ?`}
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
