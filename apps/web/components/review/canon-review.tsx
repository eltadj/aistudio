"use client";

import { Stamp } from "lucide-react";
import type { ReactNode } from "react";
import { CanonDiffView } from "@/components/canon/canon-diff";
import { assetContentUrl } from "@/lib/browser-api";
import type { CanonEvent } from "@/lib/canon";
import { type CanonDiff, startText } from "@/lib/canon-diff";
import {
  useApproveChangeSet,
  useCanonDiff,
  useCanonEntry,
  useRejectChangeSet,
} from "@/lib/canon-queries";
import { kindName } from "@/lib/entity";
import { useCapsuleVersions } from "@/lib/versions-queries";
import { CANON_REASONS, type ReviewOf, createdBy, reviewHref, reviewTitle } from "@/lib/review";
import { Decision, type Walk } from "./decision";
import { type Position, ReviewHeader, ReviewShell } from "./review-parts";
import { VersionImages } from "./version-images";

type Item = ReviewOf<"canon">;
/** Images shown of what would enter the canon. */
const SHOWN = 6;

/** One change of the canon: what it is, in images and words, then approve or refuse. */
export function CanonReview({
  item,
  universe,
  images,
  diff,
  changes,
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
  /** What it changes in the canon; null while it is read. */
  diff: CanonDiff | null;
  /** What a sentence cannot show of a change: the images of a version. */
  changes?: (event: CanonEvent) => ReactNode;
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
  const starts = diff ? startText(diff) : null;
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
        {starts && <p className="text-sm text-ink-muted">{starts}</p>}
        {diff ? (
          <CanonDiffView
            diff={diff}
            hrefOf={universe ? (slug) => `/u/${universe}/library/${slug}` : undefined}
            of={changes}
          />
        ) : (
          <p className="text-sm text-ink-muted">Chargement…</p>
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

/** The references a new version adds and those it leaves out. */
function VersionChange({ entityId }: { entityId: string }) {
  const working = useCapsuleVersions(entityId).data?.working;
  if (!working) return null;
  return <VersionImages added={working.added} removed={working.removed} />;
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
  const diff = useCanonDiff(changeSet.id);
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
      diff={diff.data ?? null}
      changes={(event) =>
        event.type === "CapsuleVersionPublished" && event.version > 1 ? (
          <VersionChange entityId={event.entity_id} />
        ) : null
      }
      now={now}
      position={position}
      walk={walk}
      busy={approve.isPending || reject.isPending}
      error={approve.error?.message ?? reject.error?.message ?? diff.error?.message ?? null}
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
