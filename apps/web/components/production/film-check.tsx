"use client";

import { CircleCheck, ScanEye } from "lucide-react";
import { PaidButton } from "@/components/lab/paid-button";
import { Button } from "@/components/ui/button";
import { type Continuity, type ContinuityNote, filmedAgain } from "@/lib/continuity";
import { type Episode, type MontageCut, isClosed, shotNumber } from "@/lib/episode";
import {
  useContinuityEdit,
  useDecideGate,
  useLaunchStep,
  useStepEstimate,
} from "@/lib/episode-queries";
import { ChangeRequest } from "./change-request";
import { ContinuityNotes } from "./continuity-notes";

/**
 * The finished film as Claude sees it, all its shots together (ST-48): what does not follow, where
 * to look, the shot to film again, or « c’est voulu ». Nothing is published before the serious ones
 * are settled. An episode made before the continuity sheets is watched when a person asks, even
 * once published: nothing of it changes, and the next one profits.
 */
export function FilmCheck({
  episode,
  continuity,
  cuts,
  onShow,
}: {
  episode: Episode;
  continuity: Continuity | undefined;
  cuts: readonly MontageCut[];
  /** The film goes to the instant a remark speaks of, or to a shot. */
  onShow: (at: { shotId?: string; atS?: number }) => void;
}) {
  const edit = useContinuityEdit(episode.id);
  const launch = useLaunchStep(episode.id);
  const gate = useDecideGate(episode.id);
  const open = episode.status === "final_review" && !isClosed(episode);
  const film = continuity?.film ?? "none";
  const published = episode.status === "published";
  // The bar at the foot has its own button when the episode waits for this check.
  const older = film === "due" && (published || (open && episode.waits !== "film_check"));
  const estimate = useStepEstimate(episode.id, older ? { step: "film_check" } : null);
  const notes = (continuity?.notes ?? []).filter((n) => n.source === "film");
  if (!continuity || (film === "none" && notes.length === 0)) return null;
  const cutOf = (key: string | null | undefined) => cuts.find((c) => c.key === key);
  const error = edit.error ?? launch.error ?? gate.error;
  const look = (n: ContinuityNote) =>
    typeof n.note.at_s === "number" &&
    cuts.length > 0 && (
      <Button
        variant="ghost"
        size="sm"
        data-testid="note-show"
        onClick={() => onShow({ atS: n.note.at_s ?? 0 })}
      >
        Voir l’instant
      </Button>
    );
  const repair = (n: ContinuityNote) => {
    const cut = cutOf(filmedAgain(n));
    return (
      cut && (
        <ChangeRequest
          small
          episodeId={episode.id}
          step="clips"
          shots={[cut.shot_id]}
          title={`Refaire le clip du plan ${shotNumber(cut.key)}`}
          hint="Les autres clips restent. Si son image de départ montre déjà l’erreur, refaites d’abord l’image : onglet Storyboard."
          placeholder="Ce que le clip doit montrer"
          label={`Refaire le plan ${shotNumber(cut.key)}`}
          testId="note-refilm"
          initial={n.note.fix || n.note.said}
          pending={gate.isPending}
          error={gate.error?.message ?? null}
          onLaunch={(note, usd, done) =>
            gate.mutate({ gate: "final", note, shots: [cut.shot_id], usd }, { onSuccess: done })
          }
          trigger={`Refaire le plan ${shotNumber(cut.key)}`}
        />
      )
    );
  };
  return (
    <section
      aria-label="Vérification du film"
      data-testid="film-check"
      data-state={film}
      className="flex flex-col gap-2"
    >
      {film === "running" && (
        <p
          role="status"
          className="flex animate-pulse items-center gap-2 rounded-card bg-panel px-4 py-3 text-sm text-ink-muted"
        >
          <ScanEye aria-hidden="true" className="size-4 shrink-0" />
          Claude regarde tout le film : visages, tenues, décor, gestes, raccords, son…
        </p>
      )}
      {(open || published) && film === "due" && (
        <div className="flex flex-wrap items-center gap-3 rounded-card bg-panel px-4 py-3 text-sm">
          <p className="min-w-0 flex-1">
            {published
              ? "Claude peut encore regarder ce film et dire ce qui ne se suit pas : visages, tenues, décor, gestes, son. Rien n’y sera changé."
              : older
                ? "Claude peut regarder tout le film : visages, tenues, décor, gestes, raccords, son."
                : "Le film n’a pas encore été regardé en entier : une contradiction passerait à la publication."}
          </p>
          {older ? (
            <PaidButton
              label="Vérifier le film"
              testId="watch-film"
              quiet
              estimate={estimate}
              pending={launch.isPending}
              onLaunch={(usd) => launch.mutate({ step: "film_check", usd })}
            />
          ) : (
            <Button
              variant="ghost"
              size="sm"
              data-testid="without-film-check"
              disabled={gate.isPending}
              onClick={() => gate.mutate({ gate: "final" })}
            >
              Publier sans vérifier
            </Button>
          )}
        </div>
      )}
      {film === "done" && !notes.some((n) => n.blocking || n.note.verdict === "contradiction") && (
        <p className="flex items-center gap-2 text-sm text-ink-muted" data-testid="film-agrees">
          <CircleCheck aria-hidden="true" className="size-4 shrink-0 text-approved" />
          Claude a regardé tout le film : rien ne se contredit.
        </p>
      )}
      <ContinuityNotes
        notes={notes}
        label="Ce qui ne se suit pas dans le film"
        universeSlug={null}
        readOnly={!open}
        pending={edit.isPending}
        onShot={(key) => onShow({ shotId: cutOf(key)?.shot_id })}
        onAnswer={(note, intended) => edit.mutate({ note, intended })}
        look={look}
        repair={repair}
      />
      {continuity.viewer && film === "done" && (
        <p className="max-w-prose text-sm text-ink-muted" data-testid="film-viewer">
          <span className="font-semibold text-ink">Ce qu’un spectateur en retient. </span>
          {continuity.viewer}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error.message}
        </p>
      )}
    </section>
  );
}
