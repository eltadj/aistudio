"use client";

import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Clapperboard,
  FlaskConical,
  Info,
  Stamp,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { Button } from "@/components/ui/button";
import {
  type CanonEntry,
  type CanonPhase,
  type LintLine,
  canonPhase,
  diffLines,
  entryEpisode,
  episodeLabel,
  gapsSentence,
  lintLines,
  proposeBlocked,
} from "@/lib/canon-entry";
import {
  useApproveChangeSet,
  useCanonEntry,
  useCanonize,
  useExperimentWith,
  useRejectChangeSet,
} from "@/lib/canon-queries";
import { useCapsuleBoard } from "@/lib/capsule-queries";
import { journeyWords } from "@/lib/journey-words";
import type { Exploration } from "@/lib/lab";
import type { Lifecycle } from "@/lib/lifecycle";
import { useGoldenRecord } from "@/lib/queries";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { NextButton, NextSlot } from "./next-slot";

/** Branch of the published canon; episode branches arrive with episodes (M5). */
const MAIN = "main";
/** What each kind of change is called on screen; the event's own name stays in the data. */
const OP_WORDS: Record<string, string> = {
  EntityCreated: "Création",
  CoreAttributeSet: "Trait permanent",
  SurfaceAttributeSet: "Trait",
  CapsuleVersionPublished: "Carte d’identité",
  OutfitChanged: "Tenue",
};
/** Reason recorded when « Modifier » takes the proposal back. */
export const EDIT_REASON = "Retour aux étapes pour modifier";

const LINT_ICON = { ok: Check, warning: AlertTriangle, error: X, info: Info } as const;
const LINT_TONE: Record<LintLine["tone"], string> = {
  ok: "text-approved",
  warning: "text-candidate",
  error: "text-danger",
  info: "text-ink-muted",
};

function LintList({ lines }: { lines: readonly LintLine[] }) {
  return (
    <ul data-testid="canon-lint" aria-label="Rapport de validation" className="flex flex-col gap-1">
      {lines.map((l, i) => {
        const Icon = LINT_ICON[l.tone];
        return (
          <li key={i} data-tone={l.tone} className="flex items-start gap-1.5 text-xs">
            <Icon aria-hidden="true" className={cn("mt-px size-3.5 shrink-0", LINT_TONE[l.tone])} />
            <span className={l.tone === "error" ? "text-danger" : "text-ink-muted"}>{l.text}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** The change set as a readable diff: what it creates, the attributes, the capsule version. */
function DiffCard({ entry, branch }: { entry: CanonEntry; branch: string }) {
  const cs = entry.change_set;
  const lines = diffLines(cs.ops, entry.manifest?.items.length, entry.wearer?.name);
  const gaps = gapsSentence(entry.gaps);
  return (
    <div
      data-testid="canon-diff"
      data-change-set-id={cs.id}
      data-status={cs.status}
      className="flex flex-col gap-3 rounded-chip border border-line bg-raised p-3"
    >
      <p className="text-sm">
        {branch === MAIN ? (
          "Proposition"
        ) : (
          <>
            Proposition sur <strong className="font-semibold">{branch}</strong>
          </>
        )}
        , à partir de :{" "}
        <strong className="font-semibold" data-testid="canon-start">
          {episodeLabel(entryEpisode(cs))}
        </strong>
        {cs.author_kind !== "human" && (
          <span className="ml-2 rounded-chip border border-claude/60 bg-claude-soft px-1.5 py-0.5 text-xs text-claude-ink">
            proposé par {cs.author}
          </span>
        )}
      </p>
      <ol className="flex flex-col gap-1 text-sm" aria-label="Ce qui change">
        {lines.map((l, i) => (
          <li key={i} data-testid="canon-op" data-type={l.type} className="flex gap-2">
            <span aria-hidden="true" className="text-approved">
              +
            </span>
            <span className="shrink-0 text-ink">{OP_WORDS[l.type] ?? l.type}</span>
            <span className="min-w-0 text-ink-muted">{l.detail}</span>
          </li>
        ))}
      </ol>
      <LintList lines={lintLines(cs)} />
      {gaps && <p className="text-xs text-ink-muted">{gaps}</p>}
    </div>
  );
}

/**
 * Steps 13 and 14 (docs/plan.md 17.7, S5): propose the canon entry, read the change set as a
 * diff with its lint report, approve it (a person, in every mode), or take it back. Then the
 * seal: the entity is in the canon, mentioned everywhere with its capsule version.
 */
export function CanonStepView({
  name,
  phase,
  lifecycle,
  entry,
  references,
  blocked,
  episode,
  onEpisode,
  capsuleVersion,
  busy,
  error,
  disabled,
  sheetHref,
  onPropose,
  onApprove,
  onReject,
  onEdit,
  onExperiment,
  onTestVideo,
  onBack,
  scene = false,
  wearer = null,
  wear = false,
  onWear,
}: {
  name: string;
  /** Who an outfit was made for (L2-02): they get it in their capsule. */
  wearer?: { name: string; inCanon: boolean } | null;
  /** They put it on from that episode. */
  wear?: boolean;
  onWear?: (wear: boolean) => void;
  /** A place or a prop: its last action is « Utiliser dans une scène » (ST-20). */
  scene?: boolean;
  phase: CanonPhase;
  lifecycle: Lifecycle;
  /** The last proposal (rejected, invalid, pending or applied), if any. */
  entry: CanonEntry | null;
  /** Approved references: the size of the capsule version it would publish. */
  references: number;
  /** Why it cannot be proposed yet. */
  blocked: string | null;
  episode: number;
  onEpisode: (episode: number) => void;
  capsuleVersion: number | null;
  /** The call running: "propose", "approve", "reject", "experiment". */
  busy: string | null;
  error: string | null;
  disabled: boolean;
  sheetHref: string;
  onPropose: () => void;
  onApprove: () => void;
  onReject: (reason: string) => void;
  onEdit: () => void;
  onExperiment: () => void;
  /** A new exploration open on a video with the character (ST-23); nothing is launched. */
  onTestVideo: () => void;
  onBack: () => void;
}) {
  const episodeId = useId();
  const reasonId = useId();
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const last = entry?.change_set;
  const title = phase === "done" ? `${name} est au canon` : `Faire entrer ${name} au canon`;

  return (
    <section
      aria-label={phase === "done" ? "Au canon" : "Entrée au canon"}
      data-testid="canon-step"
      data-phase={phase}
      className="flex flex-col gap-4 rounded-card border border-line bg-panel p-4"
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        <LifecycleBadge lifecycle={lifecycle} capsuleVersion={capsuleVersion} />
      </header>

      {phase === "propose" && (
        <div className="flex flex-col gap-3">
          {last && last.status === "rejected" && (
            <p className="text-xs text-ink-muted" data-testid="canon-rejected">
              La proposition précédente a été retirée ou rejetée : {name} est de nouveau un
              brouillon.
            </p>
          )}
          {last && (last.status === "invalid" || last.status === "conflicted") && (
            <div className="flex flex-col gap-1">
              <p className="text-xs text-danger">La proposition précédente n’a pas pu entrer :</p>
              <LintList lines={lintLines(last)} />
            </div>
          )}
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
            <label htmlFor={episodeId} className="flex items-center gap-2 text-sm">
              À partir de l’épisode
              <input
                id={episodeId}
                data-testid="canon-episode"
                type="number"
                min={0}
                step={1}
                value={episode}
                disabled={disabled || busy !== null}
                onChange={(e) => onEpisode(Math.max(0, Math.floor(Number(e.target.value) || 0)))}
                className="h-8 w-16 rounded-chip border border-line-strong bg-raised px-2 text-sm"
              />
              <span className="text-xs text-ink-muted">{episodeLabel(episode)}</span>
            </label>
            {wearer?.inCanon && (
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  data-testid="canon-wear"
                  checked={wear}
                  disabled={disabled || busy !== null}
                  onChange={(e) => onWear?.(e.target.checked)}
                />
                {wearer.name} la porte à partir de cet épisode
              </label>
            )}
          </div>
          <ul data-testid="canon-preview" className="flex flex-col gap-1 text-xs text-ink-muted">
            <li>{name} existe officiellement ; les mentions déjà écrites le suivent.</li>
            <li>Sa fiche fait foi dans toute l’histoire.</li>
            <li>
              Sa carte d’identité l’accompagne : {references} référence{references > 1 ? "s" : ""}{" "}
              approuvée
              {references > 1 ? "s" : ""}
            </li>
            {wearer && (
              <li data-testid="canon-wearer">
                {wearer.inCanon
                  ? `La carte d’identité de ${wearer.name} gagne cette tenue à partir de cet épisode ; avant, rien ne change.`
                  : `${wearer.name}, encore dans le Lab, gagne cette tenue dans ses références.`}
              </li>
            )}
          </ul>
          {blocked && (
            <p role="note" className="text-xs text-candidate" data-testid="canon-blocked">
              {blocked}
            </p>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button variant="outline" size="sm" onClick={onBack}>
              <ArrowLeft aria-hidden="true" />
              Revoir la carte d’identité
            </Button>
            <NextSlot>
              <div className="flex items-center gap-3">
                <span className="text-xs text-ink-muted">
                  Gratuit · une personne approuve ensuite
                </span>
                <NextButton
                  data-testid="propose-canon"
                  disabled={disabled || blocked !== null || busy !== null}
                  onClick={onPropose}
                >
                  <Stamp aria-hidden="true" />
                  {busy === "propose" ? "Proposition…" : "Proposer au canon"}
                </NextButton>
              </div>
            </NextSlot>
          </div>
        </div>
      )}

      {phase === "review" && entry && (
        <div className="flex flex-col gap-3">
          <DiffCard entry={entry} branch={entry.change_set.branch} />
          <p className="text-xs text-ink-muted">
            L’entrée au canon est une décision humaine, dans tous les modes. « Modifier » retire la
            proposition : {name} redevient un brouillon que les étapes peuvent changer.
          </p>
          {rejecting ? (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (reason.trim()) onReject(reason.trim());
              }}
            >
              <label htmlFor={reasonId} className="flex flex-1 flex-col gap-1 text-xs">
                Raison du rejet
                <input
                  id={reasonId}
                  data-testid="reject-reason"
                  value={reason}
                  autoFocus
                  onChange={(e) => setReason(e.target.value)}
                  className="h-8 rounded-chip border border-line-strong bg-raised px-2 text-sm"
                />
              </label>
              <Button
                type="submit"
                variant="danger"
                size="sm"
                data-testid="confirm-reject"
                disabled={!reason.trim() || busy !== null}
              >
                Rejeter la proposition
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setRejecting(false)}>
                Annuler
              </Button>
            </form>
          ) : (
            <div className="flex flex-wrap items-center justify-end gap-2">
              <Button
                variant="ghost"
                size="sm"
                data-testid="reject-canon"
                disabled={disabled || busy !== null}
                onClick={() => setRejecting(true)}
              >
                Rejeter
              </Button>
              <Button
                variant="outline"
                size="sm"
                data-testid="edit-canon"
                disabled={disabled || busy !== null}
                onClick={onEdit}
              >
                Modifier
              </Button>
              <NextSlot>
                <div className="flex items-center gap-3">
                  <span className="text-xs text-ink-muted">Gratuit</span>
                  <NextButton
                    data-testid="approve-canon"
                    disabled={disabled || busy !== null}
                    onClick={onApprove}
                  >
                    <Stamp aria-hidden="true" />
                    {busy === "approve" ? "Entrée au canon…" : "Approuver et faire entrer au canon"}
                  </NextButton>
                </div>
              </NextSlot>
            </div>
          )}
        </div>
      )}

      {phase === "done" && (
        <div data-testid="canon-done" className="flex flex-col gap-3">
          <div className="flex items-center gap-3 rounded-chip border border-canonical/40 bg-canonical-soft p-3">
            <Stamp aria-hidden="true" className="size-6 shrink-0 text-canonical" />
            <div className="min-w-0">
              <p className="text-sm font-semibold">
                {lifecycle === "canonical"
                  ? `${name} est au canon`
                  : `${name} est approuvé sur ${last?.branch ?? "sa branche"}`}
              </p>
              <p className="text-xs text-ink-muted">
                {capsuleVersion !== null && `Carte d’identité v${capsuleVersion}. `}
                Mentionnez @{name} partout. Le Lab ne le modifie plus directement : chaque essai
                part d’un nouveau brouillon.
              </p>
            </div>
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="outline" asChild>
              <Link href={sheetHref} data-testid="open-sheet">
                Ouvrir la fiche
              </Link>
            </Button>
            {!scene && (
              <Button
                variant="outline"
                data-testid="experiment-with"
                disabled={busy !== null}
                onClick={onExperiment}
              >
                <FlaskConical aria-hidden="true" />
                Expérimenter avec {name}
              </Button>
            )}
            <NextSlot>
              {scene ? (
                <NextButton
                  data-testid="use-in-scene"
                  disabled={busy !== null}
                  onClick={onExperiment}
                >
                  <Clapperboard aria-hidden="true" />
                  Utiliser dans une scène
                </NextButton>
              ) : (
                <NextButton data-testid="test-video" disabled={busy !== null} onClick={onTestVideo}>
                  <Clapperboard aria-hidden="true" />
                  Préparer une vidéo test
                </NextButton>
              )}
            </NextSlot>
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </section>
  );
}

/** Steps 13 and 14, connected: the entity, its last proposal, its approved references. */
export function CanonStep({
  exploration,
  universeSlug,
  disabled,
  onDone,
  onBack,
}: {
  exploration: Exploration;
  universeSlug: string;
  disabled: boolean;
  /** After the approval: step 14. */
  onDone: () => void;
  onBack: () => void;
}) {
  const router = useRouter();
  const entityId = exploration.entity_id ?? undefined;
  const record = useGoldenRecord(entityId);
  const entry = useCanonEntry(entityId);
  const board = useCapsuleBoard(entityId);
  const canonize = useCanonize(entityId);
  const approve = useApproveChangeSet();
  const reject = useRejectChangeSet();
  const experiment = useExperimentWith(exploration.universe_id);
  const words = journeyWords(exploration.kind);
  const scene = words.then === "scene";
  const [episode, setEpisode] = useState(0);
  const [wear, setWear] = useState(false);
  const wearerId = exploration.brief.wearer_id ?? undefined;
  const wearer = useGoldenRecord(wearerId).data?.entity;

  if (!entityId) {
    return (
      <p className="rounded-card border border-dashed border-line p-6 text-sm text-ink-muted">
        Cette exploration ne travaille sur aucune entité.
      </p>
    );
  }
  if (record.isError || entry.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Impossible de lire l’entrée au canon : {(record.error ?? entry.error)?.message}
      </p>
    );
  }
  if (!record.data || entry.isPending) {
    return <div aria-busy="true" className="h-40 animate-pulse rounded-card bg-raised" />;
  }
  const entity = record.data.entity;
  const lifecycle = entity.lifecycle as Lifecycle;
  const current = entry.data ?? null;
  const phase = canonPhase(lifecycle, current);
  const references = (board.data ?? []).filter((i) => i.status === "approved").length;
  const capsuleVersion =
    lifecycle === "canonical" ? (record.data.state.capsule_version ?? null) : null;
  const failure = canonize.error ?? approve.error ?? reject.error ?? experiment.error;
  const busy = canonize.isPending
    ? "propose"
    : approve.isPending
      ? "approve"
      : reject.isPending
        ? "reject"
        : experiment.isPending
          ? "experiment"
          : null;
  const changeSetId = current?.change_set.id;

  return (
    <CanonStepView
      name={entity.name}
      phase={phase}
      lifecycle={lifecycle}
      entry={current}
      references={references}
      blocked={proposeBlocked(entity.slug, references)}
      episode={episode}
      onEpisode={setEpisode}
      capsuleVersion={capsuleVersion}
      busy={busy}
      error={failure ? failure.message : null}
      disabled={disabled}
      sheetHref={`/u/${universeSlug}/library/${entity.slug}`}
      onPropose={() => canonize.mutate({ branch: MAIN, episode, wear })}
      onApprove={() =>
        changeSetId &&
        approve.mutate(changeSetId, {
          onSuccess: (cs) => {
            if (cs.status === "applied") {
              toast(
                cs.branch === MAIN
                  ? `${entity.name} est au canon`
                  : `${entity.name} est approuvé sur ${cs.branch}`,
              );
              onDone();
            }
          },
        })
      }
      onReject={(reason) => changeSetId && reject.mutate({ changeSetId, reason })}
      onEdit={() => changeSetId && reject.mutate({ changeSetId, reason: EDIT_REASON })}
      onTestVideo={() =>
        experiment.mutate(
          {
            id: entity.id,
            slug: entity.slug,
            name: entity.name,
            title: `Vidéo test · ${entity.name}`,
          },
          { onSuccess: (x) => router.push(`/u/${universeSlug}/lab/${x.id}?media=video`) },
        )
      }
      onExperiment={() =>
        wearer
          ? // An outfit is seen on who wears it: the scene is theirs, in that look.
            experiment.mutate(
              {
                id: wearer.id,
                slug: wearer.slug,
                name: wearer.name,
                title: `${wearer.name} · ${entity.name}`,
              },
              {
                onSuccess: (x) =>
                  router.push(`/u/${universeSlug}/lab/${x.id}?outfit=${wearer.id}:${entity.slug}`),
              },
            )
          : experiment.mutate(
              {
                id: entity.id,
                slug: entity.slug,
                name: entity.name,
                title: scene ? `${words.sceneWith} ${entity.name}` : undefined,
              },
              { onSuccess: (x) => router.push(`/u/${universeSlug}/lab/${x.id}`) },
            )
      }
      wearer={wearer ? { name: wearer.name, inCanon: wearer.lifecycle === "canonical" } : null}
      wear={wear}
      onWear={setWear}
      onBack={onBack}
      scene={scene}
    />
  );
}
