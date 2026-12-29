"use client";

import {
  Captions,
  LoaderCircle,
  Pause,
  Play,
  Repeat,
  SkipBack,
  SkipForward,
  TriangleAlert,
} from "lucide-react";
import { type PointerEvent, useEffect, useMemo, useRef } from "react";
import { useStore } from "zustand";
import { Button } from "@/components/ui/button";
import { type Title, captionsOf, filmFrames, startsOf, stripsOf, titlesAt } from "@/lib/film";
import { setLaid, timecode } from "@/lib/film-edit";
import { cn } from "@/lib/utils";
import { follow, useDesk } from "./desk-context";

/** The short side of the drawn image: sharp on a screen, light for the machine. */
const SIDE = 720;

function sizeOf(aspect: string): [number, number] {
  const [w = 9, h = 16] = aspect.split(":").map(Number);
  const k = SIDE / Math.min(w, h);
  return [Math.round(w * k), Math.round(h * k)];
}

/** The film as it is now: its image, its titles and its subtitles where the file has them. */
export function FilmScreenView({ captions: withCaptions }: { captions: boolean }) {
  const { player, table } = useDesk();
  const canvas = useRef<HTMLCanvasElement>(null);
  const blind = useStore(player.state, (s) => s.blind);
  const missing = useStore(player.state, (s) => s.missing);
  const waiting = useStore(player.state, (s) => s.waiting);
  const [width, height] = sizeOf(table.aspect);
  useEffect(() => player.attach(canvas.current!), [player]);
  return (
    <div
      data-testid="film-screen"
      style={{ aspectRatio: `${width} / ${height}`, containerType: "size" }}
      className="relative h-full max-w-full overflow-hidden rounded-chip bg-black"
    >
      <canvas
        ref={canvas}
        width={width}
        height={height}
        aria-label="Le film tel qu’il est monté"
        role="img"
        className="size-full"
        onClick={() => player.toggle()}
      />
      <Overlays captions={withCaptions} />
      {waiting && (
        <span
          role="status"
          className="absolute top-2 left-2 inline-flex items-center gap-1.5 rounded-chip bg-canvas/80 px-2 py-1 text-xs"
        >
          <LoaderCircle aria-hidden="true" className="size-3.5 motion-safe:animate-spin" />
          Un clip arrive
        </span>
      )}
      {(blind || missing) && (
        <p
          role="alert"
          className="absolute inset-x-2 bottom-2 flex items-start gap-1.5 rounded-chip bg-danger-soft p-2 text-xs text-danger"
        >
          <TriangleAlert aria-hidden="true" className="size-4 shrink-0" />
          {blind
            ? "Ce navigateur ne sait pas montrer le montage en direct. Vos changements sont gardés, et le film se fabrique quand même."
            : "Un fichier du montage n’arrive pas. Vérifiez votre connexion, puis relancez la lecture."}
        </p>
      )}
    </div>
  );
}

function Overlays({ captions: withCaptions }: { captions: boolean }) {
  const { player, edit, lengths, said, table, picked } = useDesk();
  const frame = useStore(player.state, (s) => s.frame);
  const { settings, aspect } = table;
  const captions = useMemo(
    () =>
      captionsOf(
        stripsOf(edit, lengths, settings),
        said,
        settings.captions.min_s,
        filmFrames(edit) / edit.fps,
      ),
    [edit, lengths, said, settings],
  );
  const now = frame / edit.fps;
  const caption = withCaptions && captions.find((c) => c.start_s <= now && now < c.end_s);
  const [w = 9, h = 16] = aspect.split(":").map(Number);
  const look = settings.captions;
  const safe = h > w ? look.vertical : look.other;
  // The subtitle format counts a letter with the space around it (captions.py, `LETTER`).
  const size = (look.size / 1.21) * 100;
  return (
    <>
      {caption && (
        <p
          data-testid="film-caption"
          style={{
            left: `${safe.left * 100}%`,
            right: `${safe.right * 100}%`,
            bottom: `${safe.bottom * 100}%`,
            fontSize: `${size}cqmin`,
            WebkitTextStroke: `${look.edge * 200}cqmin #101010`,
            paintOrder: "stroke fill",
          }}
          className="pointer-events-none absolute text-center leading-[1.21] font-bold whitespace-pre text-white"
        >
          {caption.lines.join("\n")}
        </p>
      )}
      {titlesAt(edit, frame).map(({ title, opacity }) => (
        <TitleView
          key={title.id}
          title={title}
          opacity={picked?.id === title.id ? Math.max(opacity, 0.35) : opacity}
        />
      ))}
    </>
  );
}

/** A title over the image, moved with the hand. */
function TitleView({ title, opacity }: { title: Title; opacity: number }) {
  const { edit, editable, picked, pick, change, settle } = useDesk();
  const box = useRef<HTMLButtonElement>(null);
  const on = picked?.id === title.id;
  const band = title.look === "band";
  const move = (event: PointerEvent) => {
    pick({ list: "titles", id: title.id });
    const frame = box.current?.parentElement?.getBoundingClientRect();
    if (!editable || !frame) return;
    event.preventDefault();
    follow(
      event,
      (dx, dy) => {
        const near = (v: number) => (Math.abs(v - 0.5) < 0.015 ? 0.5 : Math.min(Math.max(v, 0), 1));
        change(
          setLaid(edit, "titles", title.id, {
            x: +near(title.x + dx / frame.width).toFixed(4),
            y: +near(title.y + dy / frame.height).toFixed(4),
          }),
          `place:${title.id}`,
        );
      },
      settle,
    );
  };
  return (
    <button
      ref={box}
      type="button"
      data-testid="film-title"
      onPointerDown={move}
      aria-label={`Titre « ${title.text} »`}
      style={{
        left: `${title.x * 100}%`,
        top: `${title.y * 100}%`,
        fontSize: `${title.size * 100}cqmin`,
        color: title.colour,
        opacity,
        ...(band
          ? { padding: "0.18em", background: "rgb(16 16 16 / 0.75)" }
          : { WebkitTextStroke: "0.1em #101010", paintOrder: "stroke fill" }),
      }}
      className={cn(
        "absolute -translate-x-1/2 -translate-y-1/2 cursor-move touch-none text-center leading-[1.21] font-bold whitespace-pre",
        on && "outline-2 outline-offset-4 outline-ink outline-dashed",
      )}
    >
      {title.text}
    </button>
  );
}

/** Where the film is: read by itself, so that the table is not drawn again at every image. */
export function Clock() {
  const { player, edit } = useDesk();
  const frame = useStore(player.state, (s) => s.frame);
  return (
    <output
      data-testid="film-clock"
      data-frame={frame}
      aria-label="Instant du film"
      className="text-sm tabular-nums"
    >
      {timecode(frame, edit.fps)}
      <span className="text-ink-muted"> / {timecode(filmFrames(edit), edit.fps)}</span>
    </output>
  );
}

/** The next cut in a direction, from where the film is. */
export function cutFrom(edit: { pieces: { frames: number }[] }, frame: number, way: 1 | -1) {
  const cuts = [...startsOf(edit.pieces), Math.max(filmFrames(edit as never) - 1, 0)];
  return way > 0
    ? (cuts.find((at) => at > frame) ?? cuts.at(-1)!)
    : ([...cuts].reverse().find((at) => at < frame) ?? 0);
}

/** Play, go from cut to cut, see a cut again. */
export function Transport({
  captions,
  onCaptions,
}: {
  captions: boolean;
  onCaptions: (on: boolean) => void;
}) {
  const { player, edit } = useDesk();
  const playing = useStore(player.state, (s) => s.playing || s.waiting);
  const go = (way: 1 | -1) => player.seek(cutFrom(edit, player.state.getState().frame, way));
  /** A second before the nearest cut to a second after it. */
  const again = () => {
    const { frame } = player.state.getState();
    const cuts = startsOf(edit.pieces).slice(1);
    const cut = cuts.reduce(
      (a, b) => (Math.abs(b - frame) < Math.abs(a - frame) ? b : a),
      cuts[0] ?? 0,
    );
    player.pause();
    player.seek(cut - edit.fps);
    void player.play(cut + edit.fps);
  };
  return (
    <div className="flex flex-wrap items-center justify-center gap-1">
      <Clock />
      <span className="w-2" />
      <Button variant="ghost" size="icon" onClick={() => go(-1)} title="Coupe d’avant (↑)">
        <SkipBack aria-hidden="true" />
        <span className="sr-only">Coupe d’avant</span>
      </Button>
      <Button
        variant="outline"
        size="icon"
        data-testid="film-play"
        aria-pressed={playing}
        onClick={() => player.toggle()}
        title="Lire ou arrêter (Espace)"
      >
        {playing ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
        <span className="sr-only">{playing ? "Arrêter" : "Lire"}</span>
      </Button>
      <Button variant="ghost" size="icon" onClick={() => go(1)} title="Coupe d’après (↓)">
        <SkipForward aria-hidden="true" />
        <span className="sr-only">Coupe d’après</span>
      </Button>
      <Button
        variant="ghost"
        size="sm"
        disabled={edit.pieces.length < 2}
        onClick={again}
        title="Une seconde avant la coupe la plus proche, une seconde après (R)"
        data-testid="see-cut"
      >
        <Repeat aria-hidden="true" />
        Revoir la coupe
      </Button>
      <Button
        variant="ghost"
        size="icon"
        aria-pressed={captions}
        onClick={() => onCaptions(!captions)}
        title={captions ? "Cacher les sous-titres" : "Montrer les sous-titres"}
      >
        <Captions aria-hidden="true" className={cn(!captions && "opacity-40")} />
        <span className="sr-only">Sous-titres</span>
      </Button>
    </div>
  );
}
