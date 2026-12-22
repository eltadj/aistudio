"use client";

import { Pause, Play, SkipBack, SkipForward } from "lucide-react";
import {
  type CSSProperties,
  type PointerEvent,
  useCallback,
  useState,
  useSyncExternalStore,
} from "react";
import {
  DEFAULT_FPS,
  type MediaItem,
  fitBox,
  formatDuration,
  frameAt,
  mediaRatio,
} from "@/lib/media";
import { PairedPlayer } from "@/lib/paired-player";
import { cn } from "@/lib/utils";
import { AudioPlayer } from "./audio-player";
import { IconButton, useSize, useVideoKeys } from "./viewer-parts";

type Mode = "side" | "wipe";
const GAP = 16;
const CAPTION = 24;

/**
 * Two items compared (L2-04): side by side, or one over the other behind a wipe. Two videos
 * share one player: they start, stop, step and seek together, and stop on the same frame.
 */
export function CompareStage({ a, b }: { a: MediaItem; b: MediaItem }) {
  const items = [a, b] as const;
  const [ref, size] = useSize<HTMLDivElement>();
  const [mode, setMode] = useState<Mode>("side");
  const [split, setSplit] = useState(50);
  const seen = a.kind !== "audio" && b.kind !== "audio";
  const wipe = mode === "wipe" && seen;
  const hasVideo = a.kind === "video" || b.kind === "video";
  const shared = useSharedPlayer(a, b);

  const { player } = shared;
  const attachA = useCallback((node: HTMLVideoElement) => player.attach(0, node), [player]);
  const attachB = useCallback((node: HTMLVideoElement) => player.attach(1, node), [player]);

  const height = Math.max(0, size.height - CAPTION);
  // One box for the wipe, A's: B is fitted in it, so the two pictures lie on each other.
  const boxes = wipe
    ? [fitBox(mediaRatio(a), size.width, height), fitBox(mediaRatio(a), size.width, height)]
    : items.map((i) => fitBox(mediaRatio(i), Math.max(0, (size.width - GAP) / 2), height));
  const placed = (index: number): CSSProperties => {
    const box = boxes[index]!;
    const half = (size.width - GAP) / 2;
    const left = wipe
      ? (size.width - box.width) / 2
      : index * (half + GAP) + (half - box.width) / 2;
    return { left, top: (height - box.height) / 2, width: box.width, height: box.height };
  };

  const drag = (event: PointerEvent<HTMLDivElement>) => {
    if (event.type === "pointerdown") event.currentTarget.setPointerCapture(event.pointerId);
    else if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const at = ((event.clientX - rect.left) / rect.width) * 100;
    setSplit(Math.max(0, Math.min(100, Math.round(at))));
  };

  return (
    <div
      data-testid="viewer-compare"
      data-mode={mode}
      data-playing={String(shared.playing)}
      className="flex h-full w-full flex-col gap-2"
    >
      <div ref={ref} className="relative min-h-0 w-full flex-1">
        {size.width > 0 &&
          [0, 1].map((index) => {
            // A is drawn over B, and the wipe cuts A.
            const item = items[index]!;
            const clip = wipe && index === 0 ? `inset(0 ${100 - split}% 0 0)` : undefined;
            return (
              <figure
                key={index}
                data-testid="viewer-compare-pane"
                data-side={index === 0 ? "a" : "b"}
                data-item-id={item.id}
                className={cn("absolute m-0", index === 0 && "z-10")}
                style={placed(index)}
              >
                {item.kind === "video" ? (
                  <video
                    ref={index === 0 ? attachA : attachB}
                    src={item.src}
                    poster={item.thumbSrc ?? undefined}
                    preload="auto"
                    playsInline
                    muted={shared.sound !== index}
                    aria-label={item.label}
                    data-testid="compare-video"
                    data-frame={frameAt(shared.times[index]!, item.fps ?? DEFAULT_FPS)}
                    style={{ clipPath: clip }}
                    className="block h-full w-full bg-black object-contain"
                  />
                ) : item.kind === "audio" ? (
                  <AudioPlayer
                    src={item.src || null}
                    durationMs={item.durationMs}
                    label={item.label}
                    height={96}
                    className="w-full"
                  />
                ) : (
                  // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio
                  <img
                    src={item.src}
                    alt={item.label}
                    draggable={false}
                    style={{ clipPath: clip }}
                    className="block h-full w-full object-contain select-none"
                  />
                )}
                <figcaption
                  className={cn(
                    "absolute top-full h-6 w-full truncate pt-1 text-xs text-ink-muted",
                    !wipe ? "text-center" : index === 0 ? "pr-[50%]" : "pl-[50%] text-right",
                  )}
                >
                  <span className="font-semibold text-ink">{index === 0 ? "A" : "B"}</span> ·{" "}
                  {item.label}
                </figcaption>
              </figure>
            );
          })}
        {wipe && size.width > 0 && (
          <div
            data-testid="viewer-wipe"
            className="absolute z-20 cursor-ew-resize touch-none"
            style={placed(0)}
            onPointerDown={drag}
            onPointerMove={drag}
          >
            <span
              aria-hidden="true"
              className="absolute inset-y-0 w-0.5 -translate-x-1/2 bg-ink shadow-[0_0_0_1px_var(--color-canvas)]"
              style={{ left: `${split}%` }}
            />
          </div>
        )}
      </div>
      <div className="flex min-h-10 w-full flex-wrap items-center justify-center gap-x-4 gap-y-1">
        {hasVideo && <Transport shared={shared} a={a} b={b} />}
        {seen && (
          <div role="group" aria-label="Disposition" className="flex rounded-chip bg-panel p-0.5">
            {(
              [
                ["side", "Côte à côte"],
                ["wipe", "Volet A/B"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={mode === value}
                data-testid={`compare-mode-${value}`}
                onClick={() => setMode(value)}
                className={cn(
                  "h-8 rounded-[calc(var(--radius-chip)-2px)] px-3 text-xs",
                  mode === value ? "bg-overlay font-medium text-ink" : "text-ink-muted",
                )}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {wipe && (
          <input
            type="range"
            min={0}
            max={100}
            value={split}
            aria-label="Position du volet entre A et B"
            data-testid="viewer-wipe-position"
            onChange={(event) => setSplit(Number(event.target.value))}
            className="w-48 accent-ink"
          />
        )}
      </div>
    </div>
  );
}

type Shared = ReturnType<typeof useSharedPlayer>;

/** The one player of the pair: play, one frame back or forward, seek, whose sound. */
function Transport({ shared, a, b }: { shared: Shared; a: MediaItem; b: MediaItem }) {
  const both = a.kind === "video" && b.kind === "video";
  const { player, playing, duration, fps, time, sound, setSound } = shared;
  const frames = Math.max(1, Math.round(duration * fps));
  return (
    <div className="flex min-w-72 flex-1 items-center gap-2" data-testid="compare-transport">
      <IconButton
        label={playing ? "Pause" : both ? "Lire les deux" : "Lecture"}
        shortcut="Space"
        onClick={player.toggle}
        data-testid="compare-play"
      >
        {playing ? <Pause className="size-4" /> : <Play className="size-4" />}
      </IconButton>
      <IconButton label="Image précédente" shortcut="," onClick={() => player.step(-1)}>
        <SkipBack className="size-4" />
      </IconButton>
      <IconButton label="Image suivante" shortcut="." onClick={() => player.step(1)}>
        <SkipForward className="size-4" />
      </IconButton>
      <input
        type="range"
        aria-label={both ? "Position dans les deux vidéos" : "Position dans la vidéo"}
        data-testid="compare-seek"
        min={0}
        max={frames - 1}
        step={1}
        value={Math.min(frameAt(time, fps), frames - 1)}
        aria-valuetext={formatDuration(time * 1000)}
        onChange={(event) => player.seek((Number(event.target.value) + 0.5) / fps)}
        className="min-w-0 flex-1 accent-ink"
      />
      <span className="shrink-0 text-xs text-ink-muted tabular-nums" data-testid="compare-frame">
        {formatDuration(time * 1000)} · image {Math.min(frameAt(time, fps) + 1, frames)}/{frames}
      </span>
      {both && (
        <div role="group" aria-label="Son écouté" className="flex rounded-chip bg-panel p-0.5">
          {(["A", "B"] as const).map((name, index) => (
            <button
              key={name}
              type="button"
              aria-pressed={sound === index}
              aria-label={`Écouter ${name}`}
              title={`Écouter ${name}`}
              data-testid={`compare-sound-${name.toLowerCase()}`}
              onClick={() => setSound(index)}
              className={cn(
                "h-7 rounded-[calc(var(--radius-chip)-2px)] px-2 text-xs",
                sound === index ? "bg-overlay font-medium text-ink" : "text-ink-muted",
              )}
            >
              Son {name}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** The player of the pair, and its keys: Space plays, « , » and « . » step, wherever the
 * focus is in the viewer. */
function useSharedPlayer(a: MediaItem, b: MediaItem) {
  const [player] = useState(() => {
    const length = (i: MediaItem) => (i.kind === "video" && i.durationMs ? i.durationMs / 1000 : 0);
    return new PairedPlayer([a.fps ?? DEFAULT_FPS, b.fps ?? DEFAULT_FPS], [length(a), length(b)]);
  });
  const state = useSyncExternalStore(player.subscribe, player.getState, player.getState);
  const [sound, setSound] = useState(a.kind === "video" ? 0 : 1);
  const video = a.kind === "video" || b.kind === "video";
  useVideoKeys(video ? player : null);
  const leader = PairedPlayer.leader(state);
  return {
    player,
    playing: state.playing,
    times: state.times,
    time: state.position,
    duration: state.durations[leader],
    fps: (leader === 0 ? a.fps : b.fps) ?? DEFAULT_FPS,
    sound,
    setSound,
  };
}
