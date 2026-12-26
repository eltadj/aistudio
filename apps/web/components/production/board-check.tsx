"use client";

import { CircleCheck, ScanEye } from "lucide-react";
import { NextSlot } from "@/components/lab/journey/next-slot";
import { PaidButton } from "@/components/lab/paid-button";
import { Button } from "@/components/ui/button";
import { type Continuity, imagesToRedo, redoOf } from "@/lib/continuity";
import { type Episode, type StoryboardShot, shotNumber } from "@/lib/episode";
import {
  useContinuityEdit,
  useDecideGate,
  useLaunchStep,
  useStepEstimate,
} from "@/lib/episode-queries";
import { ChangeRequest } from "./change-request";
import { ContinuityNotes } from "./continuity-notes";

/**
 * The storyboard as Claude sees it, all its images together (ST-46): what contradicts what, the
 * image to draw again, or « c’est voulu ». Nothing is filmed before the serious ones are settled.
 */
export function BoardCheck({
  episode,
  continuity,
  shots,
  universeSlug,
  readOnly,
  onShot,
}: {
  episode: Episode;
  continuity: Continuity | undefined;
  shots: readonly StoryboardShot[];
  universeSlug: string | null;
  readOnly: boolean;
  onShot: (shotKey: string) => void;
}) {
  const edit = useContinuityEdit(episode.id);
  const launch = useLaunchStep(episode.id);
  const gate = useDecideGate(episode.id);
  const drawing = ["blocking", "animatic_review"].includes(episode.status) && !readOnly;
  const notes = (continuity?.notes ?? []).filter((n) => n.source === "board");
  const wrong = imagesToRedo(notes);
  const settle = drawing && episode.waits === "contradictions" && wrong.length > 0;
  const estimate = useStepEstimate(episode.id, settle ? { step: "storyboard", mend: true } : null);
  if (!continuity || (continuity.board === "none" && notes.length === 0)) return null;
  const error = edit.error ?? launch.error ?? gate.error;
  return (
    <section
      aria-label="Ce que montrent les images"
      data-testid="board-check"
      data-state={continuity.board}
      className="flex flex-col gap-2"
    >
      {continuity.board === "running" && (
        <p
          role="status"
          className="flex animate-pulse items-center gap-2 rounded-card bg-panel px-4 py-3 text-sm text-ink-muted"
        >
          <ScanEye aria-hidden="true" className="size-4 shrink-0" />
          Claude compare toutes les images : visages, tenues, chaussures, meubles, lumière…
        </p>
      )}
      {continuity.board === "due" && episode.waits === "board_check" && drawing && (
        <div className="flex flex-wrap items-center gap-3 rounded-card bg-panel px-4 py-3 text-sm">
          <p className="min-w-0 flex-1">
            Des images n’ont pas encore été comparées aux autres : une contradiction passerait dans
            les clips.
          </p>
          <Button
            variant="ghost"
            size="sm"
            data-testid="without-board-check"
            disabled={gate.isPending}
            onClick={() => gate.mutate({ gate: "animatic" })}
          >
            Continuer sans comparer
          </Button>
        </div>
      )}
      {continuity.board === "done" && notes.length === 0 && (
        <p className="flex items-center gap-2 text-sm text-ink-muted" data-testid="board-agrees">
          <CircleCheck aria-hidden="true" className="size-4 shrink-0 text-approved" />
          Claude a comparé toutes les images : rien ne se contredit.
        </p>
      )}
      <ContinuityNotes
        notes={notes}
        label="Ce qui se contredit d’une image à l’autre"
        universeSlug={universeSlug}
        readOnly={!drawing}
        pending={edit.isPending}
        onShot={onShot}
        onAnswer={(note, intended) => edit.mutate({ note, intended })}
        repair={(n) => {
          const shot = redoOf(n, shots);
          return shot ? (
            <ChangeRequest
              small
              episodeId={episode.id}
              step="storyboard"
              shots={[shot.id]}
              title={`Refaire l’image du plan ${shotNumber(shot.key)}`}
              hint="Les autres images restent, puis Claude compare de nouveau."
              placeholder="Ce que l’image doit montrer"
              label={`Refaire le plan ${shotNumber(shot.key)}`}
              testId="note-redraw"
              initial={n.note.fix || n.note.said}
              pending={launch.isPending}
              error={launch.error?.message ?? null}
              onLaunch={(note, usd, done) =>
                launch.mutate(
                  { step: "storyboard", shots: [shot.id], note, usd },
                  { onSuccess: done },
                )
              }
              trigger={`Refaire le plan ${shotNumber(shot.key)}`}
            />
          ) : (
            <ChangeRequest
              small
              episodeId={episode.id}
              step="shots"
              title="Que changer dans le découpage ?"
              hint="Aucune image n’est en cause : c’est ce qu’elles racontent. Le découpage est refait en entier."
              placeholder="La porte est déjà ouverte à ce moment…"
              label="Refaire le découpage"
              testId="note-shots"
              initial={n.note.fix || n.note.said}
              pending={launch.isPending}
              error={launch.error?.message ?? null}
              onLaunch={(note, usd, done) =>
                launch.mutate({ step: "shots", note, usd }, { onSuccess: done })
              }
              trigger="Corriger le découpage"
            />
          );
        }}
      />
      {settle && (
        <NextSlot>
          <PaidButton
            label={wrong.length > 1 ? `Refaire les ${wrong.length} images` : "Refaire cette image"}
            testId="mend-images"
            estimate={estimate}
            pending={launch.isPending}
            onLaunch={(usd) => launch.mutate({ step: "storyboard", mend: true, usd })}
          />
        </NextSlot>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error.message}
        </p>
      )}
    </section>
  );
}
