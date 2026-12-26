"use client";

import { ChevronRight, PencilLine, Shirt } from "lucide-react";
import { useId, useState } from "react";
import { ChoiceControl } from "@/components/studio/meta-row";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import {
  type Continuity,
  type ContinuitySheet,
  type Dressed,
  LINE_PARTS,
  LOOK_PARTS,
  type Look,
  type SheetChanges,
  outfitChoices,
  outfitOf,
  sheetSummary,
} from "@/lib/continuity";
import type { Episode, StoryboardShot } from "@/lib/episode";
import { useContinuityEdit, useLaunchStep } from "@/lib/episode-queries";
import { assetContentUrl } from "@/lib/browser-api";
import { ChangeRequest } from "./change-request";
import { ContinuityNotes } from "./continuity-notes";

/** A few words of the sheet, that a person may change in place. */
export function Words({
  label,
  value,
  readOnly,
  pending = false,
  testId,
  onSave,
}: {
  label: string;
  value: string;
  readOnly: boolean;
  pending?: boolean;
  testId?: string;
  onSave: (value: string) => void;
}) {
  const id = useId();
  const [text, setText] = useState(value);
  const asked = text.trim();
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-xs text-ink-muted">
        {label}
      </label>
      <textarea
        id={id}
        rows={1}
        value={text}
        readOnly={readOnly}
        maxLength={1500}
        data-testid={testId}
        placeholder="Rien de précisé"
        onChange={(event) => setText(event.target.value)}
        className="field-sizing-content rounded-chip border border-line bg-canvas px-3 py-1.5 text-sm text-ink placeholder:text-ink-muted focus-visible:border-line-strong"
      />
      {asked !== value && !readOnly && (
        <div className="flex gap-2 self-end">
          <Button variant="ghost" size="sm" onClick={() => setText(value)}>
            Annuler
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={pending || (value !== "" && asked === "")}
            onClick={() => onSave(asked)}
          >
            Enregistrer
          </Button>
        </div>
      )}
    </div>
  );
}

function LookCard({
  look,
  people,
  picture,
  readOnly,
  pending,
  onChange,
}: {
  look: Look;
  people: readonly Dressed[];
  picture: string | null;
  readOnly: boolean;
  pending: boolean;
  onChange: (changes: SheetChanges) => void;
}) {
  const who = people.find((p) => p.entity_id === look.entity.entity_id)?.name ?? look.entity.slug;
  const change = (given: Partial<NonNullable<SheetChanges["looks"]>[number]>) =>
    onChange({ looks: [{ look_id: look.look_id, ...given }] });
  return (
    <li
      data-testid="continuity-look"
      data-look={look.look_id}
      data-outfit={outfitOf(look)}
      className="flex flex-col gap-3 rounded-card bg-raised p-4"
    >
      <div className="flex items-center gap-3">
        <Thumb
          src={picture}
          alt=""
          seed={look.entity.entity_id}
          label={who.slice(0, 2)}
          className="size-10"
        />
        <div className="min-w-0">
          <h4 className="truncate font-semibold">{look.name}</h4>
          <p className="text-xs text-ink-muted">{who}</p>
        </div>
      </div>
      <div>
        <ChoiceControl
          label={`Tenue de ${who}, ${look.name}`}
          value={outfitOf(look)}
          choices={outfitChoices(look, people)}
          onChange={readOnly ? undefined : (outfit) => change({ outfit })}
        />
      </div>
      {LOOK_PARTS.map((p) => (
        <Words
          key={`${p.key}-${look[p.key]}`}
          label={p.label}
          value={look[p.key]}
          readOnly={readOnly}
          pending={pending}
          onSave={(words) => change({ [p.key]: words })}
        />
      ))}
    </li>
  );
}

/** The looks and the rooms: written before the drawings, the same for every shot. */
export function SheetView({
  sheet,
  people,
  pictures = {},
  places = {},
  open: start = false,
  readOnly,
  pending = false,
  onChange,
}: {
  sheet: ContinuitySheet;
  people: readonly Dressed[];
  /** Thumbnail of each person, by entity. */
  pictures?: Readonly<Record<string, string | null>>;
  /** Name of each place, by entity. */
  places?: Readonly<Record<string, string>>;
  open?: boolean;
  readOnly: boolean;
  pending?: boolean;
  onChange: (changes: SheetChanges) => void;
}) {
  return (
    <details open={start} data-testid="continuity-sheet" className="group rounded-card bg-panel">
      <summary className="flex cursor-pointer items-center gap-2 rounded-card px-4 py-3 text-sm">
        <ChevronRight
          aria-hidden="true"
          className="size-4 shrink-0 transition-transform group-open:rotate-90"
        />
        <Shirt aria-hidden="true" className="size-4 shrink-0" />
        <span className="font-semibold">Fiche de continuité</span>
        <span className="text-ink-muted">{sheetSummary(sheet)}</span>
      </summary>
      <div className="flex flex-col gap-5 px-4 pb-4">
        <p className="max-w-prose text-sm text-ink-muted">
          Ce qui ne change pas d’un plan à l’autre. Chaque image et chaque clip le reçoivent ; ce
          que fait chaque plan se lit à droite, dans le plan.
        </p>
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(17rem,1fr))] items-start gap-3">
          {sheet.looks.map((look) => (
            <LookCard
              key={look.look_id}
              look={look}
              people={people}
              picture={pictures[look.entity.entity_id] ?? null}
              readOnly={readOnly}
              pending={pending}
              onChange={onChange}
            />
          ))}
        </ul>
        {sheet.rooms.map((room) => (
          <Words
            key={`${room.place.entity_id}-${room.layout}`}
            label={`${places[room.place.entity_id] ?? room.place.slug} : où est chaque chose`}
            value={room.layout}
            readOnly={readOnly}
            pending={pending}
            testId="continuity-room"
            onSave={(layout) => onChange({ rooms: [{ place_id: room.place.entity_id, layout }] })}
          />
        ))}
      </div>
    </details>
  );
}

/** What the shot on screen opens and ends on, in the words of the sheet. */
export function ShotContinuity({
  shotKey,
  continuity,
  readOnly,
  pending = false,
  onChange,
}: {
  shotKey: string;
  continuity: Continuity | undefined;
  readOnly: boolean;
  pending?: boolean;
  onChange: (changes: SheetChanges) => void;
}) {
  const sheet = continuity?.sheet;
  const line = sheet?.shots.find((s) => s.shot_id === shotKey);
  if (!sheet || !line) return null;
  const worn = sheet.looks.filter((k) => line.looks.includes(k.look_id));
  const names = new Map(continuity.people.map((p) => [p.entity_id, p.name]));
  return (
    <section
      aria-label="Continuité du plan"
      data-testid="shot-continuity"
      className="flex flex-col gap-2"
    >
      <h3 className="text-sm font-semibold">Continuité</h3>
      {worn.length > 0 && <p className="text-sm">{worn.map((k) => k.name).join(", ")}</p>}
      {line.why && <p className="text-sm text-ink-muted">{line.why}</p>}
      {line.hands.map((h) => (
        <p key={h.entity.entity_id} className="text-sm">
          <span className="text-ink-muted">
            Mains de {names.get(h.entity.entity_id) ?? h.entity.slug} :
          </span>{" "}
          {h.opens}
          {h.ends && h.ends !== h.opens ? `, puis ${h.ends}` : ""}
        </p>
      ))}
      {LINE_PARTS.map((p) => (
        <Words
          key={`${shotKey}-${p.key}-${line[p.key]}`}
          label={p.label}
          value={line[p.key]}
          readOnly={readOnly}
          pending={pending}
          onSave={(words) => onChange({ shots: [{ shot_id: shotKey, [p.key]: words }] })}
        />
      ))}
    </section>
  );
}

/** The sheet at the head of the storyboard: being written, missing, or there with its remarks. */
export function ContinuityPanel({
  episode,
  continuity,
  shots,
  universeSlug,
  readOnly,
  onShot,
}: {
  episode: Episode;
  continuity: Continuity | undefined;
  shots: readonly StoryboardShot[];
  universeSlug: string | null;
  readOnly: boolean;
  onShot: (shotKey: string) => void;
}) {
  const edit = useContinuityEdit(episode.id);
  const again = useLaunchStep(episode.id);
  if (!continuity) return null;
  const { sheet } = continuity;
  if (continuity.writing && !sheet) {
    return (
      <div
        role="status"
        data-testid="continuity-writing"
        className="flex animate-pulse items-center gap-2 rounded-card bg-panel px-4 py-3 text-sm text-ink-muted"
      >
        <Shirt aria-hidden="true" className="size-4 shrink-0" />
        Claude écrit la fiche de continuité : vêtements, chaussures, bijoux, meubles, lumière…
      </div>
    );
  }
  if (!sheet) {
    if (!continuity.waits || readOnly) return null;
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-card bg-panel px-4 py-3 text-sm">
        <p className="min-w-0 flex-1">
          Cet épisode n’a pas encore sa fiche de continuité. Sans elle, chaque plan est dessiné sans
          savoir ce que montrent les autres.
        </p>
        <Button
          variant="ghost"
          size="sm"
          data-testid="without-continuity"
          disabled={edit.isPending}
          onClick={() => edit.mutate({ without: true })}
        >
          Continuer sans fiche
        </Button>
      </div>
    );
  }
  const entities = shots.flatMap((s) => s.entities);
  const pictures = Object.fromEntries(
    entities.map((e) => [
      e.entity_id,
      e.thumbnail_asset_id ? assetContentUrl(e.thumbnail_asset_id) : null,
    ]),
  );
  const places = Object.fromEntries(entities.map((e) => [e.entity_id, e.name]));
  const rewritable = !readOnly && ["blocking", "animatic_review"].includes(episode.status);
  const error = edit.error ?? again.error;
  return (
    <section aria-label="Continuité" className="flex flex-col gap-2">
      <ContinuityNotes
        notes={continuity.notes.filter((n) => n.source === "sheet")}
        label="Remarques de continuité"
        universeSlug={universeSlug}
        readOnly={readOnly}
        pending={edit.isPending}
        onShot={onShot}
        onAnswer={(note, intended) => edit.mutate({ note, intended })}
        repair={
          rewritable
            ? (n) => (
                <ChangeRequest
                  episodeId={episode.id}
                  step="shots"
                  title="Que changer dans le découpage ?"
                  hint="Le découpage est refait en entier, avec sa fiche."
                  placeholder="Ce plan ne montre que la fermeture éclair…"
                  label="Refaire le découpage"
                  testId="note-shots"
                  initial={n.note.fix || n.note.said}
                  pending={again.isPending}
                  error={again.error?.message ?? null}
                  onLaunch={(note, usd, done) =>
                    again.mutate({ step: "shots", note, usd }, { onSuccess: done })
                  }
                  trigger="Corriger le découpage"
                />
              )
            : undefined
        }
      />
      <SheetView
        sheet={sheet}
        people={continuity.people}
        pictures={pictures}
        places={places}
        readOnly={readOnly}
        pending={edit.isPending}
        onChange={(changes) => edit.mutate({ sheet: changes })}
      />
      {rewritable && (
        <div className="self-end">
          <ChangeRequest
            episodeId={episode.id}
            step="continuity"
            title="Que changer dans la fiche ?"
            hint="Pour un détail, écrivez-le directement dans la fiche : c’est gratuit."
            placeholder="Elle garde ses baskets jusqu’à la fin…"
            label="Réécrire la fiche"
            testId="rewrite-continuity"
            pending={again.isPending || continuity.writing}
            error={again.error?.message ?? null}
            onLaunch={(note, usd, done) =>
              again.mutate({ step: "continuity", note, usd }, { onSuccess: done })
            }
            trigger={
              <>
                <PencilLine aria-hidden="true" />
                {continuity.writing ? "Claude la réécrit…" : "Demander un changement à Claude"}
              </>
            }
          />
        </div>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error.message}
        </p>
      )}
    </section>
  );
}
