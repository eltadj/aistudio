"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type WaveSurfer from "wavesurfer.js";
import { formatDuration } from "@/lib/media";
import { claimPlayback } from "@/lib/now-playing";
import { cn } from "@/lib/utils";

/** A design token's value (Tailwind exposes them as CSS variables), for the canvas. */
function token(name: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

/**
 * Audio with its waveform (wavesurfer.js, docs/plan.md 17.13). Precomputed `peaks` draw the
 * waveform without decoding the file; without `src` the player only shows it.
 */
export function AudioPlayer({
  src,
  peaks,
  durationMs,
  label,
  height = 64,
  className,
}: {
  src: string | null;
  peaks?: number[];
  durationMs: number | null;
  label: string;
  height?: number;
  className?: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const wave = useRef<WaveSurfer | null>(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(durationMs ? durationMs / 1000 : 0);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let instance: WaveSurfer | null = null;
    void import("wavesurfer.js").then(({ default: WaveSurferClass }) => {
      if (cancelled || !container.current) return;
      instance = WaveSurferClass.create({
        container: container.current,
        url: src ?? undefined,
        peaks: peaks ? [peaks] : undefined,
        duration: durationMs ? durationMs / 1000 : undefined,
        height,
        waveColor: token("--color-ink-faint", "#5f6675"),
        progressColor: token("--color-ink", "#e8eaf0"),
        cursorColor: token("--color-ink", "#e8eaf0"),
        barWidth: 2,
        barGap: 1,
        barRadius: 1,
        normalize: true,
        interact: Boolean(src),
      });
      instance.on("ready", (d) => {
        setDuration(d);
        setReady(true);
      });
      instance.on("redrawcomplete", () => container.current?.setAttribute("data-drawn", "true"));
      const pause = () => instance?.pause();
      let release: (() => void) | null = null;
      instance.on("play", () => {
        release = claimPlayback(pause);
        setPlaying(true);
      });
      const quiet = () => {
        release?.();
        setPlaying(false);
      };
      instance.on("pause", quiet);
      instance.on("finish", quiet);
      instance.on("timeupdate", (t) => setTime(t));
      wave.current = instance;
    });
    return () => {
      cancelled = true;
      instance?.destroy();
      wave.current = null;
    };
  }, [src, peaks, durationMs, height]);

  return (
    <div
      data-testid="audio-player"
      data-playing={playing}
      className={cn(
        "flex items-center gap-3 rounded-card border border-line bg-panel p-3",
        className,
      )}
    >
      <button
        type="button"
        data-testid="audio-toggle"
        disabled={!src || !ready}
        onClick={() => void wave.current?.playPause()}
        aria-label={playing ? `Pause : ${label}` : `Lire : ${label}`}
        className="flex size-9 shrink-0 items-center justify-center rounded-full bg-ink text-canvas disabled:opacity-40"
      >
        {playing ? (
          <Pause aria-hidden="true" className="size-4" />
        ) : (
          <Play aria-hidden="true" className="size-4 translate-x-px" />
        )}
      </button>
      <div
        ref={container}
        data-testid="waveform"
        className="min-w-0 flex-1"
        style={{ height }}
        aria-hidden="true"
      />
      <span className="shrink-0 text-xs text-ink-muted tabular-nums" data-testid="audio-time">
        {formatDuration(time * 1000)} / {formatDuration(duration * 1000)}
      </span>
    </div>
  );
}
