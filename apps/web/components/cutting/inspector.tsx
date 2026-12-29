"use client";

import {
  ChevronLeft,
  ChevronRight,
  Copy,
  ExternalLink,
  RotateCcw,
  Trash2,
  Volume2,
  VolumeX,
} from "lucide-react";
import Link from "next/link";
import { type ReactNode, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { shotHref } from "@/lib/episode";
import {
  type Grade,
  type JoinKind,
  type Piece,
  type Sound,
  type Title,
  clipFrames,
  filmFrames,
  material,
} from "@/lib/film";
import {
  SOUND_NAMES,
  duplicatePiece,
  movePiece,
  newId,
  pieceName,
  removeLaid,
  removePiece,
  setFrames,
  setLaid,
  setLaidFrames,
  setPiece,
  setSpeed,
  slip,
  tight,
  untilGesture,
} from "@/lib/film-edit";
import { PLAIN, isPlain } from "@/lib/grade";
import { cn } from "@/lib/utils";
import type { Matched } from "@/lib/colour-match";
import { useDesk } from "./desk-context";
import { MatchColours } from "./match-colours";
import { Slide } from "./slide";

export const JOINS: { value: JoinKind; label: string; hint: string }[] = [
  { value: "cut", label: "Coupe franche", hint: "D’une image à l’autre, d’un coup." },
  { value: "dissolve", label: "Fondu enchaîné", hint: "Les deux images se mêlent." },
  { value: "black", label: "Par le noir", hint: "Le noir passe entre les deux." },
  { value: "white", label: "Par le blanc", hint: "Un éclair passe entre les deux." },
];
const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];
const GRADES: { key: Exclude<keyof Grade, "ir_version">; label: string; most: number }[] = [
  { key: "exposure", label: "Lumière", most: 1 },
  { key: "contrast", label: "Contraste", most: 1 },
  { key: "saturation", label: "Couleurs", most: 1 },
  { key: "warmth", label: "Froid ou chaud", most: 1 },
  { key: "tint", label: "Vert ou rose", most: 1 },
];
const percent = (v: number) => `${Math.round(v * 100)}\u202f%`;
const signed = (v: number) => (v > 0 ? `+${Math.round(v * 100)}` : String(Math.round(v * 100)));

function Section({
  title,
  aside,
  children,
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="flex flex-col gap-2.5 border-t border-line pt-3">
      <div className="flex min-h-7 items-center justify-between gap-2">
        <h3 className="text-xs font-semibold">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

function Choice<T extends string | number>({
  label,
  value,
  options,
  onChange,
  disabled,
  testId,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  disabled?: boolean;
  testId?: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          disabled={disabled}
          data-testid={testId && `${testId}-${o.value}`}
          onClick={() => onChange(o.value)}
          className={cn(
            "rounded-chip px-2 py-1 text-xs disabled:opacity-50",
            o.value === value
              ? "bg-ink font-medium text-canvas"
              : "bg-raised text-ink-muted hover:text-ink",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function Check({
  label,
  checked,
  onChange,
  disabled,
  testId,
}: {
  label: string;
  checked: boolean;
  onChange: (on: boolean) => void;
  disabled?: boolean;
  testId?: string;
}) {
  return (
    <label className="flex items-center gap-2 text-xs">
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        data-testid={testId}
        onChange={(e) => onChange(e.target.checked)}
        className="accent-ink"
      />
      {label}
    </label>
  );
}

/** How long it lasts, to the image. */
function Length({ frames, onChange }: { frames: number; onChange: (frames: number) => void }) {
  const { edit, editable } = useDesk();
  const id = useId();
  const { fps } = edit;
  return (
    <div className="flex items-center gap-2 text-xs">
      <label htmlFor={id} className="flex-1">
        Durée
      </label>
      <Button
        variant="outline"
        size="sm"
        disabled={!editable}
        aria-label="Une image de moins"
        onClick={() => onChange(frames - 1)}
      >
        −1
      </Button>
      <input
        id={id}
        key={frames}
        type="number"
        step={0.1}
        min={0.1}
        inputMode="decimal"
        disabled={!editable}
        defaultValue={(frames / fps).toFixed(2)}
        data-testid="length"
        onBlur={(e) => {
          const asked = Math.round(Number(e.target.value) * fps);
          if (asked > 0 && asked !== frames) onChange(asked);
        }}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
        className="h-7 w-16 rounded-chip border border-line-strong bg-canvas px-1.5 text-right tabular-nums"
      />
      <span className="text-ink-muted">s</span>
      <Button
        variant="outline"
        size="sm"
        disabled={!editable}
        aria-label="Une image de plus"
        onClick={() => onChange(frames + 1)}
      >
        +1
      </Button>
    </div>
  );
}

/** What can be done with what is picked. */
export function Inspector() {
  const { edit, picked } = useDesk();
  const [match, setMatch] = useState<Matched | null>(null);
  const piece = picked?.list === "pieces" && edit.pieces.find((p) => p.id === picked.id);
  if (piece) return <PiecePanel key={piece.id} piece={piece} match={match} onMatch={setMatch} />;
  const sound = picked?.list === "sounds" && edit.sounds.find((s) => s.id === picked.id);
  if (sound) return <SoundPanel key={sound.id} sound={sound} />;
  const title = picked?.list === "titles" && edit.titles.find((t) => t.id === picked.id);
  if (title) return <TitlePanel key={title.id} title={title} />;
  return <FilmPanel />;
}

function Panel({ name, children, testId }: { name: string; children: ReactNode; testId: string }) {
  return (
    <section aria-label={name} data-testid={testId} className="flex flex-col gap-3">
      {children}
    </section>
  );
}

function PiecePanel({
  piece,
  match,
  onMatch,
}: {
  piece: Piece;
  match: Matched | null;
  onMatch: (next: Matched) => void;
}) {
  const desk = useDesk();
  const { edit, editable, table, lengths, change, settle, pick, episodeId, player } = desk;
  const index = edit.pieces.indexOf(piece);
  const name = pieceName(piece, table);
  const shot = table.shots.find((s) => s.id === piece.shot_id);
  const takes = shot ? table.takes.filter((t) => t.shot_ids.includes(shot.id)) : [];
  const { fps } = edit;
  const there = material(piece, lengths, fps);
  const clip = clipFrames(piece, lengths, fps);
  const held = piece.kind === "clip" ? Math.max(piece.frames - there, 0) : 0;
  const slow = piece.kind === "clip" && there > 0 ? (piece.speed * there) / piece.frames : 0;
  const over = untilGesture(piece, table, lengths, fps);
  const off = !editable;
  const set = (patch: Partial<Piece>, gesture?: string) =>
    change(setPiece(edit, piece.id, patch), gesture && `${gesture}:${piece.id}`);
  const view = (patch: Partial<Piece["view"]>, gesture?: string) =>
    set({ view: { ...piece.view, ...patch } }, gesture);
  const start = edit.pieces.slice(0, index).reduce((sum, p) => sum + p.frames, 0);
  const room = Math.floor(clip - piece.frames * piece.speed);
  return (
    <Panel name={name} testId="piece-panel">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold">{name}</h2>
          {shot && <p className="line-clamp-3 text-xs text-ink-muted">{shot.description}</p>}
        </div>
        <div className="flex">
          <Button
            variant="ghost"
            size="icon"
            disabled={off || index === 0}
            title="Mettre avant"
            onClick={() => change(movePiece(edit, piece.id, index - 1))}
          >
            <ChevronLeft aria-hidden="true" />
            <span className="sr-only">Mettre avant</span>
          </Button>
          <Button
            variant="ghost"
            size="icon"
            disabled={off || index === edit.pieces.length - 1}
            title="Mettre après"
            onClick={() => change(movePiece(edit, piece.id, index + 1))}
          >
            <ChevronRight aria-hidden="true" />
            <span className="sr-only">Mettre après</span>
          </Button>
        </div>
      </div>

      {takes.length > 1 && (
        <label className="flex items-center gap-2 text-xs">
          <span className="flex-1">Prise</span>
          <select
            value={piece.take_id ?? ""}
            disabled={off}
            data-testid="piece-take"
            onChange={(e) => {
              const take = takes.find((t) => t.take_id === e.target.value);
              if (take) set({ asset_id: take.asset.id, take_id: take.take_id, follow: take.kept });
            }}
            className="h-7 rounded-chip border border-line-strong bg-canvas px-1.5"
          >
            {takes.map((t) => (
              <option key={t.take_id} value={t.take_id}>
                Prise {t.number}
                {t.kept ? " · gardée" : ""}
              </option>
            ))}
          </select>
        </label>
      )}

      <Length
        frames={piece.frames}
        onChange={(frames) =>
          change(
            setFrames(edit, piece.id, frames, table.settings.max_s * fps),
            `length:${piece.id}`,
          )
        }
      />
      {piece.kind === "clip" && Number.isFinite(clip) && (
        <>
          {held > 0 ? (
            <div
              data-testid="held-note"
              className="flex flex-col items-start gap-2 rounded-chip bg-candidate-soft p-2 text-xs"
            >
              <p>
                Le clip s’arrête avant : sa dernière image reste {tight(held, fps)}. Vous pouvez le
                ralentir, commencer plus tôt dans le clip, ou filmer un clip plus long.
              </p>
              <div className="flex flex-wrap gap-1.5">
                {slow >= 0.25 && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={off}
                    data-testid="slow-to-fill"
                    onClick={() => set({ speed: Math.floor(slow * 1000) / 1000 })}
                  >
                    Ralentir pour remplir
                  </Button>
                )}
                {shot && (
                  <Button asChild variant="ghost" size="sm">
                    <Link href={shotHref(episodeId, shot.id)}>
                      <ExternalLink aria-hidden="true" />
                      Voir ses prises
                    </Link>
                  </Button>
                )}
              </div>
            </div>
          ) : (
            <p className="text-xs text-ink-muted" data-testid="left-in-clip">
              {there > piece.frames
                ? `Le clip continue encore ${tight(there - piece.frames, fps)} après cette coupe.`
                : "Le clip est montré jusqu’au bout."}
            </p>
          )}
          {over !== undefined && (
            <div
              data-testid="gesture-note"
              className="flex flex-wrap items-center gap-2 text-xs text-ink-muted"
            >
              <p className="min-w-40 flex-1">
                {over === piece.frames
                  ? "Vous coupez quand le geste est fini."
                  : over > piece.frames
                    ? `Le geste finit ${tight(over - piece.frames, fps)} après cette coupe.`
                    : `Le geste est fini ${tight(piece.frames - over, fps)} avant cette coupe.`}
              </p>
              {over !== piece.frames && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={off}
                  data-testid="cut-on-gesture"
                  onClick={() =>
                    change(setFrames(edit, piece.id, over, table.settings.max_s * fps))
                  }
                >
                  Couper à la fin du geste
                </Button>
              )}
            </div>
          )}
          {room > 0 && (
            <Slide
              label="Début dans le clip"
              value={piece.start}
              min={0}
              max={room}
              step={1}
              shown={tight(piece.start, fps)}
              disabled={off}
              testId="slip"
              onChange={(v) => {
                change(slip(edit, piece.id, v, lengths), `slip:${piece.id}`);
                player.seek(start);
              }}
              onDone={settle}
            />
          )}
          <div className="flex flex-col gap-1.5">
            <p className="text-xs">Vitesse</p>
            <Choice
              label="Vitesse"
              testId="speed"
              value={piece.speed}
              disabled={off}
              options={[...new Set([...SPEEDS, piece.speed])]
                .sort((a, b) => a - b)
                .map((v) => ({
                  value: v,
                  label: `×${v.toLocaleString("fr-FR", { maximumFractionDigits: 2 })}`,
                }))}
              onChange={(v) => change(setSpeed(edit, piece.id, v, lengths))}
            />
          </div>
        </>
      )}
      {piece.kind === "colour" && (
        <label className="flex items-center gap-2 text-xs">
          <span className="flex-1">Couleur du fond</span>
          <input
            type="color"
            value={piece.colour}
            disabled={off}
            onChange={(e) => set({ colour: e.target.value }, "colour")}
          />
        </label>
      )}

      <Section title={index === 0 ? "Ouverture du film" : "Passage depuis l’image d’avant"}>
        <Choice
          label="Passage"
          testId="join"
          value={piece.join.kind}
          disabled={off}
          options={JOINS.filter((j) => index > 0 || j.value !== "dissolve")}
          onChange={(kind) =>
            set({
              join: {
                ...piece.join,
                kind,
                frames:
                  kind === "cut" ? 0 : piece.join.frames || Math.min(fps / 2, piece.frames - 1),
              },
            })
          }
        />
        <p className="text-xs text-ink-muted">
          {JOINS.find((j) => j.value === piece.join.kind)?.hint}
        </p>
        {piece.join.kind !== "cut" && (
          <Slide
            label="Durée du passage"
            value={piece.join.frames}
            min={2}
            max={Math.max(Math.min(2 * fps, piece.frames), 3)}
            step={1}
            shown={tight(piece.join.frames, fps)}
            disabled={off}
            testId="join-frames"
            onChange={(frames) => set({ join: { ...piece.join, frames } }, "join")}
            onDone={settle}
          />
        )}
      </Section>

      {piece.kind === "clip" && (
        <Section title="Son du clip">
          <Volume
            value={piece.volume}
            disabled={off}
            onChange={(volume) => set({ volume }, "volume")}
            onDone={settle}
          />
          <Slide
            label="Commence avant l’image"
            value={piece.lead}
            min={0}
            max={Math.max(Math.min(2 * fps, Math.floor(piece.start / piece.speed)), piece.lead)}
            step={1}
            shown={tight(piece.lead, fps)}
            rest={0}
            disabled={off || (piece.start === 0 && piece.lead === 0)}
            testId="lead"
            onChange={(lead) => set({ lead }, "lead")}
            onDone={settle}
          />
          <Slide
            label="Continue après l’image"
            value={piece.tail}
            min={0}
            max={Math.max(Math.min(2 * fps, there - piece.frames), piece.tail)}
            step={1}
            shown={tight(piece.tail, fps)}
            rest={0}
            disabled={off || (there <= piece.frames && piece.tail === 0)}
            testId="tail"
            onChange={(tail) => set({ tail }, "tail")}
            onDone={settle}
          />
        </Section>
      )}

      {piece.kind !== "colour" && (
        <>
          <Section title="Cadrage">
            <Slide
              label="Plus près"
              value={piece.view.zoom}
              min={1}
              max={4}
              step={0.01}
              shown={`×${piece.view.zoom.toLocaleString("fr-FR", { maximumFractionDigits: 2 })}`}
              rest={1}
              disabled={off}
              testId="zoom"
              onChange={(zoom) => view({ zoom }, "zoom")}
              onDone={settle}
            />
            {(["x", "y"] as const).map((axis) => (
              <Slide
                key={axis}
                label={axis === "x" ? "Vers la gauche ou la droite" : "Vers le haut ou le bas"}
                value={piece.view[axis]}
                min={-1}
                max={1}
                step={0.01}
                shown={signed(piece.view[axis])}
                rest={0}
                disabled={off || (piece.view.zoom === 1 && piece.view.fit === "whole")}
                testId={`view-${axis}`}
                onChange={(v) => view({ [axis]: v }, axis)}
                onDone={settle}
              />
            ))}
            <Check
              label="Remplir le cadre, sans bandes noires"
              checked={piece.view.fit === "fill"}
              disabled={off}
              onChange={(on) => view({ fit: on ? "fill" : "whole" })}
            />
          </Section>
          <Section
            title="Lumière et couleurs"
            aside={
              !isPlain(piece.grade) && (
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={off}
                  onClick={() => set({ grade: PLAIN })}
                >
                  <RotateCcw aria-hidden="true" />
                  Remettre
                </Button>
              )
            }
          >
            <MatchColours piece={piece} last={match} onMatch={onMatch} />
            {GRADES.map((g) => (
              <Slide
                key={g.key}
                label={g.label}
                value={piece.grade[g.key]}
                min={-g.most}
                max={g.most}
                step={0.01}
                shown={signed(piece.grade[g.key])}
                rest={0}
                disabled={off}
                testId={`grade-${g.key}`}
                onChange={(v) => set({ grade: { ...piece.grade, [g.key]: v } }, g.key)}
                onDone={settle}
              />
            ))}
          </Section>
        </>
      )}

      <div className="flex flex-wrap gap-1.5 border-t border-line pt-3">
        <Button
          variant="outline"
          size="sm"
          disabled={off}
          title="D"
          onClick={() => {
            const id = newId("p");
            change(duplicatePiece(edit, piece.id, id));
            pick({ list: "pieces", id });
          }}
        >
          <Copy aria-hidden="true" />
          Dupliquer
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={off || edit.pieces.length < 2}
          title="Suppr"
          data-testid="remove"
          onClick={() => {
            change(removePiece(edit, piece.id));
            pick(null);
          }}
        >
          <Trash2 aria-hidden="true" />
          Retirer du film
        </Button>
      </div>
    </Panel>
  );
}

function Volume({
  value,
  onChange,
  onDone,
  disabled,
}: {
  value: number;
  onChange: (value: number) => void;
  onDone: () => void;
  disabled: boolean;
}) {
  return (
    <div className="flex items-end gap-2">
      <div className="flex-1">
        <Slide
          label="Volume"
          value={value}
          min={0}
          max={2}
          step={0.01}
          shown={percent(value)}
          rest={1}
          disabled={disabled}
          testId="volume"
          onChange={onChange}
          onDone={onDone}
        />
      </div>
      <Button
        variant="ghost"
        size="icon"
        disabled={disabled}
        aria-pressed={value === 0}
        title={value === 0 ? "Remettre le son" : "Couper le son"}
        onClick={() => {
          onChange(value === 0 ? 1 : 0);
          onDone();
        }}
      >
        {value === 0 ? <VolumeX aria-hidden="true" /> : <Volume2 aria-hidden="true" />}
        <span className="sr-only">{value === 0 ? "Remettre le son" : "Couper le son"}</span>
      </Button>
    </div>
  );
}

function SoundPanel({ sound }: { sound: Sound }) {
  const { edit, editable, change, settle, pick, lengths } = useDesk();
  const off = !editable;
  const { fps } = edit;
  const set = (patch: Partial<Sound>, gesture?: string) =>
    change(setLaid(edit, "sounds", sound.id, patch), gesture && `${gesture}:${sound.id}`);
  const length = lengths.get(sound.asset_id);
  const most = sound.loop || !length ? Infinity : Math.round(length * fps) - sound.start;
  const fades = [
    ["fade_in", "Arrive en"],
    ["fade_out", "S’en va en"],
  ] as const;
  return (
    <Panel name="Son ajouté" testId="sound-panel">
      <div>
        <h2 className="text-sm font-semibold">{sound.label || SOUND_NAMES[sound.kind]}</h2>
        <p className="text-xs text-ink-muted">Un son posé sur le film.</p>
      </div>
      <Choice
        label="Ce que c’est"
        testId="sound-kind"
        value={sound.kind}
        disabled={off}
        options={(Object.keys(SOUND_NAMES) as Sound["kind"][]).map((value) => ({
          value,
          label: SOUND_NAMES[value],
        }))}
        onChange={(kind) => set({ kind })}
      />
      <Length
        frames={sound.frames}
        onChange={(frames) => change(setLaidFrames(edit, "sounds", sound.id, frames, most))}
      />
      <Volume
        value={sound.volume}
        disabled={off}
        onChange={(volume) => set({ volume }, "volume")}
        onDone={settle}
      />
      <Check
        label="Baisse quand quelqu’un parle"
        checked={sound.duck}
        disabled={off}
        testId="duck"
        onChange={(duck) => set({ duck })}
      />
      <Check
        label="Recommence tant que le film dure"
        checked={sound.loop}
        disabled={off}
        testId="loop"
        onChange={(loop) =>
          set(
            loop
              ? { loop, frames: filmFrames(edit) - sound.at }
              : {
                  loop,
                  frames: Math.min(sound.frames, Math.round((length ?? 1) * fps) - sound.start),
                },
          )
        }
      />
      {fades.map(([key, label]) => (
        <Slide
          key={key}
          label={label}
          value={sound[key]}
          min={0}
          max={Math.min(5 * fps, Math.floor(sound.frames / 2))}
          step={1}
          shown={tight(sound[key], fps)}
          rest={0}
          disabled={off}
          testId={key}
          onChange={(v) => set({ [key]: v }, key)}
          onDone={settle}
        />
      ))}
      <div className="border-t border-line pt-3">
        <Button
          variant="outline"
          size="sm"
          disabled={off}
          data-testid="remove"
          onClick={() => {
            change(removeLaid(edit, "sounds", sound.id));
            pick(null);
          }}
        >
          <Trash2 aria-hidden="true" />
          Retirer du film
        </Button>
      </div>
    </Panel>
  );
}

function TitlePanel({ title }: { title: Title }) {
  const { edit, editable, change, settle, pick } = useDesk();
  const id = useId();
  const [erased, setErased] = useState(false); // a title always says something: kept on screen only
  const off = !editable;
  const { fps } = edit;
  const set = (patch: Partial<Title>, gesture?: string) =>
    change(setLaid(edit, "titles", title.id, patch), gesture && `${gesture}:${title.id}`);
  return (
    <Panel name="Titre" testId="title-panel">
      <div className="flex flex-col gap-1.5">
        <label htmlFor={id} className="text-sm font-semibold">
          Titre
        </label>
        <textarea
          id={id}
          rows={2}
          maxLength={200}
          value={erased ? "" : title.text}
          disabled={off}
          data-testid="title-text"
          onChange={(e) => {
            const text = e.target.value;
            setErased(!text.trim());
            if (text.trim()) set({ text }, "text");
          }}
          onBlur={() => {
            setErased(false);
            settle();
          }}
          className="rounded-chip border border-line-strong bg-canvas px-2 py-1.5 text-sm"
        />
        <p className="text-xs text-ink-muted">
          Glissez-le sur l’image pour le placer. Il est écrit dans tous les fichiers.
        </p>
      </div>
      <Choice
        label="Allure"
        testId="title-look"
        value={title.look}
        disabled={off}
        options={[
          { value: "plain", label: "Lettres seules" },
          { value: "band", label: "Sur un bandeau" },
        ]}
        onChange={(look) => set({ look })}
      />
      <Slide
        label="Taille"
        value={title.size}
        min={0.03}
        max={0.3}
        step={0.005}
        shown={percent(title.size)}
        rest={0.09}
        disabled={off}
        testId="title-size"
        onChange={(size) => set({ size }, "size")}
        onDone={settle}
      />
      <label className="flex items-center gap-2 text-xs">
        <span className="flex-1">Couleur</span>
        <input
          type="color"
          value={title.colour}
          disabled={off}
          onChange={(e) => set({ colour: e.target.value }, "colour")}
        />
      </label>
      <Length
        frames={title.frames}
        onChange={(frames) => change(setLaidFrames(edit, "titles", title.id, frames))}
      />
      <Slide
        label="Apparaît et disparaît en"
        value={title.fade}
        min={0}
        max={fps}
        step={1}
        shown={tight(title.fade, fps)}
        rest={6}
        disabled={off}
        onChange={(fade) => set({ fade }, "fade")}
        onDone={settle}
      />
      <div className="border-t border-line pt-3">
        <Button
          variant="outline"
          size="sm"
          disabled={off}
          data-testid="remove"
          onClick={() => {
            change(removeLaid(edit, "titles", title.id));
            pick(null);
          }}
        >
          <Trash2 aria-hidden="true" />
          Retirer du film
        </Button>
      </div>
    </Panel>
  );
}

const KEYS: [string, string][] = [
  ["Espace", "Lire, arrêter"],
  ["S", "Couper ici"],
  ["Suppr", "Retirer ce qui est choisi"],
  ["← →", "Une image, dix avec Maj"],
  ["↑ ↓", "D’une coupe à l’autre"],
  ["I, O", "Commencer ici, finir ici"],
  ["D", "Dupliquer"],
  ["R", "Revoir la coupe"],
  ["Ctrl Z", "Revenir en arrière"],
];

/** Nothing is picked: the whole film. */
function FilmPanel() {
  const { edit, editable, change, settle } = useDesk();
  const last = edit.pieces.at(-1)?.frames ?? 1;
  return (
    <Panel name="Le film" testId="film-panel">
      <div>
        <h2 className="text-sm font-semibold">Le film</h2>
        <p className="text-xs text-ink-muted">
          {edit.pieces.length} morceau{edit.pieces.length > 1 ? "x" : ""},{" "}
          {tight(filmFrames(edit), edit.fps)}. Choisissez un plan, un son ou un titre pour le
          régler.
        </p>
      </div>
      <Slide
        label="Fondu au noir à la fin"
        value={edit.ending}
        min={0}
        max={Math.min(3 * edit.fps, last)}
        step={1}
        shown={edit.ending ? tight(edit.ending, edit.fps) : "Non"}
        rest={0}
        disabled={!editable}
        testId="ending"
        onChange={(ending) => change({ ...edit, ending }, "ending")}
        onDone={settle}
      />
      <Section title="Au clavier">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-xs">
          {KEYS.map(([key, what]) => (
            <div key={key} className="contents">
              <dt>
                <kbd className="rounded border border-line-strong bg-raised px-1.5 py-0.5 font-sans whitespace-nowrap">
                  {key}
                </kbd>
              </dt>
              <dd className="text-ink-muted">{what}</dd>
            </div>
          ))}
        </dl>
      </Section>
    </Panel>
  );
}
