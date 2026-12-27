"use client";

import {
  CircleAlert,
  CircleCheck,
  Clock,
  ExternalLink,
  LoaderCircle,
  RotateCcw,
  Undo2,
} from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { MediaCard } from "@/components/media/media-card";
import { Zoomable } from "@/components/media/zoomable";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type CardTone,
  type NetworkRules,
  type Publication,
  type PublicationChanges,
  type SentFile,
  VISIBILITY,
  cardFollow,
  cardState,
  eventWords,
  fileText,
  isEditable,
  problemWords,
  tagsOf,
} from "@/lib/distribution";
import { usePublicationEvents } from "@/lib/distribution-queries";
import { formatAgo } from "@/lib/format";
import { assetMedia } from "@/lib/lab";
import { formatDuration } from "@/lib/media";
import { cn } from "@/lib/utils";
import { NetworkMark } from "./network-mark";
import { Choice, FIELD, Field, ThumbnailField, WhenField, useSaved } from "./publication-fields";

const TONES: Record<CardTone, string> = {
  calm: "border-line-strong bg-raised text-ink",
  busy: "border-line-strong bg-raised text-ink",
  good: "border-approved/40 bg-approved-soft text-approved",
  warn: "border-candidate/40 bg-candidate-soft text-candidate",
  bad: "border-danger/40 bg-danger-soft text-danger",
};

export function CardState({ card }: { card: Publication }) {
  const { label, tone } = cardState(card);
  const moving = card.state === "sending" || card.state === "sent";
  const Icon = { calm: null, busy: Clock, good: CircleCheck, warn: CircleAlert, bad: CircleAlert }[
    tone
  ];
  return (
    <span
      data-testid="publication-state"
      className={cn(
        "inline-flex h-6 shrink-0 items-center gap-1 rounded-chip border px-2 text-xs font-medium",
        TONES[tone],
      )}
    >
      {moving && tone === "busy" ? (
        <LoaderCircle aria-hidden="true" className="size-3 motion-safe:animate-spin" />
      ) : (
        Icon && <Icon aria-hidden="true" className="size-3" />
      )}
      {label}
    </span>
  );
}

/** What a person does with a card. */
export interface CardActions {
  onEdit: (changes: PublicationChanges) => void;
  onRemove: () => void;
  onCancel: () => void;
  onRetry: () => void;
  onResolve: (online: boolean, url?: string) => void;
  onAgain: () => void;
}

/** One exact video for one account (D-07): changed freely until it is confirmed, followed after,
 * mended on its own when its network says no. */
export function PublicationCard({
  card,
  rules,
  files,
  now,
  busy = false,
  locked = false,
  error = null,
  srcOf = assetContentUrl,
  onOpen,
  actions,
}: {
  card: Publication;
  rules: NetworkRules;
  files: readonly SentFile[];
  now: number;
  /** A decision about this card is on its way. */
  busy?: boolean;
  /** Its words are being written: nothing is typed meanwhile. */
  locked?: boolean;
  error?: string | null;
  srcOf?: (assetId: string) => string;
  onOpen?: () => void;
  actions: CardActions;
}) {
  const media = {
    ...assetMedia(card.file, `Vidéo pour ${rules.label}`),
    src: srcOf(card.file.id),
    thumbSrc: card.file.thumbnail_asset_id ? srcOf(card.file.thumbnail_asset_id) : null,
  };
  const account = card.refusals.find((r) => r.field === "account");
  const follow = (
    <>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Follow card={card} rules={rules} busy={busy} actions={actions} />
    </>
  );
  return (
    <article
      aria-label={`${rules.label}, ${card.account.name}`}
      data-testid="publication"
      data-network={card.network}
      data-state={card.state}
      data-round={card.round}
      className="flex flex-col gap-4 rounded-card border border-line bg-panel p-4"
    >
      <header className="flex flex-wrap items-center gap-3">
        <NetworkMark network={card.network} />
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold">
            {rules.label}
            <span className="ml-2 font-normal text-ink-muted">
              {card.format}
              {card.round > 1 && `, envoi n° ${card.round}`}
            </span>
          </h2>
          <p className="truncate text-sm text-ink-muted" data-testid="publication-account">
            {card.account.name}
          </p>
        </div>
        <CardState card={card} />
      </header>
      {account && (
        <p role="alert" className="text-sm text-danger" data-testid="refusal">
          {account.message}
        </p>
      )}
      <div className="flex flex-wrap items-start gap-5">
        <Zoomable
          label={`la vidéo pour ${rules.label}, ${formatDuration(card.file.duration_ms)}`}
          onOpen={() => onOpen?.()}
        >
          <MediaCard item={media} width={150} height={isEditable(card) ? 267 : 160} />
        </Zoomable>
        {isEditable(card) ? (
          <Editor
            card={card}
            rules={rules}
            files={files}
            now={now}
            disabled={busy || locked}
            srcOf={srcOf}
            onEdit={actions.onEdit}
          />
        ) : (
          <div className="flex min-w-0 flex-1 basis-72 flex-col gap-4">
            <Said card={card} rules={rules} files={files} />
            {follow}
          </div>
        )}
      </div>
      {isEditable(card) && follow}
      <History card={card} now={now} />
    </article>
  );
}

function Editor({
  card,
  rules,
  files,
  now,
  disabled,
  srcOf,
  onEdit,
}: {
  card: Publication;
  rules: NetworkRules;
  files: readonly SentFile[];
  now: number;
  disabled: boolean;
  srcOf: (assetId: string) => string;
  onEdit: (changes: PublicationChanges) => void;
}) {
  const id = useId();
  const title = useSaved(card.title, (text) => onEdit({ title: text }));
  const body = useSaved(card.body, (text) => onEdit({ body: text }));
  const tags = useSaved(card.tags.join(", "), (text) => onEdit({ tags: tagsOf(text) }));
  const why = (field: string) => card.refusals.find((r) => r.field === field)?.message ?? null;
  return (
    <div className="grid min-w-0 flex-1 basis-96 gap-x-8 gap-y-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="flex min-w-0 flex-col gap-4">
        {rules.title > 0 && (
          <Field
            id={`${id}-title`}
            label="Titre"
            text={title.value}
            limit={rules.title}
            problem={why("title")}
          >
            <input
              id={`${id}-title`}
              data-testid="publication-title"
              disabled={disabled}
              {...title}
              className={cn(FIELD, "h-9")}
            />
          </Field>
        )}
        <Field
          id={`${id}-text`}
          label={rules.title > 0 ? "Description" : "Texte"}
          text={body.value}
          limit={rules.text}
          problem={why("text")}
        >
          <textarea
            id={`${id}-text`}
            data-testid="publication-text"
            rows={6}
            disabled={disabled}
            {...body}
            className={cn(FIELD, "resize-y py-2 leading-relaxed")}
          />
        </Field>
        {rules.tags > 0 && (
          <Field
            id={`${id}-tags`}
            label="Mots-clés, séparés par des virgules"
            text={tagsOf(tags.value).join("")}
            limit={rules.tags}
            problem={why("tags")}
          >
            <input
              id={`${id}-tags`}
              data-testid="publication-tags"
              disabled={disabled}
              {...tags}
              className={cn(FIELD, "h-9")}
            />
          </Field>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-4">
        <Field id={`${id}-file`} label="Vidéo envoyée" problem={why("file")}>
          <select
            id={`${id}-file`}
            data-testid="publication-file"
            disabled={disabled}
            value={card.file_key}
            onChange={(event) => onEdit({ file_key: event.target.value })}
            className={cn(FIELD, "h-9")}
          >
            {files.map((f) => (
              <option key={f.key} value={f.key} disabled={!f.asset}>
                {fileText(f)}
                {f.asset ? "" : " (à préparer)"}
              </option>
            ))}
          </select>
        </Field>
        {rules.visibilities.length > 1 ? (
          <Field id={`${id}-seen`} label="Visibilité" problem={why("visibility")}>
            <select
              id={`${id}-seen`}
              data-testid="publication-visibility"
              disabled={disabled}
              value={card.visibility}
              onChange={(event) =>
                onEdit({ visibility: event.target.value as Publication["visibility"] })
              }
              className={cn(FIELD, "h-9")}
            >
              {rules.visibilities.map((v) => (
                <option key={v} value={v}>
                  {VISIBILITY[v]}
                </option>
              ))}
            </select>
          </Field>
        ) : (
          <p className="text-sm">
            <span className="font-medium">Visibilité</span>{" "}
            <span className="text-ink-muted">{VISIBILITY[card.visibility].toLowerCase()}</span>
          </p>
        )}
        {rules.asks_kids && (
          <div>
            <Choice
              label="Conçue pour les enfants ?"
              testId="publication-kids"
              disabled={disabled}
              value={card.made_for_kids === null ? null : card.made_for_kids ? "yes" : "no"}
              options={[
                { value: "no", label: "Non" },
                { value: "yes", label: "Oui" },
              ]}
              onChoose={(v) => onEdit({ made_for_kids: v === "yes" })}
            />
            {why("kids") && (
              <p className="mt-1.5 text-xs text-danger" data-testid="refusal">
                {why("kids")}
              </p>
            )}
          </div>
        )}
        <WhenField
          dueAt={card.due_at}
          now={now}
          disabled={disabled}
          problem={why("date")}
          onChange={(due_at) => onEdit({ due_at })}
        />
        {rules.thumbnail !== "none" && (
          <ThumbnailField
            key={card.file.id}
            card={card}
            network={rules.label}
            disabled={disabled}
            srcOf={srcOf}
            onChange={(thumbnail_at_s) => onEdit({ thumbnail_at_s })}
          />
        )}
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            data-testid="publication-ai"
            checked={card.ai_generated}
            disabled={disabled}
            onChange={(event) => onEdit({ ai_generated: event.target.checked })}
            className="mt-0.5 accent-ink"
          />
          <span>
            Déclarer une vidéo faite avec l’IA
            <span className="block text-xs text-ink-muted">
              Les réseaux le demandent pour ce genre d’images.
            </span>
          </span>
        </label>
        {rules.notes.map((note) => (
          <p key={note} className="text-xs text-ink-muted">
            {note}
          </p>
        ))}
      </div>
    </div>
  );
}

/** What was agreed to, once it can no longer be changed. */
function Said({
  card,
  rules,
  files,
}: {
  card: Publication;
  rules: NetworkRules;
  files: readonly SentFile[];
}) {
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm">
      {rules.title > 0 && <p className="font-medium">{card.title}</p>}
      {card.body && <p className="line-clamp-5 max-w-prose whitespace-pre-wrap">{card.body}</p>}
      <p className="text-xs text-ink-muted">
        {[
          files.find((f) => f.key === card.file_key)?.label,
          VISIBILITY[card.visibility],
          card.ai_generated && "Déclarée faite avec l’IA",
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
    </div>
  );
}

/** Where the post is, and what can be done with this one alone. */
function Follow({
  card,
  rules,
  busy,
  actions,
}: {
  card: Publication;
  rules: NetworkRules;
  busy: boolean;
  actions: CardActions;
}) {
  const [looking, setLooking] = useState(false);
  const [url, setUrl] = useState("");
  const id = useId();
  const stopped = card.state === "failed" || card.state === "attention";
  const words = stopped ? problemWords(card) : null;
  const follow = cardFollow(card);
  const row = (children: ReactNode) => (
    <div className="flex flex-wrap items-center gap-2">{children}</div>
  );
  if (card.state === "draft")
    return row(
      <Button variant="ghost" size="sm" disabled={busy} onClick={actions.onRemove}>
        Ne pas diffuser ici
      </Button>,
    );
  return (
    <div className="flex flex-col gap-3">
      {words && (
        <div
          role="alert"
          data-testid="publication-problem"
          data-error={card.problem?.error}
          className={cn(
            "rounded-chip px-3 py-2.5 text-sm",
            card.state === "failed" ? "bg-danger-soft" : "bg-candidate-soft",
          )}
        >
          <p className="font-medium">{words.title}</p>
          <p className="text-ink-muted">{words.hint}</p>
        </div>
      )}
      {follow && !stopped && (
        <p className="text-sm text-ink-muted" data-testid="publication-follow">
          {follow}
        </p>
      )}
      {card.state === "published" &&
        row(
          <>
            {card.url && (
              <Button asChild size="sm" variant="outline">
                <a href={card.url} target="_blank" rel="noreferrer" data-testid="publication-link">
                  <ExternalLink aria-hidden="true" />
                  Voir sur {rules.label}
                </a>
              </Button>
            )}
            <Button size="sm" variant="ghost" disabled={busy} onClick={actions.onAgain}>
              <RotateCcw aria-hidden="true" />
              Diffuser à nouveau
            </Button>
          </>,
        )}
      {card.cancellable &&
        row(
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            data-testid="cancel-publication"
            onClick={actions.onCancel}
          >
            <Undo2 aria-hidden="true" />
            Annuler l’envoi
          </Button>,
        )}
      {card.state === "failed" &&
        row(
          <>
            <Button
              size="sm"
              disabled={busy || card.refusals.some((r) => r.field !== "account")}
              data-testid="retry-publication"
              onClick={actions.onRetry}
            >
              <RotateCcw aria-hidden="true" />
              Renvoyer maintenant
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={actions.onRemove}>
              Ne pas diffuser ici
            </Button>
          </>,
        )}
      {card.state === "attention" &&
        (looking ? (
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              actions.onResolve(true, url.trim() || undefined);
            }}
          >
            <div className="min-w-64 flex-1">
              <label htmlFor={id} className="mb-1 block text-xs text-ink-muted">
                Son adresse, si vous l’avez
              </label>
              <input
                id={id}
                type="url"
                value={url}
                placeholder="https://"
                onChange={(event) => setUrl(event.target.value)}
                className={cn(FIELD, "h-8")}
              />
            </div>
            <Button size="sm" type="submit" disabled={busy}>
              Enregistrer
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setLooking(false)}>
              Retour
            </Button>
          </form>
        ) : (
          row(
            <>
              <Button size="sm" disabled={busy} onClick={() => setLooking(true)}>
                C’est en ligne
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => actions.onResolve(false)}
              >
                Ce n’y est pas, renvoyer
              </Button>
            </>,
          )
        ))}
    </div>
  );
}

/** The journal of a card and the service's own words, for who wants them. */
function History({ card, now }: { card: Publication; now: number }) {
  const [open, setOpen] = useState(false);
  const events = usePublicationEvents(card.id, open);
  if (card.state === "draft" && !card.confirmed_at) return null;
  const lines = (events.data ?? []).flatMap((e, i) => {
    const words = eventWords(e);
    return words ? [{ key: i, words, at: e.at }] : [];
  });
  return (
    <details
      className="text-xs text-ink-muted"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary className="cursor-pointer select-none">Historique et détails techniques</summary>
      <ol className="mt-2 flex flex-col gap-1" data-testid="publication-history">
        {lines.map((l) => (
          <li key={l.key}>
            {l.words}, {formatAgo(l.at, now)}
          </li>
        ))}
      </ol>
      {card.problem?.said && (
        <p className="mt-2 font-mono break-words" data-testid="publication-said">
          {card.problem.said}
        </p>
      )}
    </details>
  );
}
