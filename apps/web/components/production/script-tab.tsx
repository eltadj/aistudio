"use client";

import { GitBranch, RefreshCw, Sparkles } from "lucide-react";
import { useId, useMemo } from "react";
import { PaidButton } from "@/components/lab/paid-button";
import { Button } from "@/components/ui/button";
import type { CanonEvent, Names } from "@/lib/canon";
import { describeEvent, withFacts } from "@/lib/canon";
import {
  type Episode,
  type Story,
  type StoryEdit,
  isClosed,
  seconds,
  storyCounts,
  wordsCount,
} from "@/lib/episode";
import {
  useEpisodeAction,
  useLaunchStep,
  useScriptChanges,
  useStepEstimate,
  useUpdateEpisode,
} from "@/lib/episode-queries";
import { useEntities } from "@/lib/queries";
import { Findings } from "./findings";
import { type Place, StoryEditor } from "./story-editor";

/** Claude is writing: the shape of a script, not a spinner. */
export function ScriptSkeleton() {
  return (
    <div
      aria-busy="true"
      aria-label="Claude écrit le script"
      data-testid="script-skeleton"
      className="flex max-w-4xl flex-col gap-6"
    >
      <div className="h-8 w-1/2 animate-pulse rounded-chip bg-panel" />
      {[3, 2].map((lines, i) => (
        <div key={i} className="flex flex-col gap-3 rounded-card bg-panel p-5">
          <div className="h-5 w-40 animate-pulse rounded-chip bg-raised" />
          {Array.from({ length: lines }, (_, l) => (
            <div
              key={l}
              className="h-4 animate-pulse rounded-chip bg-raised"
              style={{ width: `${90 - l * 18}%` }}
            />
          ))}
        </div>
      ))}
    </div>
  );
}

/** What was asked goes against the canon: why, and two ways to go on. */
export function ConflictCard({
  conflict,
  children,
}: {
  conflict: NonNullable<Episode["conflict"]>;
  /** The button of each way out, by its place. */
  children: (at: number) => React.ReactNode;
}) {
  return (
    <section
      aria-label="Contradiction avec le canon"
      data-testid="canon-conflict"
      className="flex max-w-4xl flex-col gap-4 rounded-card border-l-2 border-claude bg-panel p-5"
    >
      <h2 className="flex items-center gap-2 text-base font-semibold">
        <Sparkles aria-hidden="true" className="size-4 text-claude-ink" />
        Votre idée contredit le canon
      </h2>
      <p className="text-sm">{conflict.explanation}</p>
      <ul className="grid gap-3 md:grid-cols-2">
        {conflict.options.map((option, i) => (
          <li
            key={option.label}
            data-testid="conflict-option"
            className="flex flex-col gap-3 rounded-chip bg-raised p-4"
          >
            <p className="font-medium">{option.label}</p>
            <p className="text-sm text-ink-muted">{option.intent}</p>
            <div className="mt-auto flex justify-end">{children(i)}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** What the script would add to the canon, in sentences. */
export function CanonChanges({
  events,
  names,
  loading,
}: {
  events: readonly CanonEvent[];
  names: Names;
  loading: boolean;
}) {
  const known = withFacts(names, events);
  return (
    <section aria-label="Ce que l’épisode change au canon" className="flex flex-col gap-2">
      <h3 className="flex items-center gap-2 text-sm font-semibold">
        <GitBranch aria-hidden="true" className="size-4 text-canonical" />
        Ce que l’épisode change au canon
      </h3>
      {loading ? (
        <p className="text-sm text-ink-muted">Chargement…</p>
      ) : events.length === 0 ? (
        <p className="text-sm text-ink-muted">Rien : l’histoire laisse le monde tel qu’il est.</p>
      ) : (
        <ul className="flex flex-col gap-1.5 text-sm" data-testid="canon-changes">
          {events.map((event, i) => (
            <li key={i} className="border-l-2 border-canonical/50 pl-3">
              {describeEvent(event, known)}
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-ink-muted">
        Ces faits n’entrent au canon qu’à la publication de l’épisode.
      </p>
    </section>
  );
}

/** Tab « Script » (gate 1): the idea, then the script Claude wrote, corrected in place. */
export function ScriptTab({
  episode,
  universeId,
  story,
  version,
  intent,
  onIntent,
  onEdit,
}: {
  episode: Episode;
  universeId: string | null;
  /** The script on screen: the one saved, or the one being edited. */
  story: Story | null;
  /** Changes when the editors must start again from `story`. */
  version: string;
  /** The idea on screen, edited or not. */
  intent: string;
  onIntent: (intent: string) => void;
  onEdit: (edit: StoryEdit) => void;
}) {
  const id = useId();
  const entities = useEntities(universeId ?? undefined);
  const changes = useScriptChanges(episode.change_set_id);
  const update = useUpdateEpisode(episode.id);
  const launch = useLaunchStep(episode.id);
  const act = useEpisodeAction(episode.id);
  const conflict = episode.doing === "script" ? null : episode.conflict;
  const wayOut = useStepEstimate(episode.id, conflict ? { step: "script" } : null);
  const names = useMemo(
    () => new Map((entities.data ?? []).map((e) => [e.id, e.name])),
    [entities.data],
  );
  const places = useMemo<Place[]>(
    () => (entities.data ?? []).filter((e) => e.kind === "location"),
    [entities.data],
  );

  const takeWayOut = (wayIntent: string, usd: number | null) => {
    onIntent(wayIntent);
    update.mutate(
      { intent: wayIntent },
      { onSuccess: () => launch.mutate({ step: "script", usd }) },
    );
  };

  if (episode.doing === "script") return <ScriptSkeleton />;
  const conflictCard = conflict && (
    <ConflictCard conflict={conflict}>
      {(at) => (
        <PaidButton
          label="Écrire ainsi"
          testId={`conflict-option-${at}`}
          estimate={wayOut}
          pending={update.isPending || launch.isPending}
          quiet
          onLaunch={(usd) => takeWayOut(conflict.options[at]!.intent, usd)}
        />
      )}
    </ConflictCard>
  );
  if (!story) {
    return (
      <div className="flex max-w-4xl flex-col gap-6">
        {conflictCard}
        <div className="flex flex-col gap-1.5 rounded-card bg-panel p-5">
          <label htmlFor={`${id}-intent`} className="text-base font-semibold">
            Que se passe-t-il dans cet épisode ?
          </label>
          <textarea
            id={`${id}-intent`}
            data-testid="episode-intent"
            value={intent}
            rows={4}
            maxLength={2000}
            readOnly={isClosed(episode)}
            onChange={(event) => onIntent(event.target.value)}
            className="rounded-chip border border-line-strong bg-canvas px-3 py-2 text-ink"
          />
          <p className="text-sm text-ink-muted">
            {seconds(episode.target_seconds)}, format {episode.aspect}. Claude lit le canon, propose
            un script, et dit ce qu’il y changerait.
          </p>
        </div>
      </div>
    );
  }
  if (entities.isPending) return <ScriptSkeleton />;
  const made = storyCounts(story);
  const events = (changes.data?.ops ?? []).map((op) => op.event as CanonEvent);
  return (
    <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="flex min-w-0 flex-col gap-6">
        {conflictCard}
        <StoryEditor
          // Another version of the script starts new editors; typing never does.
          key={version}
          story={story}
          names={names}
          places={places}
          readOnly={isClosed(episode)}
          onEdit={onEdit}
        />
      </div>
      <aside aria-label="À propos du script" className="flex flex-col gap-6 xl:sticky xl:top-0">
        {episode.reply && (
          <p
            data-testid="showrunner-reply"
            className="border-l-2 border-claude pl-3 text-sm text-ink-muted"
          >
            {episode.reply}
          </p>
        )}
        <p className="text-sm text-ink-muted" data-testid="script-length">
          {made.scenes} scène{made.scenes > 1 ? "s" : ""}, {made.lines} réplique
          {made.lines > 1 ? "s" : ""}, {wordsCount(story)} mots dits pour{" "}
          {seconds(story.target_seconds)}
        </p>
        <Findings findings={episode.findings} />
        <CanonChanges
          events={events}
          names={names}
          loading={Boolean(episode.change_set_id) && changes.isPending}
        />
        {episode.behind > 0 && !isClosed(episode) && (
          <section aria-label="Canon plus récent" className="flex flex-col items-start gap-2">
            <p className="text-sm">
              Le canon a reçu {episode.behind} fait{episode.behind > 1 ? "s" : ""} depuis que cet
              épisode l’a lu.
            </p>
            <Button
              variant="outline"
              size="sm"
              disabled={act.isPending}
              onClick={() => act.mutate("catch-up")}
            >
              <RefreshCw aria-hidden="true" />
              Reprendre le canon actuel
            </Button>
            {act.isError && (
              <p role="alert" className="text-sm text-danger">
                {act.error.message}
              </p>
            )}
          </section>
        )}
      </aside>
      {(launch.error ?? update.error) && (
        <p role="alert" className="text-sm text-danger">
          {(launch.error ?? update.error)!.message}
        </p>
      )}
    </div>
  );
}
