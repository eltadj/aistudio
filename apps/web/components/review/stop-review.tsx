"use client";

import { ArrowRight, Play } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import { waitingFor } from "@/lib/autopilot";
import { useContinueAutopilot } from "@/lib/autopilot-queries";
import { type ReviewOf, reviewHref, reviewTitle, stopAnswer } from "@/lib/review";
import { Decision, type Walk } from "./decision";
import { type Position, ReviewHeader, ReviewShell } from "./review-parts";

type Item = ReviewOf<"autopilot">;

/** A journey the Autopilot stopped in: why, and the one thing that lets it go on. */
export function StopReview({
  item,
  universe,
  now,
  position,
  walk,
  busy,
  error,
  onAnswer,
}: {
  item: Item;
  universe: string | undefined;
  now: number;
  position?: Position;
  walk: Walk;
  busy: boolean;
  error: string | null;
  onAnswer: () => void;
}) {
  const { run } = item;
  const answer = stopAnswer(run);
  const href = reviewHref(item, universe);
  return (
    <ReviewShell
      id={item.id}
      kind="autopilot"
      label="L’Autopilot vous attend"
      header={
        <ReviewHeader
          title={reviewTitle(item)}
          asks="L’Autopilot vous attend"
          href={href}
          since={item.since}
          now={now}
          position={position}
        />
      }
    >
      <div data-testid="inbox-stop" data-reason={run.stop?.reason} className="flex flex-col gap-1">
        <p className="font-medium">{run.stop?.title}</p>
        <p className="text-sm text-ink-muted">
          {run.ready ? "C’est fait : il peut continuer." : (waitingFor(run) ?? run.stop?.detail)}
        </p>
        <p className="mt-2 flex items-center gap-2 text-sm text-ink-muted">
          Dépensé jusqu’ici <CostChip state="settled" usd={run.budget.spent_usd} />
        </p>
      </div>
      <Decision
        walk={walk}
        busy={busy}
        error={error}
        approve={{
          label: answer.label,
          icon:
            answer.kind === "open" ? (
              <ArrowRight aria-hidden="true" />
            ) : (
              <Play aria-hidden="true" />
            ),
          testId: "answer-stop",
          onApprove: onAnswer,
        }}
      >
        {answer.kind === "continue" && href && (
          <Button asChild variant="outline">
            <Link href={href}>Ouvrir le parcours</Link>
          </Button>
        )}
      </Decision>
    </ReviewShell>
  );
}

export function StopReviewConnected({
  item,
  universe,
  now,
  position,
  walk,
  onDone,
}: {
  item: Item;
  universe: string | undefined;
  now: number;
  position: Position;
  walk: Walk;
  onDone: (said: string) => void;
}) {
  const router = useRouter();
  const go = useContinueAutopilot();
  return (
    <StopReview
      item={item}
      universe={universe}
      now={now}
      position={position}
      walk={walk}
      busy={go.isPending}
      error={go.error?.message ?? null}
      onAnswer={() => {
        const answer = stopAnswer(item.run);
        const href = reviewHref(item, universe);
        if (answer.kind === "open") {
          if (href) router.push(href);
          return;
        }
        void go.mutateAsync({ runId: item.id, ...answer.body }).then(
          () => {
            onDone("L’Autopilot continue");
          },
          () => undefined, // shown on the stop
        );
      }}
    />
  );
}
