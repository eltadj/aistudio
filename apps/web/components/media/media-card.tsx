"use client";

import { AudioLines, Play } from "lucide-react";
import { type ReactNode, useRef } from "react";
import { Thumb } from "@/components/studio/thumb";
import { type MediaItem, fitBox, formatDuration, mediaRatio } from "@/lib/media";
import { cn } from "@/lib/utils";

/**
 * A media in a `width` × `height` cell, drawn whole at its real ratio (docs/plan.md 17.13).
 * Videos load their metadata only and play muted while hovered; audio shows a waveform sign
 * and its duration. Without any source, a stable placeholder takes the media's place. `fluid`
 * takes the width of its place instead, at the media's ratio (ST-21).
 */
export function MediaCard({
  item,
  width,
  height,
  overlay,
  className,
  fluid = false,
}: {
  item: MediaItem;
  width: number;
  height: number;
  /** As wide as its place, at its own ratio; `width` and `height` then only size a placeholder. */
  fluid?: boolean;
  /** Badges drawn over the media (anchor, selection, status). */
  overlay?: ReactNode;
  className?: string;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const box = fitBox(mediaRatio(item), width, height);
  const style = fluid
    ? { width: "100%", height: "100%" }
    : { width: box.width, height: box.height };
  const playable = item.kind === "video" && Boolean(item.src);

  const onEnter = () => {
    if (!playable || !video.current) return;
    // Play may be refused (hidden tab, power saving): the poster then stays.
    video.current.play().catch(() => {});
  };
  const onLeave = () => {
    if (!playable || !video.current) return;
    video.current.pause();
    video.current.currentTime = 0;
  };

  const placeholder = !item.src && !item.thumbSrc && item.kind !== "audio";
  let visual: ReactNode;
  if (placeholder) {
    visual = (
      <Thumb
        alt=""
        seed={item.id}
        label={item.label.charAt(0).toUpperCase()}
        ratio={String(mediaRatio(item))}
        rounded="rounded-none"
        className="h-full w-full text-base"
      />
    );
  } else if (item.kind === "image") {
    visual = (
      // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio
      <img
        src={item.thumbSrc ?? item.src}
        alt=""
        loading="lazy"
        decoding="async"
        draggable={false}
        style={style}
        className="block object-contain"
      />
    );
  } else if (item.kind === "video") {
    visual = (
      <video
        ref={video}
        src={item.src || undefined}
        poster={item.thumbSrc ?? undefined}
        muted
        loop
        playsInline
        preload="metadata"
        style={style}
        className="block object-contain"
        data-testid="card-video"
      />
    );
  } else {
    visual = (
      <span
        style={style}
        className="flex items-center justify-center bg-gradient-to-br from-overlay to-panel text-ink-muted"
      >
        <AudioLines aria-hidden="true" className="size-8" />
      </span>
    );
  }

  return (
    <div
      data-testid="media-card"
      data-kind={item.kind}
      data-id={item.id}
      onPointerEnter={onEnter}
      onPointerLeave={onLeave}
      style={fluid ? { aspectRatio: String(mediaRatio(item)) } : { width, height }}
      className={cn(
        "relative flex items-center justify-center overflow-hidden rounded-chip bg-raised",
        fluid && "w-full",
        className,
      )}
    >
      <span className={cn("block", fluid && "size-full")} style={placeholder ? style : undefined}>
        {visual}
      </span>
      {item.kind !== "image" && (
        <span className="absolute bottom-1 left-1 inline-flex items-center gap-1 rounded-chip bg-canvas/80 px-1.5 py-0.5 text-[11px] text-ink tabular-nums">
          {item.kind === "video" ? (
            <Play aria-hidden="true" className="size-3" />
          ) : (
            <AudioLines aria-hidden="true" className="size-3" />
          )}
          {formatDuration(item.durationMs)}
        </span>
      )}
      {overlay}
    </div>
  );
}
