"use client";

import Link from "next/link";
import { type ReactNode, useMemo, useRef } from "react";
import { Findings } from "@/components/production/findings";
import { ContinuityNotes } from "@/components/production/continuity-notes";
import { CanonChanges } from "@/components/production/script-tab";
import { StoryOutline } from "@/components/production/story-outline";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { type CanonDiff, NO_CHANGE } from "@/lib/canon-diff";
import { useCanonDiff } from "@/lib/canon-queries";
import { type Names, type StepEstimate, episodeHref, episodeNext } from "@/lib/episode";
import {
  useContinuity,
  useContinuityEdit,
  useDecideGate,
  useStepEstimate,
} from "@/lib/episode-queries";
import { formatUsd } from "@/lib/format";
import { useEntities } from "@/lib/queries";
import { GATE_DONE, GATE_NAMES, type ReviewOf, reviewHref, reviewTitle } from "@/lib/review";
import { Decision, type FilmKeys, type Walk } from "./decision";
import { type Position, ReviewFilm, ReviewHeader, ReviewShell } from "./review-parts";

type Item = ReviewOf<"gate">;

/** What a person answers before the gate opens. */
const BLOCKED: Record<string, string> = {
  contradictions: "Des images se contredisent : répondez d’abord aux remarques en rouge.",
  film_notes: "Le film se contredit : répondez d’abord aux remarques en rouge.",
};

/** A gate of an episode: its script to read, or its animatic or film to watch. */
export function GateReview({
  item,
  names,
  changes,
  estimate,
  notes,
  now,
  position,
  walk,
  busy,
  error,
  srcOf = assetContentUrl,
  onApprove,
  initial = null,
}: {
  item: Item;
  names: Names;
  /** What the script changes in the canon; null while it is read. */
  changes: CanonDiff | null;
  /** Approving the script has Claude cut it into shots: the price of that. Null: free. */
  estimate: Pick<StepEstimate, "estimated_usd" | "blocking" | "requires_confirmation"> | null;
  /** What the images contradict, to answer before the gate opens. */
  notes?: ReactNode;
  now: number;
  position?: Position;
  walk: Walk;
  busy: boolean;
  error: string | null;
  srcOf?: (assetId: string) => string;
  onApprove: (usd: number | null) => void;
  initial?: "confirm" | null;
}) {
  const film = useRef<FilmKeys>(null);
  const keys: FilmKeys = {
    toggle: () => film.current?.toggle(),
    step: (frames) => film.current?.step(frames),
    hold: () => film.current?.hold() ?? 0,
  };
  const { episode, gate } = item;
  const next = episodeNext(episode);
  const paid = gate === "script";
  const usd = estimate?.estimated_usd ?? 0;
  return (
    <ReviewShell
      id={item.id}
      kind="gate"
      label={`${GATE_NAMES[gate]} à approuver`}
      header={
        <ReviewHeader
          title={`${reviewTitle(item)}${episode.title ? ` : ${episode.title}` : ""}`}
          asks={gate === "animatic" ? "Animatique à approuver" : `${GATE_NAMES[gate]} à approuver`}
          href={reviewHref(item, undefined)}
          since={item.since}
          now={now}
          position={position}
        />
      }
      picture={
        item.film ? (
          <ReviewFilm
            key={item.film.id}
            ref={film}
            asset={item.film}
            label={GATE_NAMES[gate]}
            autoPlay={walk.keyboard}
            srcOf={srcOf}
          />
        ) : gate === "script" && episode.story ? (
          <div
            tabIndex={0}
            role="region"
            aria-label="Le script"
            className="max-h-[62vh] w-[34rem] max-w-full overflow-y-auto rounded-chip bg-canvas p-5 text-sm"
          >
            <StoryOutline story={episode.story} names={names} />
          </div>
        ) : undefined
      }
    >
      {episode.story && <p className="text-sm">{episode.story.logline}</p>}
      <p className="text-sm text-ink-muted">
        {next.done}. {next.left}
      </p>
      {gate === "script" && (
        <>
          <Findings findings={episode.findings} />
          <CanonChanges diff={changes} />
        </>
      )}
      {notes}
      <Decision
        walk={walk}
        busy={busy}
        error={error}
        film={item.film ? keys : null}
        initial={initial}
        approve={{
          label:
            gate === "animatic" ? "Approuver l’animatique" : (next.action?.label ?? "Approuver"),
          testId: "approve-gate",
          cost: paid ? (
            <CostChip usd={estimate?.estimated_usd} state={estimate ? "estimate" : "pending"} />
          ) : undefined,
          blocked:
            paid && estimate?.blocking
              ? "Le budget est atteint : augmentez celui de l’épisode, ou attendez demain."
              : paid && !estimate
                ? "Le prix se calcule…"
                : (BLOCKED[episode.waits ?? ""] ?? null),
          confirm:
            gate === "final"
              ? `Publier l’épisode ${episode.number} ? Ses faits entrent au canon pour de bon.`
              : paid && estimate?.requires_confirmation
                ? `Dépenser jusqu’à ${formatUsd(usd)} pour le découpage en plans ?`
                : null,
          onApprove: () => onApprove(paid && estimate?.requires_confirmation ? usd : null),
        }}
      >
        <Button asChild variant="outline">
          <Link href={episodeHref(episode.id)}>Demander un changement</Link>
        </Button>
      </Decision>
    </ReviewShell>
  );
}

export function GateReviewConnected({
  item,
  now,
  position,
  walk,
  onDone,
}: {
  item: Item;
  now: number;
  position: Position;
  walk: Walk;
  onDone: (said: string) => void;
}) {
  const { episode, gate } = item;
  const entities = useEntities(gate === "script" ? item.universe_id : undefined);
  const names = useMemo(
    () => new Map((entities.data ?? []).map((e) => [e.id, e.name])),
    [entities.data],
  );
  const changes = useCanonDiff(gate === "script" ? episode.change_set_id : null);
  const estimate = useStepEstimate(episode.id, gate === "script" ? { step: "shots" } : null);
  const decide = useDecideGate(episode.id);
  const continuity = useContinuity(episode.id, gate !== "script");
  const answer = useContinuityEdit(episode.id);
  const seen = gate === "animatic" ? "board" : "film";
  const against = (continuity.data?.notes ?? []).filter((n) => n.source === seen);
  return (
    <GateReview
      item={item}
      names={names}
      changes={episode.change_set_id ? (changes.data ?? null) : NO_CHANGE}
      estimate={estimate.data ?? null}
      notes={
        gate !== "script" && (
          <ContinuityNotes
            notes={against}
            label={
              gate === "animatic"
                ? "Ce qui se contredit d’une image à l’autre"
                : "Ce qui ne se suit pas dans le film"
            }
            universeSlug={null}
            pending={answer.isPending}
            onAnswer={(note, intended) => answer.mutate({ note, intended })}
          />
        )
      }
      now={now}
      position={position}
      walk={walk}
      busy={decide.isPending}
      error={decide.error?.message ?? answer.error?.message ?? estimate.error?.message ?? null}
      onApprove={(usd) =>
        void decide.mutateAsync({ gate, usd }).then(
          () => {
            onDone(GATE_DONE[gate]);
          },
          () => undefined, // shown on the gate
        )
      }
    />
  );
}
