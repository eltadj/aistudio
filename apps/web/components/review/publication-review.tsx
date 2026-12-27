"use client";

import { ArrowRight, Check, RotateCcw } from "lucide-react";
import Link from "next/link";
import { MediaCard } from "@/components/media/media-card";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { NETWORK_NAMES, VISIBILITY, problemWords } from "@/lib/distribution";
import { type CardDecision, useDecideCard, useRemoveCard } from "@/lib/distribution-queries";
import { assetMedia } from "@/lib/lab";
import { type ReviewOf, reviewHref, reviewTitle } from "@/lib/review";
import { Decision, type Walk } from "./decision";
import { type Position, ReviewHeader, ReviewShell } from "./review-parts";

type Item = ReviewOf<"publication">;

/** A post that did not leave, or that may be online: what happened, and the way on. */
export function PublicationReview({
  item,
  now,
  position,
  walk,
  busy,
  error,
  srcOf = assetContentUrl,
  onDecide,
  onRemove,
}: {
  item: Item;
  now: number;
  position?: Position;
  walk: Walk;
  busy: boolean;
  error: string | null;
  srcOf?: (assetId: string) => string;
  onDecide: (decision: CardDecision) => void;
  onRemove: () => void;
}) {
  const card = item.publication;
  const network = NETWORK_NAMES[card.network];
  const words = problemWords(card);
  const asked = card.state === "attention";
  const href = reviewHref(item, undefined)!;
  // An access may have come back since: only what is wrong with the card itself holds it.
  const missing = card.refusals.find((r) => r.field !== "account")?.message ?? null;
  const again = `Renvoyer maintenant sur ${network}, compte ${card.account.name}, visibilité ${VISIBILITY[card.visibility].toLowerCase()} ?`;
  return (
    <ReviewShell
      id={item.id}
      kind="publication"
      label={asked ? "Envoi à vérifier" : "Envoi qui n’est pas parti"}
      picture={
        <MediaCard
          item={{
            ...assetMedia(card.file, `Vidéo pour ${network}`),
            src: srcOf(card.file.id),
            thumbSrc: item.thumbnail_asset_id ? srcOf(item.thumbnail_asset_id) : null,
          }}
          width={220}
          height={320}
        />
      }
      header={
        <ReviewHeader
          title={reviewTitle(item)}
          asks={asked ? "Envoi à vérifier" : "Envoi qui n’est pas parti"}
          href={href}
          since={item.since}
          now={now}
          position={position}
        />
      }
    >
      <div
        data-testid="inbox-publication"
        data-error={card.problem?.error}
        className="flex flex-col gap-1"
      >
        <p className="font-medium">{words.title}</p>
        <p className="max-w-prose text-sm text-ink-muted">{words.hint}</p>
        <p className="mt-2 text-sm">
          {card.account.name}, {card.format}
        </p>
        <p className="line-clamp-3 max-w-prose text-sm whitespace-pre-wrap text-ink-muted">
          {card.title || card.body}
        </p>
        {card.problem?.said && (
          <details className="text-xs text-ink-muted">
            <summary className="cursor-pointer select-none">Détails techniques</summary>
            <p className="mt-1 font-mono break-words">{card.problem.said}</p>
          </details>
        )}
      </div>
      <Decision
        walk={walk}
        busy={busy}
        error={error}
        approve={
          asked
            ? {
                label: "C’est en ligne",
                icon: <Check aria-hidden="true" />,
                testId: "publication-online",
                onApprove: () => onDecide({ kind: "resolve", id: card.id, online: true }),
              }
            : {
                label: "Renvoyer maintenant",
                icon: <RotateCcw aria-hidden="true" />,
                testId: "publication-retry",
                blocked: missing,
                confirm: again,
                onApprove: () => onDecide({ kind: "retry", id: card.id }),
              }
        }
      >
        {asked ? (
          <Button
            variant="outline"
            disabled={busy || missing !== null}
            onClick={() => onDecide({ kind: "resolve", id: card.id, online: false })}
          >
            Ce n’y est pas, renvoyer
          </Button>
        ) : (
          <Button variant="outline" disabled={busy} onClick={onRemove}>
            Ne pas diffuser ici
          </Button>
        )}
        <Button asChild variant="ghost">
          <Link href={href}>
            Ouvrir la carte
            <ArrowRight aria-hidden="true" />
          </Link>
        </Button>
      </Decision>
    </ReviewShell>
  );
}

export function PublicationReviewConnected({
  item,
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
  const decide = useDecideCard();
  const remove = useRemoveCard(item.episode.id);
  const network = NETWORK_NAMES[item.publication.network];
  const shown = () => undefined; // the error is on the item
  return (
    <PublicationReview
      item={item}
      now={now}
      position={position}
      walk={walk}
      busy={decide.isPending || remove.isPending}
      error={(decide.error ?? remove.error)?.message ?? null}
      onDecide={(decision) =>
        void decide.mutateAsync(decision).then(() => {
          onDone(
            decision.kind === "resolve" && decision.online
              ? `${network} : noté comme en ligne`
              : `${network} : le studio renvoie la vidéo`,
          );
        }, shown)
      }
      onRemove={() =>
        void remove.mutateAsync(item.id).then(() => {
          onDone(`${network} : cet envoi est mis de côté`);
        }, shown)
      }
    />
  );
}
