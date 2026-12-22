"use client";

import { Stamp } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { type CanonEvent, describeEvent } from "@/lib/canon";
import type { ChangeSet } from "@/lib/canon-entry";
import { useApproveChangeSet, useCanonEntry, useRejectChangeSet } from "@/lib/canon-queries";
import { kindName } from "@/lib/entity";
import { usePendingChangeSets } from "@/lib/start-queries";
import { toast } from "@/lib/toast";

/** Images shown of what would enter the canon. */
const SHOWN = 6;

/** The entity a change set creates, when it is a canon entry. */
export function createdBy(changeSet: Pick<ChangeSet, "ops">) {
  for (const op of changeSet.ops) {
    const event = op.event as CanonEvent | undefined;
    if (event?.type === "EntityCreated") {
      return { id: String(op.subject_id ?? ""), name: event.name, kind: event.kind };
    }
  }
  return null;
}

/** One proposal: what it is in images and words, then approve or refuse with a reason. */
export function CanonProposal({
  changeSet,
  images,
  busy,
  error,
  onApprove,
  onReject,
}: {
  changeSet: ChangeSet;
  /** Approved references that would go with it (URLs). */
  images: readonly string[];
  busy: boolean;
  error: string | null;
  onApprove: () => void;
  onReject: (reason: string) => void;
}) {
  const [refusing, setRefusing] = useState(false);
  const [reason, setReason] = useState("");
  const created = createdBy(changeSet);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (reason.trim()) onReject(reason.trim());
  };
  return (
    <article
      data-testid="canon-proposal"
      data-change-set-id={changeSet.id}
      className="flex flex-col gap-4 rounded-card bg-panel p-5"
    >
      <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-lg font-semibold">
          {created ? `${created.name} veut entrer au canon` : "Changement du canon"}
        </h2>
        <p className="text-sm text-ink-muted">
          {created && kindName(created.kind)}
          {changeSet.author_kind !== "human" && " · proposé par Claude"}
        </p>
      </header>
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
          {changeSet.ops.map((op, i) => (
            <li key={i}>{describeEvent(op.event as CanonEvent)}</li>
          ))}
        </ul>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          La décision n’est pas enregistrée : {error}
        </p>
      )}
      {refusing ? (
        <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
          <label className="flex min-w-60 flex-1 items-center gap-2 text-sm">
            Pourquoi ?
            <input
              value={reason}
              autoFocus
              onChange={(event) => setReason(event.target.value)}
              className="h-9 flex-1 rounded-chip border border-line-strong bg-canvas px-3 text-sm"
            />
          </label>
          <Button type="submit" variant="danger" disabled={busy || !reason.trim()}>
            Refuser
          </Button>
          <Button variant="ghost" onClick={() => setRefusing(false)}>
            Annuler
          </Button>
        </form>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={busy} onClick={onApprove} data-testid="approve-proposal">
            <Stamp aria-hidden="true" />
            Faire entrer au canon
          </Button>
          <Button variant="outline" disabled={busy} onClick={() => setRefusing(true)}>
            Refuser…
          </Button>
        </div>
      )}
    </article>
  );
}

function Connected({ changeSet }: { changeSet: ChangeSet }) {
  const created = createdBy(changeSet);
  const entry = useCanonEntry(created?.id);
  const approve = useApproveChangeSet();
  const reject = useRejectChangeSet();
  const images = (entry.data?.manifest?.items ?? [])
    .filter((i) => i.media === "image")
    .map((i) => assetContentUrl(i.asset_id));
  return (
    <CanonProposal
      changeSet={changeSet}
      images={images}
      busy={approve.isPending || reject.isPending}
      error={approve.error?.message ?? reject.error?.message ?? null}
      onApprove={() =>
        // Not `mutate`'s callback: the card leaves the queue before it would be called.
        void approve.mutateAsync(changeSet.id).then(
          (cs) =>
            cs.status === "applied"
              ? toast(created ? `${created.name} est au canon` : "Canon mis à jour")
              : toast("Le canon a changé entre-temps : la proposition est à refaire."),
          () => undefined, // shown on the card
        )
      }
      onReject={(reason) => reject.mutate({ changeSetId: changeSet.id, reason })}
    />
  );
}

/** « À valider », Canon (ST-21): what waits for a person before it enters the canon. */
export function CanonInbox() {
  const { universeId } = useFrame();
  const waiting = usePendingChangeSets(universeId);
  if (waiting.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Impossible de charger les propositions : {waiting.error.message}
      </p>
    );
  }
  if (!waiting.data) return <p className="text-sm text-ink-muted">Chargement…</p>;
  if (waiting.data.length === 0) {
    return (
      <p className="text-sm text-ink-muted" data-testid="canon-inbox-empty">
        Aucune entrée au canon n’attend votre accord.
      </p>
    );
  }
  return (
    <ul className="flex max-w-4xl flex-col gap-4">
      {waiting.data.map((cs) => (
        <li key={cs.id}>
          <Connected changeSet={cs} />
        </li>
      ))}
    </ul>
  );
}
