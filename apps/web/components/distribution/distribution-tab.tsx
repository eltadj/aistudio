"use client";

import { FlaskConical, LoaderCircle, Plus, RectangleHorizontal, Undo2 } from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";
import { NextBar } from "@/components/lab/journey/journey-rail";
import { NextButton, NextSlot } from "@/components/lab/journey/next-slot";
import { PaidButton } from "@/components/lab/paid-button";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  ACCOUNTS_HREF,
  type Account,
  type Distribution,
  type EpisodeDistribution,
  NETWORK_NAMES,
  type Publication,
  type SentFile,
  distributionNext,
  fileText,
  isEditable,
} from "@/lib/distribution";
import {
  useAddCard,
  useDecideCard,
  useDistribution,
  useEditCard,
  useEpisodeDistribution,
  useMakeWide,
  usePrepareCards,
  useRemoveCard,
  useSavingCards,
  useSendCards,
  useWordsEstimate,
  useWriteWords,
} from "@/lib/distribution-queries";
import type { Episode } from "@/lib/episode";
import { assetMedia } from "@/lib/lab";
import { toast } from "@/lib/toast";
import { useNow } from "@/lib/use-now";
import { useViewer } from "@/lib/viewer";
import { cn } from "@/lib/utils";
import { FIELD, WhenField } from "./publication-fields";
import { PublicationCard } from "./publication-card";
import { SendDialog } from "./send-dialog";

type FormerWords = Record<string, Pick<Publication, "title" | "body" | "tags">>;

/** Tab « Diffusion » (D-07, ADR 0025): the published episode sent to the creator's accounts. The
 * cards are prepared and changed freely; one confirmation sends exactly what it shows; each post
 * is then followed, and mended, on its own. */
export function DistributionTab({
  episode,
  anotherHref,
}: {
  episode: Episode;
  anotherHref: string;
}) {
  const query = useEpisodeDistribution(episode.id);
  const networks = useDistribution();
  if (query.isError || networks.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        La diffusion ne se charge pas : {(query.error ?? networks.error)?.message}{" "}
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void query.refetch();
            void networks.refetch();
          }}
        >
          Réessayer
        </Button>
      </p>
    );
  }
  if (!query.data || !networks.data) {
    return (
      <div
        role="status"
        aria-label="Chargement de la diffusion"
        className="h-72 max-w-6xl animate-pulse rounded-card bg-panel"
      />
    );
  }
  return (
    <Cards
      episodeId={episode.id}
      data={query.data}
      networks={networks.data}
      anotherHref={anotherHref}
    />
  );
}

function Cards({
  episodeId,
  data,
  networks,
  anotherHref,
}: {
  episodeId: string;
  data: EpisodeDistribution;
  networks: Distribution;
  anotherHref: string;
}) {
  const now = useNow();
  const prepare = usePrepareCards(episodeId);
  const add = useAddCard(episodeId);
  const wide = useMakeWide(episodeId);
  const send = useSendCards(episodeId);
  const edit = useEditCard(episodeId);
  const remove = useRemoveCard(episodeId);
  const decide = useDecideCard();
  const saving = useSavingCards(episodeId) > 0;
  const [reading, setReading] = useState(false);
  const [former, setFormer] = useState<FormerWords | null>(null);
  const [writing, setWriting] = useState(false);
  const open = useViewer(
    data.cards.map((c) => assetMedia(c.file, `Vidéo pour ${NETWORK_NAMES[c.network]}`, c.id)),
  );
  const played = networks.services.some((s) => s.played);
  const next = distributionNext(data);
  const editable = data.cards.filter(isEditable);
  const drafts = data.cards.filter((c) => c.state === "draft");
  const editAll = (
    changesOf: (card: Publication) => Parameters<typeof edit.mutate>[0]["changes"],
  ) => editable.forEach((c) => edit.mutate({ id: c.id, changes: changesOf(c) }));

  /** What went wrong with this card, last: a change, or a decision. */
  const errorOf = (id: string): string | null => {
    if (edit.isError && edit.variables.id === id) return edit.error.message;
    if (decide.isError && decide.variables.id === id) return decide.error.message;
    if (remove.isError && remove.variables === id) return remove.error.message;
    return null;
  };
  const busyWith = (id: string) =>
    (decide.isPending && decide.variables.id === id) ||
    (remove.isPending && remove.variables === id) ||
    send.isPending;
  const error = prepare.error ?? add.error ?? wide.error;
  return (
    <div className="flex max-w-6xl flex-col gap-5" data-testid="distribution">
      {played && (
        <p className="flex items-center gap-2 text-sm text-ink-muted" data-testid="played">
          <FlaskConical aria-hidden="true" className="size-4 shrink-0" />
          Réseaux d’essai : rien ne part vraiment depuis ce studio.
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error.message}
        </p>
      )}
      {data.cards.length === 0 ? (
        <Start data={data} networks={networks} />
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-x-8 gap-y-4">
            {editable.length > 1 && (
              <WhenField
                label="Départ, pour toutes les cartes à relire"
                dueAt={sharedHour(editable)}
                now={now}
                disabled={writing || send.isPending}
                onChange={(due_at) => editAll(() => ({ due_at }))}
              />
            )}
            <div className="ml-auto flex flex-wrap items-center gap-2">
              {former && (
                <Button
                  variant="ghost"
                  size="sm"
                  data-testid="former-words"
                  onClick={() => {
                    editable.forEach((c) => {
                      if (former[c.id]) edit.mutate({ id: c.id, changes: former[c.id]! });
                    });
                    setFormer(null);
                  }}
                >
                  <Undo2 aria-hidden="true" />
                  Reprendre les textes d’avant
                </Button>
              )}
              {editable.length > 0 && (
                <WriteWords
                  episodeId={episodeId}
                  cards={editable}
                  saving={saving}
                  onWriting={setWriting}
                  onWritten={setFormer}
                />
              )}
              <WideVersion
                files={data.files}
                pending={wide.isPending}
                onMake={() => wide.mutate(undefined)}
              />
              <AddDestination
                data={data}
                networks={networks}
                pending={add.isPending}
                onAdd={(account_id, file_key) => add.mutate({ account_id, file_key })}
              />
            </div>
          </div>
          <ul className="flex flex-col gap-4">
            {data.cards.map((card, i) => (
              <li key={card.id}>
                <PublicationCard
                  card={card}
                  rules={networks.networks.find((n) => n.id === card.network)!}
                  files={data.files}
                  now={now}
                  busy={busyWith(card.id)}
                  locked={writing}
                  error={errorOf(card.id)}
                  onOpen={() => open(i)}
                  actions={{
                    onEdit: (changes) => edit.mutate({ id: card.id, changes }),
                    onRemove: () => remove.mutate(card.id),
                    onCancel: () => decide.mutate({ kind: "cancel", id: card.id }),
                    onRetry: () => decide.mutate({ kind: "retry", id: card.id }),
                    onResolve: (online, url) =>
                      decide.mutate({ kind: "resolve", id: card.id, online, url }),
                    onAgain: () =>
                      add.mutate({
                        account_id: card.account.id,
                        file_key: card.file_key as SentFile["key"],
                        again: true,
                      }),
                  }}
                />
              </li>
            ))}
          </ul>
        </>
      )}
      {next.action && (
        <NextSlot>
          {next.action === "connect" ? (
            <NextButton asChild>
              <Link href={ACCOUNTS_HREF} data-testid="connect-accounts">
                Connecter mes comptes
              </Link>
            </NextButton>
          ) : next.action === "prepare" ? (
            <NextButton
              data-testid="prepare-cards"
              disabled={prepare.isPending}
              onClick={() => prepare.mutate(undefined)}
            >
              {prepare.isPending ? "Préparation…" : "Préparer les envois"}
            </NextButton>
          ) : next.action === "review" ? (
            <NextButton
              data-testid="review-send"
              disabled={next.blocked || writing}
              title={next.blocked ? next.left : undefined}
              onClick={() => {
                send.reset();
                setReading(true);
              }}
            >
              Relire et diffuser
            </NextButton>
          ) : (
            <NextButton asChild>
              <Link href={anotherHref} data-testid="episode-another">
                Créer l’épisode suivant
              </Link>
            </NextButton>
          )}
        </NextSlot>
      )}
      <SendDialog
        open={reading}
        onOpenChange={setReading}
        cards={drafts}
        networks={networks.networks}
        files={data.files}
        played={played}
        saving={saving}
        pending={send.isPending}
        error={send.error?.message ?? null}
        onSend={(cards) =>
          send.mutate(cards, {
            onSuccess: () => {
              setReading(false);
              toast(
                cards.length > 1 ? `${cards.length} envois confirmés` : "Envoi confirmé",
                "success",
              );
            },
          })
        }
      />
    </div>
  );
}

/** The hour every card has, or none when they differ. */
function sharedHour(cards: readonly Publication[]): string | null {
  const hours = new Set(cards.map((c) => c.due_at));
  return hours.size === 1 ? cards[0]!.due_at : null;
}

/** Before the first card: where the episode can go. */
function Start({ data, networks }: { data: EpisodeDistribution; networks: Distribution }) {
  return (
    <section
      data-testid="distribution-start"
      className="flex max-w-3xl flex-col gap-3 rounded-card border border-line bg-panel p-6"
    >
      <h2 className="text-lg font-semibold">
        {data.without.length ? "Sur quels comptes ?" : "Où l’épisode peut partir"}
      </h2>
      {data.without.length > 0 ? (
        <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
          {data.without.map((a) => (
            <li key={a.id}>
              <span className="font-medium">{NETWORK_NAMES[a.network]}</span>{" "}
              <span className="text-ink-muted">{a.name}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="max-w-prose text-sm text-ink-muted">
          {networks.accounts.length
            ? "Vos comptes demandent une nouvelle connexion avant de recevoir une vidéo."
            : "TikTok, Instagram, YouTube, Facebook et X peuvent recevoir vos épisodes directement. En attendant, les fichiers à publier vous-même sont dans l’onglet Export."}
        </p>
      )}
      {data.without.length > 0 && (
        <Link href={ACCOUNTS_HREF} className="self-start text-sm underline underline-offset-4">
          Gérer les comptes
        </Link>
      )}
    </section>
  );
}

/** Claude proposes the words of every card left to read, for a price said first. */
function WriteWords({
  episodeId,
  cards,
  saving,
  onWriting,
  onWritten,
}: {
  episodeId: string;
  cards: readonly Publication[];
  saving: boolean;
  onWriting: (writing: boolean) => void;
  onWritten: (former: FormerWords) => void;
}) {
  const ids = cards.map((c) => c.id);
  const estimate = useWordsEstimate(episodeId, ids);
  const write = useWriteWords(episodeId);
  return (
    <>
      {write.isError && (
        <p role="alert" className="text-sm text-danger">
          {write.error.message}
        </p>
      )}
      <PaidButton
        quiet
        label={write.isPending ? "Claude écrit…" : "Écrire les textes avec Claude"}
        testId="write-words"
        estimate={estimate}
        blocked={saving ? "Vos changements s’enregistrent" : null}
        pending={write.isPending}
        onLaunch={(usd) => {
          const before = Object.fromEntries(
            cards.map(({ id, title, body, tags }) => [id, { title, body, tags }]),
          );
          onWriting(true);
          write.mutate(
            { cards: ids, usd },
            { onSuccess: () => onWritten(before), onSettled: () => onWriting(false) },
          );
        }}
      />
    </>
  );
}

/** The horizontal version is made by the studio, once, for free. */
function WideVersion({
  files,
  pending,
  onMake,
}: {
  files: readonly SentFile[];
  pending: boolean;
  onMake: () => void;
}) {
  const wide = files.find((f) => f.key === "wide");
  if (!wide || wide.asset) return null;
  const making = wide.making || pending;
  return (
    <Button
      variant="outline"
      size="sm"
      data-testid="make-wide"
      disabled={making}
      title="L’image entière, sur un fond fait d’elle-même : rien n’est coupé. Gratuit."
      onClick={onMake}
    >
      {making ? (
        <LoaderCircle aria-hidden="true" className="motion-safe:animate-spin" />
      ) : (
        <RectangleHorizontal aria-hidden="true" />
      )}
      {making ? "Version 16:9 en préparation" : "Préparer une version 16:9"}
    </Button>
  );
}

/** One more card: an account that has none, or another video for one that has. */
function AddDestination({
  data,
  networks,
  pending,
  onAdd,
}: {
  data: EpisodeDistribution;
  networks: Distribution;
  pending: boolean;
  onAdd: (accountId: string, file: SentFile["key"]) => void;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const accounts: Account[] = networks.accounts.filter((a) => a.state === "connected");
  const [picked, setPicked] = useState<string | null>(null);
  const account =
    accounts.find((a) => a.id === picked) ??
    accounts.find((a) => data.without.some((w) => w.id === a.id)) ??
    accounts[0];
  const free = data.files.filter(
    (f) =>
      f.asset && !data.cards.some((c) => c.account.id === account?.id && c.file.id === f.asset!.id),
  );
  const [wanted, setWanted] = useState<SentFile["key"] | null>(null);
  const file = free.find((f) => f.key === wanted) ?? free[0];
  if (!account) return null;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" disabled={pending} data-testid="add-destination">
          <Plus aria-hidden="true" />
          Ajouter une carte
        </Button>
      </PopoverTrigger>
      <PopoverContent aria-label="Ajouter une carte" className="flex w-80 flex-col gap-3">
        <div>
          <label htmlFor={`${id}-account`} className="mb-1 block font-medium">
            Compte
          </label>
          <select
            id={`${id}-account`}
            value={account.id}
            onChange={(event) => setPicked(event.target.value)}
            className={cn(FIELD, "h-9")}
          >
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {NETWORK_NAMES[a.network]}, {a.name}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={`${id}-file`} className="mb-1 block font-medium">
            Vidéo
          </label>
          {file ? (
            <select
              id={`${id}-file`}
              value={file.key}
              onChange={(event) => setWanted(event.target.value as SentFile["key"])}
              className={cn(FIELD, "h-9")}
            >
              {free.map((f) => (
                <option key={f.key} value={f.key}>
                  {fileText(f)}
                </option>
              ))}
            </select>
          ) : (
            <p className="text-ink-muted">Ce compte a déjà une carte pour chaque vidéo.</p>
          )}
        </div>
        <Button
          disabled={!file || pending}
          data-testid="add-card"
          onClick={() => {
            if (!file) return;
            setOpen(false);
            onAdd(account.id, file.key);
          }}
        >
          Ajouter la carte
        </Button>
      </PopoverContent>
    </Popover>
  );
}

/** The bar at the foot of the tab: where the sending is; the tab puts its action in it. */
export function DistributionBar({ episodeId }: { episodeId: string }) {
  const query = useEpisodeDistribution(episodeId);
  const next = query.data ? distributionNext(query.data) : null;
  return (
    <NextBar
      next={{
        done: next?.done ?? "Épisode publié",
        left: next?.left ?? "",
      }}
    />
  );
}
