"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { FlaskConical, LoaderCircle, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type NetworkRules,
  type Publication,
  type SentFile,
  VISIBILITY,
  fileText,
  formatWhen,
  refusalWords,
} from "@/lib/distribution";
import { NetworkMark } from "./network-mark";

/** Everything that would leave, exactly: the account, the video, the words, who sees it and
 * when. What is unticked stays a card; what lacks something is named with why. */
export function SendReview({
  cards,
  networks,
  files,
  played,
  saving,
  pending,
  error,
  srcOf = assetContentUrl,
  onSend,
}: {
  /** The cards not confirmed yet. */
  cards: readonly Publication[];
  networks: readonly NetworkRules[];
  files: readonly SentFile[];
  /** No real network is behind this studio. */
  played: boolean;
  /** A change is not saved yet: what is read would not be what leaves. */
  saving: boolean;
  pending: boolean;
  error: string | null;
  srcOf?: (assetId: string) => string;
  onSend: (cards: Publication[]) => void;
}) {
  const [without, setWithout] = useState<ReadonlySet<string>>(new Set());
  const ready = cards.filter((c) => c.refusals.length === 0);
  const missing = cards.filter((c) => c.refusals.length > 0);
  const chosen = ready.filter((c) => !without.has(c.id));
  const rules = (c: Publication) => networks.find((n) => n.id === c.network);
  const nameOf = (c: Publication) => rules(c)?.label ?? c.network;
  const toggle = (id: string) =>
    setWithout((all) => {
      const next = new Set(all);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  const later = chosen.length > 0 && chosen.every((c) => c.due_at);
  const n = chosen.length;
  return (
    <div className="flex min-h-0 flex-col gap-4">
      <div
        tabIndex={0}
        role="region"
        aria-label="Ce qui part"
        className="flex min-h-0 flex-col gap-4 overflow-y-auto p-0.5"
      >
        {missing.length > 0 && (
          <section
            aria-label="Ne partent pas"
            className="rounded-chip bg-candidate-soft px-3 py-2.5 text-sm"
            data-testid="send-missing"
          >
            <h3 className="font-medium">Ne partent pas encore</h3>
            <ul className="mt-1 flex flex-col gap-1 text-ink-muted">
              {missing.map((c) => (
                <li key={c.id}>{refusalWords(c)}</li>
              ))}
            </ul>
          </section>
        )}
        <ul className="flex flex-col divide-y divide-line">
          {ready.map((c) => {
            const file = files.find((f) => f.key === c.file_key);
            const image = c.thumbnail?.id ?? c.file.thumbnail_asset_id;
            return (
              <li
                key={c.id}
                data-testid="send-line"
                data-network={c.network}
                className="flex gap-4 py-4 first:pt-0"
              >
                <input
                  type="checkbox"
                  aria-label={`Diffuser sur ${nameOf(c)}, ${c.account.name}`}
                  checked={!without.has(c.id)}
                  onChange={() => toggle(c.id)}
                  className="mt-1.5 self-start accent-ink"
                />
                <Thumb
                  src={image ? srcOf(image) : null}
                  alt=""
                  seed={c.id}
                  ratio={String((c.file.width ?? 9) / (c.file.height ?? 16))}
                  label=""
                  className="w-14 shrink-0 self-start"
                />
                <div className="flex min-w-0 flex-1 flex-col gap-1.5 text-sm">
                  <p className="flex items-center gap-2 font-semibold">
                    <NetworkMark network={c.network} className="size-6 text-[0.625rem]" />
                    {nameOf(c)}
                    <span className="font-normal">{c.account.name}</span>
                  </p>
                  {rules(c)?.title ? <p className="font-medium">{c.title}</p> : null}
                  <p className="max-h-32 overflow-y-auto whitespace-pre-wrap" tabIndex={0}>
                    {c.body || <span className="text-ink-muted">Sans texte</span>}
                  </p>
                  {c.tags.length > 0 && (
                    <p className="text-xs text-ink-muted">Mots-clés : {c.tags.join(", ")}</p>
                  )}
                  <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs">
                    <Line term="Vidéo">
                      {file ? fileText(file) : c.file_key}
                      {c.format !== "Vidéo" && `, publiée en ${c.format}`}
                    </Line>
                    <Line term="Visibilité">{VISIBILITY[c.visibility]}</Line>
                    <Line term="Départ">
                      {c.due_at ? formatWhen(c.due_at) : "Dès que vous confirmez"}
                    </Line>
                    <Line term="Déclarations">
                      {[
                        c.ai_generated ? "Faite avec l’IA" : "Non déclarée comme faite avec l’IA",
                        c.made_for_kids !== null &&
                          (c.made_for_kids
                            ? "conçue pour les enfants"
                            : "pas conçue pour les enfants"),
                      ]
                        .filter(Boolean)
                        .join(", ")}
                    </Line>
                  </dl>
                </div>
              </li>
            );
          })}
        </ul>
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          Rien n’est parti : {error}
        </p>
      )}
      <div className="flex flex-wrap items-center justify-end gap-3 border-t border-line pt-4">
        <p className="flex min-w-52 flex-1 items-center gap-2 text-sm text-ink-muted">
          {played ? (
            <>
              <FlaskConical aria-hidden="true" className="size-4 shrink-0" />
              Réseaux d’essai : rien ne part vraiment.
            </>
          ) : (
            "Une publication en ligne ne se retire que depuis son réseau."
          )}
        </p>
        <DialogPrimitive.Close asChild>
          <Button variant="ghost">Relire les cartes</Button>
        </DialogPrimitive.Close>
        <Button
          size="lg"
          data-testid="confirm-send"
          disabled={n === 0 || saving || pending}
          onClick={() => onSend(chosen)}
        >
          {pending && <LoaderCircle aria-hidden="true" className="motion-safe:animate-spin" />}
          {saving
            ? "Enregistrement…"
            : `${later ? "Programmer" : "Diffuser"} sur ${n} compte${n > 1 ? "s" : ""}`}
        </Button>
      </div>
    </div>
  );
}

function Line({ term, children }: { term: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-muted">{term}</dt>
      <dd>{children}</dd>
    </>
  );
}

export function SendDialog({
  open,
  onOpenChange,
  ...review
}: { open: boolean; onOpenChange: (open: boolean) => void } & Parameters<typeof SendReview>[0]) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-canvas/80" />
        <DialogPrimitive.Content
          data-testid="send-dialog"
          aria-describedby={undefined}
          className="fixed top-1/2 left-1/2 z-50 flex max-h-[min(90vh,56rem)] w-[min(94vw,46rem)] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 rounded-card border border-line bg-panel p-6 text-ink shadow-xl shadow-black/40 outline-none"
        >
          <header className="flex items-start justify-between gap-3">
            <div>
              <DialogPrimitive.Title className="text-lg font-semibold">
                Diffuser l’épisode
              </DialogPrimitive.Title>
              <p className="text-sm text-ink-muted">
                Voici exactement ce qui part, et vers quels comptes.
              </p>
            </div>
            <DialogPrimitive.Close asChild>
              <Button variant="ghost" size="icon-xs" aria-label="Fermer">
                <X aria-hidden="true" />
              </Button>
            </DialogPrimitive.Close>
          </header>
          <SendReview {...review} />
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
