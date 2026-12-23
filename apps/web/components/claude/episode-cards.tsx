"use client";

import { Check, Clapperboard, FileText, Minus, Plus, Split, X } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { type Estimate, LaunchButton } from "@/components/lab/launch-button";
import { PaidButton } from "@/components/lab/paid-button";
import { Findings } from "@/components/production/findings";
import { Button } from "@/components/ui/button";
import { type CanonEvent, type Names, describeEvent, withFacts } from "@/lib/canon";
import type { CardDecision, ConflictCard, RedoCard, ScriptCard } from "@/lib/chat";
import { type EntityRef, type Story, storyCounts } from "@/lib/episode";
import { useStepEstimate } from "@/lib/episode-queries";
import { useEntities } from "@/lib/queries";
import { type BeatChange, storyDiff } from "@/lib/story-diff";
import { cn } from "@/lib/utils";

/** What the person says of a card; the price they agree to when it launches something. */
export type Decide = (decision: CardDecision, usd: number | null) => void;

interface Deciding {
  deciding: boolean;
  /** Why the last decision was refused. */
  error: string | null;
  onDecide: Decide;
}

const DONE: Record<NonNullable<ScriptCard["decision"]>, { text: string; className: string }> = {
  approved: { text: "Approuvé", className: "text-approved" },
  used: { text: "Repris dans le script", className: "text-approved" },
  refused: { text: "Écarté", className: "text-ink-muted" },
};

function Shell({
  kind,
  label,
  icon,
  title,
  decision,
  launched = "Approuvé",
  children,
}: {
  kind: string;
  label: string;
  icon?: ReactNode;
  title: string;
  decision?: ScriptCard["decision"];
  /** The word for a proposal accepted. */
  launched?: string;
  children: ReactNode;
}) {
  const done = decision ? DONE[decision] : null;
  return (
    <section
      aria-label={label}
      data-testid="chat-card"
      data-kind={kind}
      data-decision={decision ?? "open"}
      className="space-y-3 rounded-card border border-line bg-canvas p-3 text-sm"
    >
      <header className="flex items-start gap-2">
        <span aria-hidden="true" className="mt-0.5 text-claude-ink [&>svg]:size-4">
          {icon}
        </span>
        <h3 className="min-w-0 flex-1 font-semibold">{title}</h3>
        {done && (
          <span className={cn("flex items-center gap-1 text-xs", done.className)}>
            {decision !== "refused" && <Check aria-hidden="true" className="size-3" />}
            {decision === "approved" ? launched : done.text}
          </span>
        )}
      </header>
      {children}
    </section>
  );
}

const nameIn = (names: Names) => (ref: EntityRef) => names.get(ref.entity_id) ?? ref.slug;

/** The whole script, short enough for the panel. */
function StoryOutline({ story, names }: { story: Story; names: Names }) {
  const nameOf = nameIn(names);
  return (
    <ol className="space-y-3" data-testid="script-outline">
      {story.scenes.map((scene, i) => (
        <li key={scene.scene_id} className="space-y-1.5">
          <p className="text-xs font-semibold text-ink-muted">
            Scène {i + 1}, {nameOf(scene.location)}
          </p>
          {scene.beats.map((beat) => (
            <div key={beat.beat_id} className="space-y-0.5">
              <p>{beat.summary}</p>
              {beat.dialogue.map((l) => (
                <p key={l.line_id} className="border-l-2 border-line pl-2">
                  <span className="font-medium">{nameOf(l.speaker)}</span> : {l.text}
                </p>
              ))}
            </div>
          ))}
        </li>
      ))}
    </ol>
  );
}

function Old({ children }: { children: ReactNode }) {
  return (
    <del className="block text-ink-muted decoration-danger/60">
      <span className="sr-only">Avant : </span>
      {children}
    </del>
  );
}

function New({ children }: { children: ReactNode }) {
  return (
    <ins className="block no-underline">
      <span className="sr-only">Maintenant : </span>
      {children}
    </ins>
  );
}

const BEAT_STATES: Record<BeatChange["state"], string> = {
  added: "Nouveau moment",
  removed: "Moment retiré",
  changed: "Moment changé",
};

function BeatDiff({ beat, names }: { beat: BeatChange; names: Names }) {
  const nameOf = nameIn(names);
  return (
    <li
      data-testid="beat-change"
      data-state={beat.state}
      className={cn(
        "space-y-1 border-l-2 pl-3",
        beat.state === "added" && "border-approved",
        beat.state === "removed" && "border-danger",
        beat.state === "changed" && "border-cost",
      )}
    >
      <p className="text-xs text-ink-muted">
        {BEAT_STATES[beat.state]}, scène {beat.scene}
      </p>
      {beat.before && <Old>{beat.before}</Old>}
      {beat.after && <New>{beat.after}</New>}
      {beat.lines.map((l) => (
        <div key={l.id} data-testid="line-change">
          {l.before && (
            <Old>
              {nameOf(l.speaker)} : {l.before}
            </Old>
          )}
          {l.after && (
            <New>
              <span className="font-medium">{nameOf(l.speaker)}</span> : {l.after}
            </New>
          )}
        </div>
      ))}
    </li>
  );
}

const SIGNS = {
  added: { icon: Plus, word: "Ajouté", className: "text-approved" },
  removed: { icon: Minus, word: "Retiré", className: "text-danger" },
} as const;

/** The facts the script brings to the canon or no longer brings; what stays is only counted. */
function CanonDiff({ changes, names }: { changes: ScriptCard["changes"]; names: Names }) {
  const events = changes.map((c) => c.event as unknown as CanonEvent);
  const known = withFacts(names, events);
  const kept = changes.filter((c) => c.sign === "kept").length;
  return (
    <div className="space-y-1.5" data-testid="canon-diff">
      <h4 className="text-xs font-semibold text-ink-muted">Au canon</h4>
      {changes.length === 0 && <p className="text-ink-muted">Rien ne change.</p>}
      <ul className="space-y-1">
        {changes.map((change, i) => {
          if (change.sign === "kept") return null;
          const { icon: Icon, word, className } = SIGNS[change.sign];
          return (
            <li key={i} data-sign={change.sign} className="flex items-start gap-1.5">
              <Icon aria-label={word} className={cn("mt-0.5 size-3.5 shrink-0", className)} />
              <span className={cn(change.sign === "removed" && "text-ink-muted line-through")}>
                {describeEvent(events[i]!, known)}
              </span>
            </li>
          );
        })}
      </ul>
      {kept > 0 && (
        <p className="text-xs text-ink-muted">
          {kept} fait{kept > 1 ? "s" : ""} sans changement
        </p>
      )}
    </div>
  );
}

function Refusal({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p role="alert" className="text-xs text-danger">
      {error}
    </p>
  );
}

/** A script of the showrunner: what changes, in the words and in the canon, then the answer. */
export function ScriptCardBody({
  card,
  names,
  deciding,
  error,
  onDecide,
}: { card: ScriptCard; names: Names } & Deciding) {
  const [confirming, setConfirming] = useState(false);
  const { story, before } = card;
  const diff = useMemo(() => (before ? storyDiff(before, story) : null), [before, story]);
  const made = storyCounts(story);
  const estimate: Estimate | undefined = card.estimate ?? undefined;
  const free = estimate?.estimated_usd === 0;
  return (
    <Shell
      kind="script"
      label="Script proposé"
      icon={<FileText />}
      title={story.title}
      decision={card.decision}
    >
      {diff ? (
        <div className="space-y-2">
          {diff.title && <p className="text-xs text-ink-muted">Avant, « {diff.title.before} »</p>}
          {diff.beats.length > 0 ? (
            <ul className="space-y-2" data-testid="script-diff">
              {diff.beats.map((beat) => (
                <BeatDiff key={`${beat.state}-${beat.id}`} beat={beat} names={names} />
              ))}
            </ul>
          ) : (
            <p className="text-ink-muted">Les mots restent les mêmes.</p>
          )}
          <details className="text-ink-muted">
            <summary className="cursor-pointer text-xs">Tout le script</summary>
            <div className="mt-2 text-ink">
              <StoryOutline story={story} names={names} />
            </div>
          </details>
        </div>
      ) : (
        <div className="space-y-2">
          <p className="text-xs text-ink-muted">
            {made.scenes} scène{made.scenes > 1 ? "s" : ""}, {made.lines} réplique
            {made.lines > 1 ? "s" : ""}
          </p>
          <StoryOutline story={story} names={names} />
        </div>
      )}
      <CanonDiff changes={card.changes} names={names} />
      <Findings findings={card.findings} />
      {card.stale && (
        <p className="text-xs text-ink-muted" data-testid="card-stale">
          Le script a changé depuis cette proposition. Redemandez-la à Claude.
        </p>
      )}
      {!card.decision && !card.stale && (
        <div className="flex flex-col items-stretch gap-2">
          <div className="flex justify-end">
            <LaunchButton
              label="Approuver"
              testId="approve-script-card"
              quiet
              estimate={estimate}
              estimating={false}
              disabledReason={null}
              free={free}
              launching={deciding}
              confirming={confirming}
              onRequest={() =>
                estimate?.requires_confirmation ? setConfirming(true) : onDecide("approve", null)
              }
              onConfirm={(usd) => {
                setConfirming(false);
                onDecide("approve", usd);
              }}
              onCancel={() => setConfirming(false)}
            />
          </div>
          <div className="flex justify-end gap-1">
            <Button
              variant="ghost"
              size="sm"
              disabled={deciding}
              onClick={() => onDecide("refuse", null)}
              data-testid="refuse-card"
            >
              <X aria-hidden="true" />
              Écarter
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={deciding}
              onClick={() => onDecide("use", null)}
              data-testid="use-script-card"
            >
              Reprendre et modifier
            </Button>
          </div>
        </div>
      )}
      <Refusal error={error} />
    </Shell>
  );
}

const REDO: Record<RedoCard["step"], { one: string; many: string; label: string }> = {
  shots: { one: "Refaire le découpage", many: "Refaire le découpage", label: "Refaire" },
  storyboard: { one: "Refaire l’image", many: "Refaire les images", label: "Refaire" },
  clips: { one: "Refaire le clip", many: "Refaire les clips", label: "Refaire" },
};

export function redoTitle(card: Pick<RedoCard, "step" | "shots">): string {
  const words = REDO[card.step];
  const numbers = card.shots.map((s) => s.number);
  if (numbers.length === 0) return words.one;
  if (numbers.length === 1) return `${words.one} du plan ${numbers[0]}`;
  return `${words.many} des plans ${numbers.slice(0, -1).join(", ")} et ${numbers.at(-1)}`;
}

/** Images, clips or the shot list to make again, with what to change and the price. */
export function RedoCardBody({
  card,
  estimate,
  deciding,
  error,
  onDecide,
}: {
  card: RedoCard;
  estimate: Parameters<typeof PaidButton>[0]["estimate"];
} & Deciding) {
  return (
    <Shell
      kind="redo"
      label="Proposition"
      icon={<Clapperboard />}
      title={redoTitle(card)}
      decision={card.decision}
      launched="Lancé"
    >
      <p>« {card.note} »</p>
      {!card.decision && (
        <div className="flex flex-wrap items-start justify-end gap-2">
          <Button
            variant="ghost"
            size="sm"
            disabled={deciding}
            onClick={() => onDecide("refuse", null)}
            data-testid="refuse-card"
          >
            <X aria-hidden="true" />
            Écarter
          </Button>
          <PaidButton
            label={REDO[card.step].label}
            testId="approve-redo-card"
            quiet
            estimate={estimate}
            pending={deciding}
            onLaunch={(usd) => onDecide("approve", usd)}
          />
        </div>
      )}
      <Refusal error={error} />
    </Shell>
  );
}

/** What was asked contradicts the canon: each way out goes into the message, to be sent. */
export function ConflictCardView({
  card,
  onTake,
}: {
  card: ConflictCard;
  onTake: (intent: string) => void;
}) {
  return (
    <Shell
      kind="conflict"
      label="Contradiction avec le canon"
      icon={<Split />}
      title="Le canon dit autre chose"
    >
      <p>{card.explanation}</p>
      <ul className="space-y-2">
        {card.options.map((option, i) => (
          <li key={option.label} className="space-y-1 rounded-chip bg-raised p-2">
            <p className="font-medium">{option.label}</p>
            <p className="text-ink-muted">{option.intent}</p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => onTake(option.intent)}
              data-testid={`way-out-${i}`}
            >
              Partir de là
            </Button>
          </li>
        ))}
      </ul>
    </Shell>
  );
}

/** The names of the canon, for the cards of an episode. */
function useNames(universeId: string): Names {
  const entities = useEntities(universeId);
  return useMemo(() => new Map((entities.data ?? []).map((e) => [e.id, e.name])), [entities.data]);
}

export function ScriptCardView({
  universeId,
  ...body
}: { card: ScriptCard; universeId: string } & Deciding) {
  return <ScriptCardBody {...body} names={useNames(universeId)} />;
}

export function RedoCardView({
  episodeId,
  ...body
}: { card: RedoCard; episodeId: string } & Deciding) {
  const { card } = body;
  const estimate = useStepEstimate(
    episodeId,
    card.decision ? null : { step: card.step, shots: card.shots.map((s) => s.id), note: card.note },
  );
  return <RedoCardBody {...body} estimate={estimate} />;
}
