"use client";

import { Check, CircleAlert, OctagonAlert, Shirt } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import {
  type ContinuityNote,
  TOPIC_LABELS,
  answeredLabel,
  intendedLabel,
  isMissingOutfit,
  plansLabel,
  sortNotes,
} from "@/lib/continuity";
import { shotNumber } from "@/lib/episode";
import { cn } from "@/lib/utils";

/**
 * What does not follow from one shot to the next. Those in red stop the episode until a person
 * repairs them or says that it is meant to be so.
 */
export function ContinuityNotes({
  notes,
  label,
  universeSlug,
  readOnly = false,
  pending = false,
  repair,
  look,
  onShot,
  onAnswer,
}: {
  notes: readonly ContinuityNote[];
  label: string;
  universeSlug: string | null;
  readOnly?: boolean;
  pending?: boolean;
  /** The way to put it right, beside « C’est voulu ». */
  repair?: (note: ContinuityNote) => ReactNode;
  /** The way to see it, even when nothing can be changed any more. */
  look?: (note: ContinuityNote) => ReactNode;
  onShot?: (shotKey: string) => void;
  onAnswer: (noteId: string, intended: boolean) => void;
}) {
  if (notes.length === 0) return null;
  return (
    <ul aria-label={label} data-testid="continuity-notes" className="flex flex-col gap-2">
      {sortNotes(notes).map((n) => {
        const { note } = n;
        const Icon = n.intended ? Check : n.blocking ? OctagonAlert : CircleAlert;
        const outfit = isMissingOutfit(n);
        return (
          <li
            key={note.note_id}
            data-testid="continuity-note"
            data-topic={note.topic}
            data-blocking={n.blocking}
            data-intended={n.intended}
            className={cn(
              "flex items-start gap-3 rounded-card px-4 py-3 text-sm",
              n.blocking ? "bg-danger-soft" : "bg-panel",
              n.intended && "text-ink-muted",
            )}
          >
            <Icon
              aria-hidden="true"
              className={cn(
                "mt-0.5 size-4 shrink-0",
                n.blocking ? "text-danger" : n.intended ? "text-ink-muted" : "text-cost",
              )}
            />
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <p className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-semibold">{TOPIC_LABELS[note.topic]}</span>
                <span className="text-ink-muted">
                  {onShot && note.shots.length > 0 && note.shots.length < 5
                    ? note.shots.map((s, i) => (
                        <span key={s}>
                          {i > 0 && ", "}
                          <button
                            type="button"
                            className="underline-offset-4 hover:underline"
                            onClick={() => onShot(s)}
                          >
                            Plan {shotNumber(s)}
                          </button>
                        </span>
                      ))
                    : plansLabel(note.shots)}
                </span>
                {note.verdict === "uncertain" && (
                  <span className="text-ink-muted">· à vérifier de vos yeux</span>
                )}
              </p>
              <p className="max-w-prose">{note.said}</p>
              {n.intended ? (
                <p className="flex flex-wrap items-center gap-2">
                  {answeredLabel(n)}
                  {!readOnly && (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={pending}
                      onClick={() => onAnswer(note.note_id, false)}
                    >
                      Revenir dessus
                    </Button>
                  )}
                </p>
              ) : (
                (look || !readOnly) && (
                  <div className="flex flex-wrap items-center gap-2 empty:hidden">
                    {look?.(n)}
                    {readOnly ? null : outfit && universeSlug && note.entity ? (
                      <Button asChild variant="outline" size="sm">
                        <Link
                          href={`/u/${universeSlug}/library/${note.entity.slug}?tab=outfits`}
                          data-testid="make-outfit"
                        >
                          <Shirt aria-hidden="true" />
                          Créer la tenue
                        </Link>
                      </Button>
                    ) : (
                      repair?.(n)
                    )}
                    {n.blocking && !readOnly && (
                      <Button
                        variant="outline"
                        size="sm"
                        data-testid="note-intended"
                        disabled={pending}
                        onClick={() => onAnswer(note.note_id, true)}
                      >
                        {intendedLabel(n)}
                      </Button>
                    )}
                  </div>
                )
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
