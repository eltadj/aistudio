"use client";

import { Stamp } from "lucide-react";
import { assetContentUrl } from "@/lib/browser-api";
import { type CanonEvent, type Names, describeEvent, withFacts } from "@/lib/canon";
import { useApproveChangeSet, useCanonEntry, useRejectChangeSet } from "@/lib/canon-queries";
import { kindName } from "@/lib/entity";
import { CANON_REASONS, type ReviewOf, createdBy, reviewHref, reviewTitle } from "@/lib/review";
import { Decision, type Walk } from "./decision";
import { type Position, ReviewHeader, ReviewShell } from "./review-parts";

type Item = ReviewOf<"canon">;
/** Images shown of what would enter the canon. */
const SHOWN = 6;

/** One change of the canon: what it is, in images and words, then approve or refuse. */
export function CanonReview({
  item,
  universe,
  images,
  names = new Map(),
  now,
  position,
  walk,
  busy,
  error,
  onApprove,
  onRefuse,
  initial = null,
}: {
  item: Item;
  universe: string | undefined;
  /** Approved references that would go with it (URLs). */
  images: readonly string[];
  names?: Names;
  now: number;
  position?: Position;
  walk: Walk;
  busy: boolean;
  error: string | null;
  onApprove: () => void;
  onRefuse: (reason: string) => void;
  initial?: "refuse" | null;
}) {
  const { change_set: changeSet } = item;
  const created = createdBy(changeSet);
  const events = changeSet.ops.map((op) => op.event as CanonEvent);
  const known = withFacts(names, events);
  const asks = [
    created ? kindName(created.kind) : "Canon",
    ...(changeSet.author_kind !== "human" ? ["proposé par Claude"] : []),
  ].join(", ");
  return (
    <ReviewShell
      id={item.id}
      kind="canon"
      label="Entrée au canon"
      header={
        <ReviewHeader
          title={reviewTitle(item)}
          asks={asks}
          href={reviewHref(item, universe)}
          since={item.since}
          now={now}
          position={position}
        />
      }
    >
      <div
        data-testid="canon-proposal"
        data-change-set-id={changeSet.id}
        className="flex flex-col gap-4"
      >
        {images.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label="Références qui l’accompagnent">
            {images.slice(0, SHOWN).map((src) => (
              <li key={src}>
                {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */}
                <img src={src} alt="" className="h-40 w-auto rounded-chip object-contain" />
              </li>
            ))}
            {images.length > SHOWN && (
              <li className="self-center text-sm text-ink-muted">+{images.length - SHOWN}</li>
            )}
          </ul>
        )}
        {!created && (
          <ul className="flex flex-col gap-1 text-sm">
            {events.map((event, i) => (
              <li key={i}>{describeEvent(event, known)}</li>
            ))}
          </ul>
        )}
      </div>
      <Decision
        walk={walk}
        busy={busy}
        error={error}
        initial={initial}
        approve={{
          label: created ? "Faire entrer au canon" : "Accepter ce changement",
          icon: <Stamp aria-hidden="true" />,
          testId: "approve-proposal",
          onApprove,
        }}
        refuse={{
          label: "Refuser",
          reasons: CANON_REASONS,
          own: true,
          testId: "refuse-proposal",
          onRefuse,
        }}
      />
    </ReviewShell>
  );
}

export function CanonReviewConnected({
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
  const { change_set: changeSet } = item;
  const created = createdBy(changeSet);
  const entry = useCanonEntry(created?.id);
  const approve = useApproveChangeSet();
  const reject = useRejectChangeSet();
  const images = (entry.data?.manifest?.items ?? [])
    .filter((i) => i.media === "image")
    .map((i) => assetContentUrl(i.asset_id));
  return (
    <CanonReview
      item={item}
      universe={universe}
      images={images}
      now={now}
      position={position}
      walk={walk}
      busy={approve.isPending || reject.isPending}
      error={approve.error?.message ?? reject.error?.message ?? null}
      onApprove={() =>
        void approve.mutateAsync(changeSet.id).then(
          (cs) => {
            onDone(
              cs.status === "applied"
                ? created
                  ? `${created.name} est au canon`
                  : "Canon mis à jour"
                : "Le canon a changé entre-temps : la proposition est à refaire.",
            );
          },
          () => undefined, // shown on the proposal
        )
      }
      onRefuse={(reason) =>
        void reject.mutateAsync({ changeSetId: changeSet.id, reason }).then(
          () => {
            onDone("Proposition refusée");
          },
          () => undefined,
        )
      }
    />
  );
}
