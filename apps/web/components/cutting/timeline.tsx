"use client";

import {
  Blend,
  Circle,
  Film,
  type LucideIcon,
  Music,
  Type,
  Volume2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import {
  type DragEvent,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useStore } from "zustand";
import { Button } from "@/components/ui/button";
import {
  type Piece,
  type Sound,
  type Strip,
  type Title,
  filmFrames,
  material,
  startsOf,
  stripsOf,
} from "@/lib/film";
import {
  SHORTEST,
  SOUND_NAMES,
  moveLaid,
  movePiece,
  nearestCut,
  pieceName,
  rowsOf,
  setFrames,
  setLaidFrames,
  snapped,
  tight,
  timecode,
  trimLaidStart,
  trimStart,
} from "@/lib/film-edit";
import { STILLS_PER_S, WAVE_PER_S, useDrawing } from "@/lib/film-drawings";
import { cn } from "@/lib/utils";
import { type Desk, follow, useDesk } from "./desk-context";

const GUTTER = 84;
/** Room after the last image, to lengthen it. */
const AFTER = 120;
const IMAGE_ROW = 64;
/** An edge this close to a mark goes to it, in pixels. */
const NEAR = 8;

/** The marks an edge goes to: the cuts, the film's instant, the other edges. */
function marksOf({ edit, player, magnet }: Desk, except?: string): number[] {
  if (!magnet) return [];
  const laid = [...edit.sounds, ...edit.titles].filter((x) => x.id !== except);
  return [
    ...startsOf(edit.pieces),
    filmFrames(edit),
    player.state.getState().frame,
    ...laid.flatMap((x) => [x.at, x.at + x.frames]),
  ];
}

/** S14, the timeline: the images one after the other, what is heard under them. */
export function Timeline({ tools }: { tools: ReactNode }) {
  const desk = useDesk();
  const { edit, player, table, lengths, carried } = desk;
  const scroller = useRef<HTMLDivElement>(null);
  const lane = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  const [scale, setScale] = useState<number | null>(null);
  // While its beginning is pulled, a piece keeps its end where it is.
  const [pulled, setPulled] = useState<{ index: number; frames: number } | null>(null);
  const [falls, setFalls] = useState<number | null>(null);
  const film = filmFrames(edit);

  useLayoutEffect(() => {
    const box = scroller.current;
    if (!box) return;
    const watch = new ResizeObserver(() => setRoom(box.clientWidth));
    watch.observe(box);
    return () => watch.disconnect();
  }, []);
  const fit = Math.max((room - GUTTER - AFTER) / Math.max(film, 1), 0.2);
  const px = scale ?? fit;
  const zoom = (by: number) => setScale(Math.min(Math.max(px * by, Math.min(fit, 0.5)), 40));

  const starts = startsOf(edit.pieces).map((start, n) =>
    pulled && n >= pulled.index ? start + pulled.frames : start,
  );
  const strips = useMemo(
    () => stripsOf(edit, lengths, table.settings).filter((s) => s.voice),
    [edit, lengths, table.settings],
  );
  const frameAt = (clientX: number) =>
    (clientX - (lane.current?.getBoundingClientRect().left ?? 0)) / px;

  /** The film stays on screen while it plays. */
  const keepInView = (x: number) => {
    const box = scroller.current;
    if (!box || !player.state.getState().playing) return;
    if (x > box.scrollLeft + box.clientWidth - 40 || x < box.scrollLeft + GUTTER)
      box.scrollLeft = x - GUTTER - 40;
  };
  const scrub = (event: PointerEvent) => {
    if (event.button !== 0) return;
    event.preventDefault();
    player.pause();
    player.seek(frameAt(event.clientX));
    follow(
      event,
      (_dx, _dy, e) => player.seek(frameAt(e.clientX)),
      () => undefined,
    );
  };
  const over = (event: DragEvent) => {
    const what = carried();
    if (!what || !desk.editable) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    const at = frameAt(event.clientX);
    const laid = what.kind === "title" || (what.kind === "file" && what.asset.kind === "audio");
    setFalls(laid ? Math.max(at, 0) : [...startsOf(edit.pieces), film][nearestCut(edit, at)]!);
  };
  const drop = (event: DragEvent) => {
    const what = carried();
    setFalls(null);
    if (!what) return;
    event.preventDefault();
    desk.add(what, Math.round(Math.max(frameAt(event.clientX), 0)));
  };

  const titles = rowsOf(edit.titles);
  const sounds = rowsOf(edit.sounds);
  return (
    <section aria-label="Ligne de temps" className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-1.5 pb-1.5">
        {tools}
        <Zoom zoom={zoom} whole={() => setScale(null)} />
      </div>
      <div
        ref={scroller}
        data-testid="timeline"
        data-scale={px}
        tabIndex={0}
        role="region"
        aria-label="Images, titres et sons du film"
        onDragOver={over}
        onDragLeave={() => setFalls(null)}
        onDrop={drop}
        onWheel={(e) => {
          if (e.ctrlKey || e.metaKey) zoom(e.deltaY < 0 ? 1.15 : 1 / 1.15);
        }}
        className="min-h-0 flex-1 overflow-auto rounded-card bg-panel"
      >
        <div
          style={{ width: GUTTER + film * px + AFTER }}
          className="relative flex min-h-full flex-col gap-1 pb-3"
        >
          <Row className="sticky top-0 z-30 h-7 bg-panel">
            <div
              ref={lane}
              data-testid="ruler"
              onPointerDown={scrub}
              className="absolute inset-0 cursor-ew-resize touch-none"
            >
              <Ruler film={film} fps={edit.fps} px={px} />
            </div>
          </Row>
          {titles.map((row, n) => (
            <Row key={n} icon={Type} label={n === 0 ? "Titres" : ""} className="h-7">
              {row.map((title) => (
                <Laid key={title.id} list="titles" item={title} px={px} name={title.text} />
              ))}
            </Row>
          ))}
          <Row icon={Film} label="Images" style={{ height: IMAGE_ROW }}>
            <div
              role="list"
              aria-label="Les images du film"
              className="absolute inset-0"
              onPointerDown={(e) => e.target === e.currentTarget && scrub(e)}
            >
              {edit.pieces.map((piece, n) => (
                <PieceBox
                  key={piece.id}
                  piece={piece}
                  index={n}
                  start={starts[n]!}
                  px={px}
                  frameAt={frameAt}
                  onPull={(frames) => setPulled(frames === null ? null : { index: n, frames })}
                  onFalls={setFalls}
                />
              ))}
            </div>
          </Row>
          <Row icon={Volume2} label="Leur son" className="h-9">
            {strips.map((strip) => {
              const n = edit.pieces.findIndex((p) => p.id === strip.of);
              const late = pulled && n >= pulled.index ? pulled.frames : 0;
              return (
                <ClipSound
                  key={strip.of}
                  strip={strip}
                  left={(strip.at * edit.fps + late) * px}
                  width={strip.seconds * edit.fps * px}
                />
              );
            })}
          </Row>
          {sounds.map((row, n) => (
            <Row key={n} icon={Music} label={n === 0 ? "Sons ajoutés" : ""} className="h-9">
              {row.map((sound) => (
                <Laid
                  key={sound.id}
                  list="sounds"
                  item={sound}
                  px={px}
                  name={`${SOUND_NAMES[sound.kind]} · ${sound.label}`}
                />
              ))}
            </Row>
          ))}
          {falls !== null && (
            <span
              data-testid="falls-here"
              aria-hidden="true"
              style={{ left: GUTTER + falls * px - 1.5 }}
              className="pointer-events-none absolute top-7 bottom-0 z-20 w-[3px] rounded bg-canonical"
            />
          )}
          <Playhead px={px} onMove={keepInView} />
        </div>
      </div>
    </section>
  );
}

function Zoom({ zoom, whole }: { zoom: (by: number) => void; whole: () => void }) {
  return (
    <div className="ml-auto flex items-center gap-1">
      <Button variant="ghost" size="icon" onClick={() => zoom(1 / 1.4)} title="Voir plus large (−)">
        <ZoomOut aria-hidden="true" />
        <span className="sr-only">Voir plus large</span>
      </Button>
      <Button variant="ghost" size="sm" onClick={whole} data-testid="zoom-whole">
        Tout le film
      </Button>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => zoom(1.4)}
        title="Voir de plus près (+)"
        data-testid="zoom-in"
      >
        <ZoomIn aria-hidden="true" />
        <span className="sr-only">Voir de plus près</span>
      </Button>
    </div>
  );
}

function Row({
  icon: Icon,
  label,
  className,
  style,
  children,
}: {
  icon?: LucideIcon;
  label?: string;
  className?: string;
  style?: { height: number };
  children: ReactNode;
}) {
  return (
    <div className={cn("flex shrink-0", className)} style={style}>
      <div
        style={{ width: GUTTER }}
        className="sticky left-0 z-20 flex shrink-0 items-center gap-1.5 bg-panel pl-2 text-xs text-ink-muted"
      >
        {label && Icon && <Icon aria-hidden="true" className="size-3.5 shrink-0" />}
        <span className="leading-tight">{label}</span>
      </div>
      <div className="relative min-w-0 flex-1">{children}</div>
    </div>
  );
}

function Ruler({ film, fps, px }: { film: number; fps: number; px: number }) {
  const steps = [1, 2, 6, 12, 24, 48, 120, 240, 720, 1440].map((n) => (n * fps) / 24);
  const step = steps.find((n) => n * px >= 56) ?? steps.at(-1)!;
  return (
    <>
      {Array.from({ length: Math.floor(film / step) + 1 }, (_, n) => (
        <span
          key={n}
          style={{ left: n * step * px }}
          className="absolute inset-y-0 border-l border-line-strong pt-1 pl-1 text-[0.65rem] text-ink-muted tabular-nums select-none"
        >
          {step >= fps ? `${(n * step) / fps}\u202fs` : timecode(n * step, fps)}
        </span>
      ))}
    </>
  );
}

function Playhead({ px, onMove }: { px: number; onMove: (x: number) => void }) {
  const { player } = useDesk();
  const frame = useStore(player.state, (s) => s.frame);
  const x = GUTTER + frame * px;
  const seen = useEffectEvent(onMove);
  useEffect(() => seen(x), [x]);
  return (
    <span
      data-testid="playhead"
      aria-hidden="true"
      style={{ left: x }}
      className="pointer-events-none absolute inset-y-0 z-[35] w-px bg-white before:absolute before:top-5 before:-left-[5px] before:border-x-[5px] before:border-t-[7px] before:border-x-transparent before:border-t-white"
    />
  );
}

/** An edge one pulls, or moves image by image with the arrows. */
function Edge({
  side,
  name,
  on,
  onPull,
  onNudge,
}: {
  side: "start" | "end";
  name: string;
  on: boolean;
  onPull: (event: PointerEvent) => void;
  onNudge: (frames: number) => void;
}) {
  return (
    <button
      type="button"
      data-testid={`trim-${side}`}
      aria-label={`${side === "start" ? "Début" : "Fin"} de ${name}`}
      title="Tirer pour raccourcir ou rallonger ; flèches : une image"
      tabIndex={on ? 0 : -1}
      onPointerDown={onPull}
      onKeyDown={(e: KeyboardEvent) => {
        if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
        e.preventDefault();
        e.stopPropagation();
        onNudge((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 10 : 1));
      }}
      className={cn(
        "absolute inset-y-0 z-10 w-2.5 cursor-col-resize touch-none after:absolute after:inset-y-1 after:left-1/2 after:w-1 after:-translate-x-1/2 after:rounded-full",
        side === "start" ? "left-0" : "right-0",
        on ? "after:bg-white" : "after:bg-white/0 hover:after:bg-white/80",
      )}
    />
  );
}

function PieceBox({
  piece,
  index,
  start,
  px,
  frameAt,
  onPull,
  onFalls,
}: {
  piece: Piece;
  index: number;
  start: number;
  px: number;
  frameAt: (clientX: number) => number;
  /** How far its beginning was pulled, while it is. */
  onPull: (frames: number | null) => void;
  /** Where it would fall. */
  onFalls: (frame: number | null) => void;
}) {
  const desk = useDesk();
  const { edit, editable, picked, pick, change, settle, player, lengths, table } = desk;
  const [moved, setMoved] = useState<number | null>(null);
  const on = picked?.id === piece.id;
  const name = pieceName(piece, table);
  const width = piece.frames * px;
  const there = Math.min(material(piece, lengths, edit.fps), piece.frames);
  const chosen = { list: "pieces" as const, id: piece.id };

  /** Taken by its middle: put elsewhere, or only looked at. */
  const take = (event: PointerEvent) => {
    if (event.button !== 0) return;
    event.preventDefault();
    (event.currentTarget as HTMLElement).focus();
    pick(chosen);
    const others = edit.pieces.filter((p) => p.id !== piece.id);
    const middles = startsOf(edit.pieces).flatMap((s, n) =>
      n === index ? [] : [s + edit.pieces[n]!.frames / 2],
    );
    let to: number | null = null;
    follow(
      event,
      (dx, _dy, e) => {
        if (!editable || (to === null && Math.abs(dx) < 6)) return;
        const at = frameAt(e.clientX);
        to = middles.filter((m) => m < at).length;
        setMoved(dx);
        const starts = startsOf(edit.pieces);
        onFalls(to <= index ? starts[to]! : starts[to]! + edit.pieces[to]!.frames);
      },
      (e) => {
        setMoved(null);
        onFalls(null);
        if (to === null) {
          player.pause();
          player.seek(frameAt(e.clientX));
        } else if (to !== index && to <= others.length) {
          change(movePiece(edit, piece.id, to));
        }
      },
    );
  };
  const edge = (side: "start" | "end") => (event: PointerEvent) => {
    if (event.button !== 0 || !editable) return;
    event.preventDefault();
    event.stopPropagation();
    pick(chosen);
    player.pause();
    const marks = marksOf(desk).filter(
      (m) => m !== (side === "start" ? start : start + piece.frames),
    );
    const most = table.settings.max_s * edit.fps;
    follow(
      event,
      (dx) => {
        const from = side === "start" ? start : start + piece.frames;
        const by = Math.round(snapped(from + dx / px, marks, NEAR / px) - from);
        const next =
          side === "start"
            ? trimStart(edit, piece.id, by)
            : setFrames(edit, piece.id, piece.frames + by, most);
        change(next, `${side}:${piece.id}`);
        const now = next.pieces[index]!;
        if (side === "start") onPull(piece.frames - now.frames);
        player.seek(side === "start" ? start : start + now.frames - 1);
      },
      () => {
        onPull(null);
        settle();
      },
    );
  };
  const nudge = (side: "start" | "end") => (by: number) => {
    if (!editable) return;
    const next =
      side === "start"
        ? trimStart(edit, piece.id, by)
        : setFrames(edit, piece.id, piece.frames + by, table.settings.max_s * edit.fps);
    change(next, `${side}:${piece.id}`);
    player.seek(side === "start" ? start : start + next.pieces[index]!.frames - 1);
  };
  const Join = piece.join.kind === "dissolve" ? Blend : Circle;
  return (
    <div
      role="listitem"
      data-testid="piece"
      data-id={piece.id}
      data-frames={piece.frames}
      data-start={start}
      style={{
        left: start * px,
        width: Math.max(width - 1, 2),
        transform: moved === null ? undefined : `translateX(${moved}px)`,
      }}
      className={cn(
        "absolute inset-y-0 overflow-hidden rounded-[4px] bg-overlay",
        on && "z-10 ring-2 ring-white",
        moved !== null && "z-20 opacity-70",
      )}
    >
      <Pictures piece={piece} px={px} />
      {there < piece.frames && (
        <span
          title="Le clip est fini : sa dernière image reste"
          data-testid="held"
          style={{ left: there * px }}
          className="absolute inset-y-0 right-0 bg-canvas/50 hatched"
        />
      )}
      <button
        type="button"
        aria-pressed={on}
        aria-label={`${name}, ${tight(piece.frames, edit.fps)}`}
        onPointerDown={take}
        onKeyDown={(e) => e.key === "Enter" && pick(chosen)}
        className="absolute inset-0 cursor-grab touch-none text-left active:cursor-grabbing"
      >
        <span className="absolute inset-x-0 top-0 flex gap-1 bg-linear-to-b from-black/80 to-transparent px-2 pt-0.5 pb-2 text-[0.65rem] whitespace-nowrap text-white">
          <span className="font-medium">{name}</span>
          <span className="tabular-nums opacity-80">{tight(piece.frames, edit.fps)}</span>
          {piece.speed !== 1 && (
            <span className="opacity-80">
              ×{piece.speed.toLocaleString("fr-FR", { maximumFractionDigits: 2 })}
            </span>
          )}
        </span>
      </button>
      {piece.join.kind !== "cut" && piece.join.frames > 0 && (
        <span
          title="Passage depuis l’image d’avant"
          style={{ width: Math.min(piece.join.frames, piece.frames) * px }}
          className="pointer-events-none absolute bottom-0 left-0 flex h-4 items-center justify-center bg-canonical/80 text-canvas"
        >
          <Join aria-hidden="true" className="size-3 shrink-0" />
        </span>
      )}
      {editable && width > 3 * SHORTEST && (
        <>
          <Edge side="start" name={name} on={on} onPull={edge("start")} onNudge={nudge("start")} />
          <Edge side="end" name={name} on={on} onPull={edge("end")} onNudge={nudge("end")} />
        </>
      )}
    </div>
  );
}

/** Its images one after the other, at the instants they are shown. */
function Pictures({ piece, px }: { piece: Piece; px: number }) {
  const { drawings, assets, edit, srcOf, table } = useDesk();
  const stills = useDrawing<string[]>(
    drawings,
    "clip",
    piece.kind === "clip" ? piece.asset_id : null,
  );
  if (piece.kind === "colour")
    return (
      <span aria-hidden="true" className="absolute inset-0" style={{ background: piece.colour }} />
    );
  const asset = piece.asset_id ? assets.get(piece.asset_id) : undefined;
  const [w = 9, h = 16] = table.aspect.split(":").map(Number);
  const ratio = asset?.width && asset.height ? asset.width / asset.height : w / h;
  const tile = IMAGE_ROW * ratio;
  const still = asset?.thumbnail_asset_id ?? (piece.kind === "image" ? asset?.id : null);
  const plain = still ? srcOf(still) : null;
  const count = Math.min(Math.ceil((piece.frames * px) / tile), 300);
  return (
    <span aria-hidden="true" className="absolute inset-0 flex overflow-hidden">
      {Array.from({ length: count }, (_, n) => {
        const s = (piece.start + ((n * tile) / px) * piece.speed) / edit.fps;
        const src = stills?.[Math.min(Math.round(s * STILLS_PER_S), stills.length - 1)] ?? plain;
        return src ? (
          // eslint-disable-next-line @next/next/no-img-element -- drawn here, at its own ratio
          <img
            key={n}
            src={src}
            alt=""
            draggable={false}
            style={{ width: tile }}
            className="h-full max-w-none shrink-0 object-cover"
          />
        ) : null;
      })}
    </span>
  );
}

/** How loud a stretch of a sound is, drawn. */
function Wave({
  source,
  from,
  seconds,
  loop,
}: {
  source: string;
  from: number;
  seconds: number;
  loop?: boolean;
}) {
  const { drawings } = useDesk();
  const wave = useDrawing<number[]>(drawings, "wave", source);
  const path = useMemo(() => {
    if (!wave?.length) return null;
    const first = Math.round(from * WAVE_PER_S);
    const count = Math.max(Math.round(seconds * WAVE_PER_S), 1);
    const every = Math.max(Math.floor(count / 1500), 1);
    const at = (n: number) => wave[loop ? (first + n) % wave.length : first + n] ?? 0;
    const points = Array.from({ length: Math.ceil(count / every) }, (_, n) => at(n * every) ** 0.6);
    const up = points.map((v, n) => `${n * every},${(1 - v).toFixed(3)}`);
    const down = points.map((v, n) => `${n * every},${(1 + v).toFixed(3)}`).reverse();
    return { count, d: `M${[...up, ...down].join("L")}Z` };
  }, [wave, from, seconds, loop]);
  if (!path) return null;
  return (
    <svg
      aria-hidden="true"
      viewBox={`0 0 ${path.count} 2`}
      preserveAspectRatio="none"
      className="pointer-events-none absolute inset-0 size-full text-ink-muted/60"
    >
      <path d={path.d} fill="currentColor" />
    </svg>
  );
}

function ClipSound({ strip, left, width }: { strip: Strip; left: number; width: number }) {
  const { edit, picked, pick } = useDesk();
  const on = picked?.id === strip.of;
  return (
    <button
      type="button"
      data-testid="clip-sound"
      data-of={strip.of}
      tabIndex={-1}
      aria-label={`Son du clip, ${tight(strip.seconds * edit.fps, edit.fps)}`}
      onClick={() => pick({ list: "pieces", id: strip.of })}
      style={{ left, width: Math.max(width - 1, 2) }}
      className={cn(
        "absolute inset-y-0 overflow-hidden rounded-[4px] bg-raised/80 ring-1 ring-line ring-inset",
        on && "ring-ink",
      )}
    >
      <Wave source={strip.source} from={strip.start} seconds={strip.seconds * strip.speed} />
    </button>
  );
}

/** A sound or a title: it lies on the film, wherever one puts it. */
function Laid({
  list,
  item,
  px,
  name,
}: {
  list: "sounds" | "titles";
  item: Sound | Title;
  px: number;
  name: string;
}) {
  const desk = useDesk();
  const { edit, editable, picked, pick, change, settle, lengths, player } = desk;
  const on = picked?.id === item.id;
  const sound = "asset_id" in item ? item : null;
  const length = sound && lengths.get(sound.asset_id);
  const most =
    sound && !sound.loop && length
      ? Math.max(Math.round(length * edit.fps) - sound.start, 1)
      : Infinity;
  const marks = () => marksOf(desk, item.id);
  const near = NEAR / px;
  const grab = (move: (by: number, marks: number[]) => void) => (event: PointerEvent) => {
    if (event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    (event.currentTarget as HTMLElement).focus();
    pick({ list, id: item.id });
    if (!editable) return;
    const there = marks();
    follow(event, (dx) => move(dx / px, there), settle);
  };
  const body = grab((by, there) => {
    if (Math.abs(by * px) < 3) return;
    const start = item.at + by;
    const first = snapped(start, there, near);
    const last = snapped(start + item.frames, there, near) - item.frames;
    // The closest of its two edges leads.
    const at = first !== start && Math.abs(first - start) <= Math.abs(last - start) ? first : last;
    change(moveLaid(edit, list, item.id, at), `at:${item.id}`);
  });
  const pull = (side: "start" | "end") =>
    grab((by, there) => {
      const from = side === "start" ? item.at : item.at + item.frames;
      const to = Math.round(snapped(from + by, there, near) - from);
      change(
        side === "start"
          ? trimLaidStart(edit, list, item.id, to)
          : setLaidFrames(edit, list, item.id, item.frames + to, most),
        `${side}:${item.id}`,
      );
    });
  const nudge = (side: "start" | "end") => (by: number) => {
    if (!editable) return;
    change(
      side === "start"
        ? trimLaidStart(edit, list, item.id, by)
        : setLaidFrames(edit, list, item.id, item.frames + by, most),
      `${side}:${item.id}`,
    );
  };
  return (
    <div
      data-testid={list === "sounds" ? "sound" : "title"}
      data-id={item.id}
      data-at={item.at}
      data-frames={item.frames}
      style={{ left: item.at * px, width: Math.max(item.frames * px - 1, 4) }}
      className={cn(
        "absolute inset-y-0 overflow-hidden rounded-[4px] ring-1 ring-inset",
        list === "sounds"
          ? "bg-approved-soft ring-approved/40"
          : "bg-canonical-soft ring-canonical/40",
        on && "z-10 ring-2 ring-white",
      )}
    >
      {sound && (
        <Wave
          source={sound.asset_id}
          from={sound.start / edit.fps}
          seconds={sound.frames / edit.fps}
          loop={sound.loop}
        />
      )}
      <button
        type="button"
        aria-pressed={on}
        aria-label={`${name}, ${tight(item.frames, edit.fps)}`}
        onPointerDown={body}
        onDoubleClick={() => player.seek(item.at)}
        onKeyDown={(e) => {
          if (e.key === "Enter") pick({ list, id: item.id });
          if (!editable || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
          e.preventDefault();
          e.stopPropagation();
          const by = (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 10 : 1);
          change(moveLaid(edit, list, item.id, item.at + by), `at:${item.id}`);
        }}
        className="absolute inset-0 cursor-grab touch-none px-3 text-left text-[0.65rem] text-ink active:cursor-grabbing"
      >
        <span
          className={cn(
            "block truncate [text-shadow:0_0_3px_black,0_0_3px_black]",
            sound && "absolute inset-x-3 top-0.5",
          )}
        >
          {name}
        </span>
      </button>
      {editable && item.frames * px > 24 && (
        <>
          <Edge side="start" name={name} on={on} onPull={pull("start")} onNudge={nudge("start")} />
          <Edge side="end" name={name} on={on} onPull={pull("end")} onNudge={nudge("end")} />
        </>
      )}
    </div>
  );
}
