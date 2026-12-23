"use client";

import { IdentityAnalysis } from "@/components/capsule/identity-analysis";
import { ReviewPanel } from "@/components/capsule/reference-review";
import { useApproveReference, useRetireReference } from "@/lib/capsule-queries";
import { type ReviewOf, reviewHref } from "@/lib/review";
import type { Walk } from "./decision";
import { type Position, ReviewHeader } from "./review-parts";

/** A candidate reference, judged against the official ones of its character, place or prop. */
export function ReferenceReviewConnected({
  item,
  universe,
  now,
  position,
  walk,
  onDone,
}: {
  item: ReviewOf<"reference">;
  universe: string | undefined;
  now: number;
  position: Position;
  walk: Walk;
  onDone: (said: string) => void;
}) {
  const { reference } = item;
  const approve = useApproveReference();
  const retire = useRetireReference();
  const failure = approve.error ?? retire.error;
  const { name } = reference.entity;
  const decided = (said: string) => () => onDone(said);
  const shown = () => undefined; // on the panel
  const accept = (anchor: boolean) =>
    void approve
      .mutateAsync({ itemId: item.id, anchor })
      .then(
        decided(
          anchor ? `${name} : référence officielle choisie` : `${name} : référence approuvée`,
        ),
        shown,
      );
  return (
    <ReviewPanel
      item={reference.item}
      anchors={reference.anchors}
      identity={reference.identity}
      threshold={reference.threshold}
      measured={reference.measured}
      analysis={
        <IdentityAnalysis
          entityId={reference.entity.id}
          assetId={reference.item.asset.id}
          disabledReason={null}
        />
      }
      heading={
        <ReviewHeader
          title={name}
          asks="Référence à valider"
          href={reviewHref(item, universe)}
          since={item.since}
          now={now}
          position={position}
        />
      }
      busy={approve.isPending || retire.isPending}
      error={failure ? `La décision n’est pas enregistrée : ${failure.message}` : null}
      keyboard={walk.keyboard}
      onApprove={() => accept(false)}
      onAnchor={() => accept(true)}
      onReject={(reason) =>
        void retire
          .mutateAsync({ itemId: item.id, reason })
          .then(decided(`${name} : référence écartée`), shown)
      }
      onNext={walk.onNext}
      onPrevious={walk.onPrevious}
    />
  );
}
