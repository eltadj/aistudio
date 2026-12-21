"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import {
  ChevronLeft,
  ChevronRight,
  Info,
  Maximize,
  Pause,
  Play,
  SkipBack,
  SkipForward,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import {
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
  type WheelEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  DEFAULT_FPS,
  type MediaItem,
  ZOOM,
  fitBox,
  formatBytes,
  formatDuration,
  frameAt,
  mediaRatio,
  nextZoom,
  stepFrame,
} from "@/lib/media";
import { Thumb } from "@/components/studio/thumb";
import { cn } from "@/lib/utils";
import { AudioPlayer } from "./audio-player";

const KIND_LABELS: Record<MediaItem["kind"], string> = {
  image: "Image",
  video: "Vidéo",
  audio: "Audio",
};

/**
 * Full-screen viewer (docs/plan.md S6): zoom and pan for images, frame by frame for videos,
 * waveform for audio, an information panel, and ← → through the gallery's items.
 */
export function Viewer({
  items,
  index,
  onIndexChange,
  onClose,
  hasMore = false,
  onLoadMore,
  onCloseAutoFocus,
  actions,
}: {
  items: readonly MediaItem[];
  index: number | null;
  onIndexChange: (index: number) => void;
  onClose: () => void;
  hasMore?: boolean;
  onLoadMore?: () => void;
  onCloseAutoFocus?: (event: Event) => void;
  /** What can be done with the item shown (« Animer cette image »…), in the header. */
  actions?: (item: MediaItem) => ReactNode;
}) {
  const item = index !== null ? items[index] : undefined;
  const [info, setInfo] = useState(true);
  const atEnd = index !== null && index >= items.length - 1;

  // Reaching the last loaded item asks for the next page.
  useEffect(() => {
    if (atEnd && hasMore) onLoadMore?.();
  }, [atEnd, hasMore, onLoadMore]);

  const go = (delta: number) => {
    if (index === null) return;
    const next = index + delta;
    if (next >= 0 && next < items.length) onIndexChange(next);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (target.closest("input, [role='slider']")) return;
    if (event.key === "ArrowLeft") go(-1);
    else if (event.key === "ArrowRight") go(1);
    else if (event.key === "i") setInfo((v) => !v);
    else return;
    event.preventDefault();
  };

  return (
    <DialogPrimitive.Root open={item !== undefined} onOpenChange={(open) => !open && onClose()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-canvas/95" />
        <DialogPrimitive.Content
          data-testid="viewer"
          aria-describedby={undefined}
          onKeyDown={onKeyDown}
          onCloseAutoFocus={onCloseAutoFocus}
          className="fixed inset-0 z-50 flex flex-col text-ink outline-none"
        >
          {item && index !== null && (
            <ViewerBody
              key={item.id}
              item={item}
              position={`${index + 1} / ${items.length}${hasMore ? "+" : ""}`}
              info={info}
              onToggleInfo={() => setInfo((v) => !v)}
              previous={index > 0 ? () => go(-1) : null}
              next={index < items.length - 1 ? () => go(1) : null}
              actions={actions?.(item)}
            />
          )}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

function ViewerBody({
  item,
  position,
  info,
  onToggleInfo,
  previous,
  next,
  actions,
}: {
  item: MediaItem;
  position: string;
  info: boolean;
  onToggleInfo: () => void;
  previous: (() => void) | null;
  next: (() => void) | null;
  actions?: ReactNode;
}) {
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const setZoomAndRecentre = (z: number) => {
    setZoom(z);
    if (z === 1) setPan({ x: 0, y: 0 });
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (item.kind !== "image") return;
    if (event.key === "+" || event.key === "=") setZoomAndRecentre(nextZoom(zoom, 1));
    else if (event.key === "-") setZoomAndRecentre(nextZoom(zoom, -1));
    else if (event.key === "0") setZoomAndRecentre(1);
    else return;
    event.preventDefault();
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col" onKeyDown={onKeyDown}>
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-line bg-panel px-3">
        <DialogPrimitive.Title className="min-w-0 truncate text-sm font-semibold">
          {item.label}
        </DialogPrimitive.Title>
        <span className="text-xs text-ink-muted tabular-nums" data-testid="viewer-position">
          {position}
        </span>
        <span className="flex-1" />
        {item.kind === "image" && (
          <div className="flex items-center gap-1" role="group" aria-label="Zoom">
            <IconButton
              label="Dézoomer"
              shortcut="-"
              onClick={() => setZoomAndRecentre(nextZoom(zoom, -1))}
              disabled={zoom <= ZOOM.min}
            >
              <ZoomOut className="size-4" />
            </IconButton>
            <span className="w-12 text-center text-xs tabular-nums" data-testid="viewer-zoom">
              {Math.round(zoom * 100)}&nbsp;%
            </span>
            <IconButton
              label="Zoomer"
              shortcut="+"
              onClick={() => setZoomAndRecentre(nextZoom(zoom, 1))}
              disabled={zoom >= ZOOM.max}
            >
              <ZoomIn className="size-4" />
            </IconButton>
            <IconButton label="Ajuster" shortcut="0" onClick={() => setZoomAndRecentre(1)}>
              <Maximize className="size-4" />
            </IconButton>
          </div>
        )}
        {actions}
        <IconButton label="Informations" shortcut="i" onClick={onToggleInfo} pressed={info}>
          <Info className="size-4" />
        </IconButton>
        <DialogPrimitive.Close asChild>
          <IconButton label="Fermer" shortcut="Escape">
            <X className="size-4" />
          </IconButton>
        </DialogPrimitive.Close>
      </header>
      <div className="flex min-h-0 flex-1">
        <NavButton label="Média précédent" shortcut="ArrowLeft" onClick={previous}>
          <ChevronLeft className="size-6" />
        </NavButton>
        <div className="relative flex min-w-0 flex-1 items-center justify-center p-4">
          {item.kind === "image" && (
            <ImageStage
              item={item}
              zoom={zoom}
              pan={pan}
              setPan={setPan}
              setZoom={setZoomAndRecentre}
            />
          )}
          {item.kind === "video" && <VideoStage item={item} />}
          {item.kind === "audio" && (
            <AudioPlayer
              src={item.src || null}
              durationMs={item.durationMs}
              label={item.label}
              height={96}
              className="w-full max-w-3xl"
            />
          )}
        </div>
        <NavButton label="Média suivant" shortcut="ArrowRight" onClick={next}>
          <ChevronRight className="size-6" />
        </NavButton>
        {info && <InfoPanel item={item} />}
      </div>
    </div>
  );
}

/** Size of an element, kept up to date. */
function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, size] as const;
}

function ImageStage({
  item,
  zoom,
  pan,
  setPan,
  setZoom,
}: {
  item: MediaItem;
  zoom: number;
  pan: { x: number; y: number };
  setPan: (pan: { x: number; y: number }) => void;
  setZoom: (zoom: number) => void;
}) {
  const [ref, size] = useSize<HTMLDivElement>();
  const drag = useRef<{ x: number; y: number; pan: { x: number; y: number } } | null>(null);
  const box = fitBox(mediaRatio(item), size.width, size.height);

  const onWheel = (event: WheelEvent<HTMLDivElement>) => {
    setZoom(nextZoom(zoom, event.deltaY < 0 ? 1 : -1));
  };
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (zoom <= 1) return;
    drag.current = { x: event.clientX, y: event.clientY, pan };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    setPan({
      x: drag.current.pan.x + event.clientX - drag.current.x,
      y: drag.current.pan.y + event.clientY - drag.current.y,
    });
  };

  return (
    <div
      ref={ref}
      data-testid="viewer-stage"
      data-zoom={zoom}
      onWheel={onWheel}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={() => (drag.current = null)}
      onDoubleClick={() => setZoom(zoom === 1 ? 2 : 1)}
      className={cn(
        "flex h-full w-full items-center justify-center overflow-hidden",
        zoom > 1 ? "cursor-grab active:cursor-grabbing" : "cursor-zoom-in",
      )}
    >
      {size.width > 0 && !item.src && (
        <span style={{ width: box.width, height: box.height }} className="block">
          <Thumb
            alt={item.label}
            seed={item.id}
            ratio={String(mediaRatio(item))}
            className="h-full w-full text-4xl"
          />
        </span>
      )}
      {size.width > 0 && item.src && (
        // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio
        <img
          src={item.src}
          alt={item.label}
          draggable={false}
          data-testid="viewer-image"
          style={{
            width: box.width,
            height: box.height,
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
          }}
          className="block object-contain select-none"
        />
      )}
    </div>
  );
}

type FrameCallbackVideo = HTMLVideoElement & {
  requestVideoFrameCallback?: (
    callback: (now: number, metadata: { mediaTime: number }) => void,
  ) => number;
  cancelVideoFrameCallback?: (handle: number) => void;
};

function VideoStage({ item }: { item: MediaItem }) {
  const [ref, size] = useSize<HTMLDivElement>();
  const video = useRef<FrameCallbackVideo>(null);
  const fps = item.fps ?? DEFAULT_FPS;
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(item.durationMs ? item.durationMs / 1000 : 0);
  const box = fitBox(mediaRatio(item), size.width, Math.max(0, size.height - 56));
  const frames = Math.max(1, Math.round(duration * fps));

  // The frame on screen, read from the compositor when the browser tells it
  // (requestVideoFrameCallback), else from timeupdate.
  useEffect(() => {
    const node = video.current;
    if (!node?.requestVideoFrameCallback) return;
    let handle = 0;
    const onFrame = (_: number, metadata: { mediaTime: number }) => {
      setTime(metadata.mediaTime);
      handle = node.requestVideoFrameCallback!(onFrame);
    };
    handle = node.requestVideoFrameCallback(onFrame);
    return () => node.cancelVideoFrameCallback?.(handle);
  }, []);

  const toggle = () => {
    const node = video.current;
    if (!node) return;
    if (node.paused) node.play().catch(() => {});
    else node.pause();
  };
  const step = (steps: number) => {
    const node = video.current;
    if (!node) return;
    node.pause();
    node.currentTime = stepFrame(node.currentTime, fps, steps, node.duration || duration);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if ((event.target as HTMLElement).closest("input")) return;
    if (event.key === " ") toggle();
    else if (event.key === ",") step(-1);
    else if (event.key === ".") step(1);
    else return;
    event.preventDefault();
  };

  return (
    <div ref={ref} className="flex h-full w-full flex-col items-center" onKeyDown={onKeyDown}>
      <div className="flex min-h-0 w-full flex-1 items-center justify-center">
        <video
          ref={video}
          src={item.src}
          poster={item.thumbSrc ?? undefined}
          preload="auto"
          playsInline
          data-testid="viewer-video"
          data-frame={frameAt(time, fps)}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onTimeUpdate={(e) => {
            if (!video.current?.requestVideoFrameCallback) setTime(e.currentTarget.currentTime);
          }}
          onSeeked={(e) => setTime(e.currentTarget.currentTime)}
          onLoadedMetadata={(e) => setDuration(e.currentTarget.duration)}
          style={{ width: box.width, height: box.height }}
          className="block bg-black object-contain"
        />
      </div>
      <div className="flex h-14 w-full max-w-3xl items-center gap-2">
        <IconButton label={playing ? "Pause" : "Lecture"} shortcut="Space" onClick={toggle}>
          {playing ? <Pause className="size-4" /> : <Play className="size-4" />}
        </IconButton>
        <IconButton label="Image précédente" shortcut="," onClick={() => step(-1)}>
          <SkipBack className="size-4" />
        </IconButton>
        <IconButton label="Image suivante" shortcut="." onClick={() => step(1)}>
          <SkipForward className="size-4" />
        </IconButton>
        <input
          type="range"
          aria-label="Position dans la vidéo"
          min={0}
          max={duration || 0}
          step={1 / fps}
          value={Math.min(time, duration || 0)}
          onChange={(e) => {
            if (video.current) video.current.currentTime = Number(e.target.value);
          }}
          className="min-w-0 flex-1 accent-ink"
        />
        <span className="shrink-0 text-xs text-ink-muted tabular-nums" data-testid="viewer-frame">
          {formatDuration(time * 1000)} · image {Math.min(frameAt(time, fps) + 1, frames)}/{frames}
        </span>
      </div>
    </div>
  );
}

function InfoPanel({ item }: { item: MediaItem }) {
  const rows: [string, string][] = [
    ["Type", KIND_LABELS[item.kind]],
    ["Dimensions", item.width && item.height ? `${item.width} × ${item.height}` : "—"],
    ["Durée", item.kind === "image" ? "—" : formatDuration(item.durationMs)],
    ["Images/s", item.fps ? String(item.fps) : "—"],
    ["Format", item.mime ?? "—"],
    ["Taille", formatBytes(item.bytes)],
    ["Empreinte", item.sha256 ? item.sha256.slice(0, 12) : "—"],
  ];
  return (
    <aside
      aria-label="Informations"
      data-testid="viewer-info"
      className="w-64 shrink-0 overflow-y-auto border-l border-line bg-panel p-4"
    >
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-2 text-xs">
        {rows.map(([term, value]) => (
          <div key={term} className="contents">
            <dt className="text-ink-muted">{term}</dt>
            <dd className="truncate text-ink tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}

function IconButton({
  label,
  shortcut,
  onClick,
  disabled,
  pressed,
  children,
  ...rest
}: {
  label: string;
  shortcut?: string;
  onClick?: () => void;
  disabled?: boolean;
  pressed?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-keyshortcuts={shortcut}
      aria-pressed={pressed}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className="flex size-8 items-center justify-center rounded-chip text-ink-muted hover:bg-raised hover:text-ink disabled:opacity-40 aria-pressed:bg-raised aria-pressed:text-ink [&_svg]:pointer-events-none"
      {...rest}
    >
      {children}
    </button>
  );
}

function NavButton({
  label,
  shortcut,
  onClick,
  children,
}: {
  label: string;
  shortcut: string;
  onClick: (() => void) | null;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-keyshortcuts={shortcut}
      onClick={onClick ?? undefined}
      disabled={!onClick}
      className="flex w-12 shrink-0 items-center justify-center text-ink-muted hover:bg-raised hover:text-ink disabled:opacity-20"
    >
      {children}
    </button>
  );
}
