"use client";

import { MessageSquarePlus, Plus, Trash2, X } from "lucide-react";
import { useId } from "react";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import { ChoiceControl } from "@/components/studio/meta-row";
import { Button } from "@/components/ui/button";
import {
  type Beat,
  type EntityRef,
  type Names,
  PURPOSES,
  type Scene,
  type Story,
  type StoryEdit,
  TIMES_OF_DAY,
  addBeat,
  addLine,
  editBeat,
  editScene,
  entityRef,
  removeBeat,
  summaryDoc,
  withSummary,
} from "@/lib/episode";
import { cn } from "@/lib/utils";

const BARE =
  "w-full rounded-chip border border-transparent bg-transparent px-2 py-1 text-ink hover:border-line focus-visible:border-line-strong focus-visible:bg-canvas";

export interface Place {
  id: string;
  slug: string;
  name: string;
}

/**
 * The script as the creator reads it (S14, docs/plan.md 17.5): scenes, moments and lines, each
 * edited where it is written. Who a moment names is there; `@` brings in someone of the canon.
 */
export function StoryEditor({
  story,
  names,
  places,
  readOnly = false,
  onEdit,
}: {
  story: Story;
  names: Names;
  /** Where a scene can be. */
  places: readonly Place[];
  readOnly?: boolean;
  onEdit: (edit: StoryEdit) => void;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-6" data-testid="story-editor">
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-title`} className="sr-only">
          Titre de l’épisode
        </label>
        <input
          id={`${id}-title`}
          value={story.title}
          readOnly={readOnly}
          maxLength={200}
          onChange={(event) => onEdit((s) => ({ ...s, title: event.target.value }))}
          className={cn(BARE, "text-2xl font-semibold")}
        />
        <label htmlFor={`${id}-logline`} className="sr-only">
          Résumé de l’épisode
        </label>
        <textarea
          id={`${id}-logline`}
          value={story.logline}
          readOnly={readOnly}
          rows={2}
          onChange={(event) => onEdit((s) => ({ ...s, logline: event.target.value }))}
          className={cn(BARE, "field-sizing-content resize-none text-sm text-ink-muted")}
        />
      </div>
      {story.scenes.map((scene, i) => (
        <SceneCard
          key={scene.scene_id}
          scene={scene}
          at={i}
          names={names}
          places={places}
          readOnly={readOnly}
          alone={story.scenes.length === 1}
          onEdit={onEdit}
        />
      ))}
    </div>
  );
}

function SceneCard({
  scene,
  at,
  names,
  places,
  readOnly,
  alone,
  onEdit,
}: {
  scene: Scene;
  at: number;
  names: Names;
  places: readonly Place[];
  readOnly: boolean;
  /** The only scene of the script: its last moment stays. */
  alone: boolean;
  onEdit: (edit: StoryEdit) => void;
}) {
  const here = scene.location.entity_id;
  const choices = places.map((p) => ({ value: p.id, label: p.name }));
  if (!places.some((p) => p.id === here)) {
    choices.unshift({ value: here, label: names.get(here) ?? scene.location.slug });
  }
  const move = (placeId: string) => {
    const place = places.find((p) => p.id === placeId);
    if (place) onEdit(editScene(at, { location: entityRef(place.id, place.slug) }));
  };
  return (
    <section
      aria-label={`Scène ${at + 1}`}
      data-testid="scene"
      data-scene-id={scene.scene_id}
      className="flex flex-col gap-4 rounded-card bg-panel p-5"
    >
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="mr-2 text-base font-semibold">Scène {at + 1}</h3>
        <ChoiceControl
          label={`Lieu de la scène ${at + 1}`}
          value={here}
          choices={choices}
          onChange={readOnly ? undefined : move}
        />
        <ChoiceControl
          label={`Moment de la scène ${at + 1}`}
          value={scene.time_of_day}
          choices={TIMES_OF_DAY}
          onChange={
            readOnly
              ? undefined
              : (value) => onEdit(editScene(at, { time_of_day: value as Scene["time_of_day"] }))
          }
        />
      </header>
      <ol className="flex flex-col gap-5">
        {scene.beats.map((beat, b) => (
          <li key={beat.beat_id}>
            <BeatRow
              beat={beat}
              label={`Scène ${at + 1}, moment ${b + 1}`}
              names={names}
              readOnly={readOnly}
              removable={!(alone && scene.beats.length === 1)}
              onChange={(change) => onEdit(editBeat(at, b, change))}
              onRemove={() => onEdit(removeBeat(at, b))}
              onAddLine={(speaker) => onEdit(addLine(at, b, speaker))}
              onAddAfter={() => onEdit(addBeat(at, b))}
            />
          </li>
        ))}
      </ol>
    </section>
  );
}

function BeatRow({
  beat,
  label,
  names,
  readOnly,
  removable,
  onChange,
  onRemove,
  onAddLine,
  onAddAfter,
}: {
  beat: Beat;
  label: string;
  names: Names;
  readOnly: boolean;
  removable: boolean;
  onChange: (change: (beat: Beat) => Beat) => void;
  onRemove: () => void;
  onAddLine: (speaker: EntityRef) => void;
  onAddAfter: () => void;
}) {
  const nameOf = (ref: EntityRef) => names.get(ref.entity_id) ?? ref.slug;
  const speakers = beat.cast.map((c) => ({ value: c.entity_id, label: nameOf(c) }));
  const first = beat.cast[0];
  // There without a word about them: said, so nobody is in the picture by surprise.
  const silent = beat.cast.filter(
    (c) =>
      !beat.summary.includes(nameOf(c)) &&
      !beat.dialogue.some((d) => d.speaker.entity_id === c.entity_id),
  );
  return (
    <div
      data-testid="beat"
      data-beat-id={beat.beat_id}
      className="group flex flex-col gap-2 border-l-2 border-line pl-4"
    >
      <div className="flex items-center gap-2">
        <ChoiceControl
          label={`Rôle : ${label}`}
          value={beat.purpose}
          choices={PURPOSES}
          onChange={
            readOnly
              ? undefined
              : (value) => onChange((b) => ({ ...b, purpose: value as Beat["purpose"] }))
          }
        />
        {silent.length > 0 && (
          <span className="flex flex-wrap items-center gap-1 text-xs text-ink-muted">
            Aussi présent{silent.length > 1 ? "s" : ""} :
            {silent.map((c) => (
              <span
                key={c.entity_id}
                className="inline-flex h-6 items-center gap-0.5 rounded-chip bg-raised pl-2 text-ink"
              >
                {nameOf(c)}
                {readOnly ? (
                  <span className="w-1.5" />
                ) : (
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    aria-label={`Retirer ${nameOf(c)} : ${label}`}
                    onClick={() =>
                      onChange((b) => ({
                        ...b,
                        cast: b.cast.filter((x) => x.entity_id !== c.entity_id),
                      }))
                    }
                  >
                    <X aria-hidden="true" />
                  </Button>
                )}
              </span>
            ))}
          </span>
        )}
        {!readOnly && removable && (
          <Button
            variant="ghost"
            size="icon-xs"
            className="ml-auto opacity-60 group-hover:opacity-100 focus-visible:opacity-100"
            aria-label={`Supprimer : ${label}`}
            title="Supprimer ce moment"
            onClick={onRemove}
          >
            <Trash2 aria-hidden="true" />
          </Button>
        )}
      </div>
      <PromptEditor
        label={`Ce qui se passe : ${label}`}
        placeholder="Ce qui se passe à l’image. @ pour citer quelqu’un du canon."
        initial={summaryDoc(beat, names)}
        language="fr"
        disabled={readOnly}
        compact
        className="border-transparent bg-transparent hover:border-line focus-within:bg-canvas"
        onChange={(doc) => onChange((b) => withSummary(b, doc))}
      />
      {beat.dialogue.length > 0 && (
        <ul className="flex flex-col gap-2 pl-3" aria-label={`Répliques : ${label}`}>
          {beat.dialogue.map((line, l) => {
            const change = (patch: Partial<typeof line>) =>
              onChange((b) => ({
                ...b,
                dialogue: b.dialogue.map((d, i) => (i === l ? { ...d, ...patch } : d)),
              }));
            const who = nameOf(line.speaker);
            const known = speakers.some((s) => s.value === line.speaker.entity_id);
            return (
              <li
                key={line.line_id}
                data-testid="line"
                data-line-id={line.line_id}
                className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-2 rounded-chip bg-raised px-3 py-2"
              >
                <ChoiceControl
                  label={`Qui parle : ${label}, réplique ${l + 1}`}
                  value={line.speaker.entity_id}
                  choices={
                    known ? speakers : [{ value: line.speaker.entity_id, label: who }, ...speakers]
                  }
                  onChange={
                    readOnly
                      ? undefined
                      : (value) => {
                          const ref = beat.cast.find((c) => c.entity_id === value);
                          if (ref) change({ speaker: ref });
                        }
                  }
                />
                <div className="flex min-w-0 flex-col">
                  <textarea
                    value={line.text}
                    readOnly={readOnly}
                    rows={1}
                    maxLength={1000}
                    aria-label={`Réplique de ${who} : ${label}, réplique ${l + 1}`}
                    placeholder="Sa réplique"
                    onChange={(event) => change({ text: event.target.value })}
                    className={cn(BARE, "field-sizing-content resize-none text-[0.9375rem]")}
                  />
                  {(!readOnly || line.delivery) && (
                    <input
                      value={line.delivery}
                      readOnly={readOnly}
                      maxLength={200}
                      aria-label={`Ton : ${label}, réplique ${l + 1}`}
                      placeholder="Le ton : à voix basse, amusé…"
                      onChange={(event) => change({ delivery: event.target.value })}
                      className={cn(BARE, "text-xs text-ink-muted italic")}
                    />
                  )}
                </div>
                {!readOnly && (
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    aria-label={`Supprimer la réplique ${l + 1} : ${label}`}
                    title="Supprimer la réplique"
                    onClick={() =>
                      onChange((b) => ({
                        ...b,
                        dialogue: b.dialogue.filter((_, i) => i !== l),
                      }))
                    }
                  >
                    <X aria-hidden="true" />
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {!readOnly && (
        <div className="flex gap-1">
          {first && (
            <Button
              variant="ghost"
              size="sm"
              aria-label={`Ajouter une réplique : ${label}`}
              onClick={() => onAddLine(beat.dialogue.at(-1)?.speaker ?? first)}
            >
              <MessageSquarePlus aria-hidden="true" />
              Réplique
            </Button>
          )}
          <Button
            variant="ghost"
            size="sm"
            aria-label={`Ajouter un moment après : ${label}`}
            onClick={onAddAfter}
          >
            <Plus aria-hidden="true" />
            Moment
          </Button>
        </div>
      )}
    </div>
  );
}
