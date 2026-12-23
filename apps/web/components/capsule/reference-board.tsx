"use client";

import { Anchor, Check } from "lucide-react";
import { type ReactNode, useState } from "react";
import { LaunchButton } from "@/components/lab/launch-button";
import {
  type CapsuleBuild,
  type CapsuleItem,
  anchorsOf,
  currentItem,
  formatScore,
  groupByRole,
  neighbour,
  nextCandidate,
  referenceLabel,
  reviewQueue,
  scoreOf,
} from "@/lib/capsule";
import {
  useApproveReference,
  useBuildCapsule,
  useBuildEstimate,
  useCapsuleBoard,
  useCapsuleBusy,
  useLastBuild,
  useRetireReference,
} from "@/lib/capsule-queries";
import { cn } from "@/lib/utils";
import { IdentityAnalysis } from "./identity-analysis";
import { type AssetSrc, RefImage, ReviewPanel, storedSrc } from "./reference-review";

/** Threshold shown before any estimate came back (config/capsules.yaml has the real one). */
const FALLBACK_THRESHOLD = 0.75;
const STRIP_HEIGHT = 88;

/**
 * The references of an entity by role (step 10, S9): the reference under review, then each
 * role's strip; a candidate is outlined in amber, an approved reference carries a check, an
 * anchor its badge, a reference under the identity threshold a red outline and its score.
 */
export function ReferenceBoard({
  items,
  build,
  threshold,
  picked,
  onPick,
  keyboard,
  busy,
  error,
  srcOf = storedSrc,
  actions,
  measured = true,
  analysis,
  onApprove,
  onAnchor,
  onReject,
}: {
  items: readonly CapsuleItem[];
  build: CapsuleBuild | null;
  threshold: number;
  picked: string | null;
  onPick: (id: string | null) => void;
  keyboard: boolean;
  busy: boolean;
  error: string | null;
  srcOf?: AssetSrc;
  /** Right of the title: the identity measure. */
  actions?: ReactNode;
  /** False: no embedder, no score (ST-17). */
  measured?: boolean;
  /** Claude's analysis of the reference under review (ST-17). */
  analysis?: (item: CapsuleItem, approved: number) => ReactNode;
  onApprove: (item: CapsuleItem) => void;
  onAnchor: (item: CapsuleItem) => void;
  onReject: (item: CapsuleItem, reason: string) => void;
}) {
  const groups = groupByRole(items);
  const queue = reviewQueue(items);
  const current = currentItem(items, picked);
  const anchors = anchorsOf(items);
  const approved = groups.flatMap((g) => g.items).filter((i) => i.status === "approved").length;
  const at = current ? queue.findIndex((i) => i.id === current.id) : -1;
  const previous = current ? neighbour(items, current.id, -1) : null;
  const next = current ? neighbour(items, current.id, 1) : null;

  return (
    <section
      aria-label="Planche des références"
      data-testid="reference-board"
      data-candidates={queue.length}
      data-approved={approved}
      className="flex flex-col gap-4"
    >
      <header className="flex flex-wrap items-center gap-3">
        <h2 className="mr-auto text-sm font-semibold">
          Références ·{" "}
          <span className="font-normal text-ink-muted">
            <span data-testid="board-candidates">{queue.length}</span> à valider ·{" "}
            <span data-testid="board-approved">{approved}</span> approuvée{approved > 1 ? "s" : ""}
          </span>
        </h2>
        {actions}
      </header>
      {current ? (
        <ReviewPanel
          key={current.id}
          item={current}
          anchors={anchors.filter((a) => a.id !== current.id).map((a) => a.asset)}
          identity={scoreOf(build, current.id)?.identity ?? null}
          threshold={threshold}
          position={at >= 0 ? { at: at + 1, total: queue.length } : undefined}
          busy={busy}
          error={error}
          keyboard={keyboard}
          srcOf={srcOf}
          onApprove={() => onApprove(current)}
          onAnchor={() => onAnchor(current)}
          onReject={(reason) => onReject(current, reason)}
          onNext={next ? () => onPick(next) : null}
          onPrevious={previous ? () => onPick(previous) : null}
          measured={measured}
          analysis={analysis?.(
            current,
            items.filter(
              (i) => i.status === "approved" && i.asset.kind === "image" && i.id !== current.id,
            ).length,
          )}
        />
      ) : (
        <p
          data-testid="board-empty"
          className="rounded-card border border-dashed border-line p-6 text-center text-sm text-ink-muted"
        >
          Aucune référence pour l’instant : proposez des images de la planche.
        </p>
      )}
      {groups.map((group) => {
        const done = group.items.filter((i) => i.status === "approved").length;
        return (
          <section
            key={group.role}
            aria-label={group.label}
            data-testid="board-group"
            data-role={group.role}
          >
            <h3 className="mb-2 text-xs font-medium text-ink-muted">
              {group.label}{" "}
              <span className="tabular-nums">
                ({done}/{group.items.length})
              </span>
            </h3>
            <ul className="flex flex-wrap gap-2">
              {group.items.map((item) => {
                const score = scoreOf(build, item.id);
                const selected = current?.id === item.id;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      data-testid="board-item"
                      data-item-id={item.id}
                      data-status={item.status}
                      data-anchor={String(item.is_anchor)}
                      data-below={score ? String(score.below) : undefined}
                      aria-pressed={selected}
                      onClick={() => onPick(item.id)}
                      className={cn(
                        "relative flex flex-col items-start gap-1 rounded-chip p-0.5 outline-offset-2",
                        selected && "ring-2 ring-ink",
                      )}
                    >
                      <span
                        className={cn(
                          "relative block rounded-chip border-2",
                          item.status === "candidate"
                            ? "border-dashed border-candidate/70"
                            : "border-transparent",
                          score?.below && "border-solid border-danger",
                        )}
                      >
                        <RefImage asset={item.asset} alt="" height={STRIP_HEIGHT} srcOf={srcOf} />
                        {item.status === "approved" && (
                          <span className="absolute right-1 bottom-1 flex size-4 items-center justify-center rounded-full bg-approved text-canvas">
                            <Check aria-hidden="true" className="size-3" />
                          </span>
                        )}
                        {item.is_anchor && (
                          <span className="absolute top-1 left-1 inline-flex items-center gap-0.5 rounded-chip bg-candidate px-1 text-[10px] font-semibold text-canvas uppercase">
                            <Anchor aria-hidden="true" className="size-2.5" />
                            Officielle
                          </span>
                        )}
                        {score && (
                          <span
                            className={cn(
                              "absolute top-1 right-1 rounded-chip bg-canvas/80 px-1 text-[10px] tabular-nums",
                              score.below ? "text-danger" : "text-ink",
                            )}
                          >
                            {formatScore(score.identity)}
                          </span>
                        )}
                      </span>
                      <span className="max-w-28 truncate text-[0.6875rem] text-ink-muted">
                        {referenceLabel(item).replace(/^[^·]+· /, "")}
                      </span>
                      <span className="sr-only">
                        {item.status === "approved" ? ", approuvée" : ", à valider"}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </section>
  );
}

/**
 * Checks the capsule (coverage, identity, manifest): a paid call when references have no
 * vector yet, so its estimate shows first and a confirmation is asked above the threshold.
 */
export function MeasureButton({
  entityId,
  label,
  unmeasuredLabel,
  testId,
  quiet,
}: {
  entityId: string;
  label: string;
  /** The label when no embedder is configured: the check then gives no score (ST-17). */
  unmeasuredLabel?: string;
  testId: string;
  /** Not the main action of the screen. */
  quiet?: boolean;
}) {
  const estimate = useBuildEstimate(entityId);
  const build = useBuildCapsule(entityId);
  const busy = useCapsuleBusy();
  const [confirming, setConfirming] = useState(false);
  const send = (usd: number | null) => build.mutate(usd, { onSettled: () => setConfirming(false) });
  return (
    <div className="flex flex-col items-end gap-1">
      <LaunchButton
        label={estimate.data?.model === null && unmeasuredLabel ? unmeasuredLabel : label}
        testId={testId}
        quiet={quiet}
        free={estimate.data?.model === null}
        estimate={estimate.data}
        estimating={estimate.isFetching || (busy && !build.isPending)}
        disabledReason={estimate.isError ? estimate.error.message : null}
        launching={build.isPending}
        confirming={confirming}
        onRequest={() => (estimate.data?.requires_confirmation ? setConfirming(true) : send(null))}
        onConfirm={(usd) => send(usd)}
        onCancel={() => setConfirming(false)}
      />
      {build.isError && (
        <span role="alert" className="text-xs text-danger">
          La vérification a échoué : {build.error.message}
        </span>
      )}
    </div>
  );
}

/** The board of an entity, with its data and decisions. `onlyWhenCandidates` hides it when
 * nothing waits (the library sheet shows the approved references in its gallery). */
export function EntityReferences({
  entityId,
  keyboard,
  onlyWhenCandidates = false,
}: {
  entityId: string;
  keyboard: boolean;
  onlyWhenCandidates?: boolean;
}) {
  const board = useCapsuleBoard(entityId);
  const build = useLastBuild(entityId);
  const estimate = useBuildEstimate(entityId);
  const approve = useApproveReference();
  const retire = useRetireReference();
  const [picked, setPicked] = useState<string | null>(null);
  const items = board.data ?? [];

  if (board.isPending) return <p className="text-sm text-ink-muted">Chargement des références…</p>;
  if (board.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Impossible de charger les références : {board.error.message}
      </p>
    );
  }
  if (onlyWhenCandidates && reviewQueue(items).length === 0) return null;

  const decided = (id: string) => () => setPicked(nextCandidate(items, id));
  const failure = approve.error ?? retire.error;
  return (
    <ReferenceBoard
      items={items}
      build={build.data ?? null}
      threshold={estimate.data?.identity_threshold ?? FALLBACK_THRESHOLD}
      picked={picked}
      onPick={setPicked}
      keyboard={keyboard}
      busy={approve.isPending || retire.isPending}
      error={failure ? `La décision n’est pas enregistrée : ${failure.message}` : null}
      measured={estimate.data ? estimate.data.model !== null : true}
      analysis={(item, officials) => (
        <IdentityAnalysis
          entityId={entityId}
          assetId={item.asset.id}
          disabledReason={
            officials === 0
              ? "Aucune autre référence approuvée : Claude n’a rien à comparer."
              : item.asset.kind !== "image"
                ? "Seule une image se compare."
                : null
          }
        />
      )}
      actions={
        <MeasureButton
          entityId={entityId}
          label="Mesurer l’identité"
          unmeasuredLabel="Vérifier la capsule (sans score)"
          testId="measure-identity"
        />
      }
      onApprove={(item) =>
        approve.mutate({ itemId: item.id, anchor: false }, { onSuccess: decided(item.id) })
      }
      onAnchor={(item) =>
        approve.mutate({ itemId: item.id, anchor: true }, { onSuccess: decided(item.id) })
      }
      onReject={(item, reason) =>
        retire.mutate({ itemId: item.id, reason }, { onSuccess: decided(item.id) })
      }
    />
  );
}
