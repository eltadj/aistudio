"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import {
  ChevronLeft,
  ChevronRight,
  Columns2,
  Download,
  Expand,
  Info,
  LayoutGrid,
  Maximize,
  Pause,
  Play,
  SkipBack,
  Shrink,
  SkipForward,
  SquareDashedMousePointer,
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
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { downloadUrl } from "@/lib/viewer";
import { NO_ZONE, type Zone, withBound } from "@/lib/zone";
import { AudioPlayer } from "./audio-player";
import { ZoneLayer } from "./zone-layer";
import { ZonePanel } from "./zone-panel";

const KIND_LABELS: Record<MediaItem["kind"], string> = {
  image: "Image",
  video: "Vidéo",
  audio: "Audio",
};

/**
 * Full-screen viewer (docs/plan.md S6, ST-18): zoom and pan for images, frame by frame for
 * videos, waveform for audio, an information panel, ← → through the items, F for the whole
 * screen, C to pin an item and compare it side by side with the next ones, G for all the
 * items at once (a whole sheet, then one cell), and the download of the stored file. « Modifier
 * une zone » (Z, L2-03) draws on a stored image or video and launches its edit.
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
  const [pinned, setPinned] = useState<string | null>(null);
  const [grid, setGrid] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const content = useRef<HTMLDivElement>(null);
  const atEnd = index !== null && index >= items.length - 1;
  const pinnedItem = pinned ? items.find((i) => i.id === pinned) : undefined;
  const comparing = pinnedItem && item && pinnedItem.id !== item.id ? pinnedItem : undefined;

  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement !== null);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);
  const toggleFullscreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
    else void content.current?.requestFullscreen?.().catch(() => {});
  };
  const togglePin = () => setPinned((p) => (p === null && item ? item.id : null));
  const close = () => {
    setPinned(null);
    setGrid(false);
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
    onClose();
  };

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
    if (target.closest("input, select, textarea, [contenteditable='true'], [role='slider']"))
      return;
    if (event.key === "ArrowLeft") go(-1);
    else if (event.key === "ArrowRight") go(1);
    else if (event.key === "i") setInfo((v) => !v);
    else if (event.key === "f") toggleFullscreen();
    else if (event.key === "c" && items.length > 1) togglePin();
    else if (event.key === "g" && items.length > 1) setGrid((v) => !v);
    else return;
    event.preventDefault();
  };

  return (
    <DialogPrimitive.Root open={item !== undefined} onOpenChange={(open) => !open && close()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-canvas/95" />
        <DialogPrimitive.Content
          ref={content}
          data-testid="viewer"
          data-fullscreen={String(fullscreen)}
          data-item-id={item?.id}
          aria-describedby={undefined}
          onKeyDown={onKeyDown}
          onCloseAutoFocus={onCloseAutoFocus}
          onEscapeKeyDown={(event) => {
            // Escape in a text closes the mention list, not the viewer with what was written.
            if ((event.target as HTMLElement | null)?.closest?.("[contenteditable='true']"))
              event.preventDefault();
          }}
          className="fixed inset-0 z-50 flex flex-col text-ink outline-none"
        >
          {item && index !== null && (
            <ViewerBody
              key={item.id}
              item={item}
              position={`${index + 1} / ${items.length}${hasMore ? "+" : ""}`}
              info={info}
              onToggleInfo={() => setInfo((v) => !v)}
              onClose={close}
              previous={index > 0 ? () => go(-1) : null}
              next={index < items.length - 1 ? () => go(1) : null}
              actions={actions?.(item)}
              fullscreen={fullscreen}
              onToggleFullscreen={toggleFullscreen}
              several={items.length > 1}
              pinned={pinnedItem ?? null}
              onTogglePin={togglePin}
              grid={grid}
              onToggleGrid={() => setGrid((v) => !v)}
              stage={
                grid ? (
                  <ViewerGrid
                    items={items}
                    index={index}
                    onPick={(i) => {
                      setGrid(false);
                      onIndexChange(i);
                    }}
                  />
                ) : comparing ? (
                  <CompareStage a={comparing} b={item} />
                ) : null
              }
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
  onClose,
  previous,
  next,
  actions,
  fullscreen,
  onToggleFullscreen,
  several,
  pinned,
  onTogglePin,
  grid,
  onToggleGrid,
  stage,
}: {
  item: MediaItem;
  position: string;
  info: boolean;
  onToggleInfo: () => void;
  onClose: () => void;
  previous: (() => void) | null;
  next: (() => void) | null;
  actions?: ReactNode;
  fullscreen: boolean;
  onToggleFullscreen: () => void;
  /** More than one item: comparison and the overview make sense. */
  several: boolean;
  /** The item pinned for the comparison (shown on the left of the next ones). */
  pinned: MediaItem | null;
  onTogglePin: () => void;
  grid: boolean;
  onToggleGrid: () => void;
  /** Replaces the single item: the overview, or two items side by side. */
  stage: ReactNode;
}) {
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  // Null: no zone is being drawn.
  const [zone, setZone] = useState<Zone | null>(null);
  const zonable =
    !stage && item.kind !== "audio" && Boolean(item.assetId && item.width && item.height);
  const drawing = zonable ? zone : null;
  const toggleZone = () => setZone((z) => (z ? null : NO_ZONE));
  const setZoomAndRecentre = (z: number) => {
    setZoom(z);
    if (z === 1) setPan({ x: 0, y: 0 });
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (target.closest("input, select, textarea, [contenteditable='true']")) return;
    if (event.key === "z" && zonable && !event.ctrlKey && !event.metaKey) {
      toggleZone();
      event.preventDefault();
      return;
    }
    if (item.kind !== "image" || stage) return;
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
        {item.kind === "image" && !stage && (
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
        {zonable && (
          <Button
            size="sm"
            variant="outline"
            aria-keyshortcuts="z"
            aria-pressed={drawing !== null}
            data-testid="viewer-zone"
            onClick={toggleZone}
          >
            <SquareDashedMousePointer aria-hidden="true" />
            Modifier une zone
          </Button>
        )}
        {several && (
          <>
            <IconButton
              label={pinned ? "Arrêter la comparaison" : "Comparer avec les suivants"}
              shortcut="c"
              onClick={onTogglePin}
              pressed={pinned !== null}
              data-testid="viewer-compare-toggle"
            >
              <Columns2 className="size-4" />
            </IconButton>
            <IconButton
              label="Tout voir"
              shortcut="g"
              onClick={onToggleGrid}
              pressed={grid}
              data-testid="viewer-grid-toggle"
            >
              <LayoutGrid className="size-4" />
            </IconButton>
          </>
        )}
        {item.assetId && (
          <a
            href={downloadUrl(item.assetId)}
            download
            aria-label="Télécharger"
            title="Télécharger"
            data-testid="viewer-download"
            className="flex size-8 items-center justify-center rounded-chip text-ink-muted hover:bg-raised hover:text-ink"
          >
            <Download className="size-4" />
          </a>
        )}
        <IconButton
          label={fullscreen ? "Quitter le plein écran" : "Plein écran"}
          shortcut="f"
          onClick={onToggleFullscreen}
          pressed={fullscreen}
          data-testid="viewer-fullscreen"
        >
          {fullscreen ? <Shrink className="size-4" /> : <Expand className="size-4" />}
        </IconButton>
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
          {stage}
          {!stage && item.kind === "image" && (
            <ImageStage
              item={item}
              zoom={zoom}
              pan={pan}
              setPan={setPan}
              setZoom={setZoomAndRecentre}
              zone={drawing}
              onZone={setZone}
            />
          )}
          {!stage && item.kind === "video" && (
            <VideoStage item={item} zone={drawing} onZone={setZone} />
          )}
          {!stage && item.kind === "audio" && (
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
        {drawing ? (
          <ZonePanel
            item={item}
            zone={drawing}
            onZone={setZone}
            onClose={() => setZone(null)}
            onLaunched={onClose}
          />
        ) : (
          info && <InfoPanel item={item} />
        )}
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
  zone,
  onZone,
}: {
  item: MediaItem;
  zone: Zone | null;
  onZone: (zone: Zone) => void;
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
    if (zoom <= 1 || zone) return;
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
      onDoubleClick={() => !zone && setZoom(zoom === 1 ? 2 : 1)}
      className={cn(
        "flex h-full w-full items-center justify-center overflow-hidden",
        zone ? "" : zoom > 1 ? "cursor-grab active:cursor-grabbing" : "cursor-zoom-in",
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
        <div
          className="relative"
          style={{
            width: box.width,
            height: box.height,
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
          }}
        >
          {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio */}
          <img
            src={item.src}
            alt={item.label}
            draggable={false}
            data-testid="viewer-image"
            className="block h-full w-full object-contain select-none"
          />
          {zone && (
            <ZoneLayer
              width={box.width}
              height={box.height}
              shape={zone.shape}
              points={zone.points}
              onChange={(points) => onZone({ ...zone, points })}
            />
          )}
        </div>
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

function VideoStage({
  item,
  zone,
  onZone,
}: {
  item: MediaItem;
  zone: Zone | null;
  onZone: (zone: Zone) => void;
}) {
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
        <div className="relative" style={{ width: box.width, height: box.height }}>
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
            className="block h-full w-full bg-black object-contain"
          />
          {zone && (
            <ZoneLayer
              width={box.width}
              height={box.height}
              shape={zone.shape}
              points={zone.points}
              onChange={(points) => {
                video.current?.pause();
                onZone({ ...zone, points, atMs: Math.round(time * 1000) });
              }}
            />
          )}
        </div>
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
        {zone &&
          (["start", "end"] as const).map((bound) => (
            <Button
              key={bound}
              size="sm"
              variant="outline"
              data-testid={`zone-${bound}`}
              onClick={() =>
                onZone({
                  ...zone,
                  range: withBound(zone.range, bound, Math.round(time * 1000), duration * 1000),
                })
              }
            >
              {bound === "start" ? "Début ici" : "Fin ici"}
            </Button>
          ))}
        <span className="shrink-0 text-xs text-ink-muted tabular-nums" data-testid="viewer-frame">
          {formatDuration(time * 1000)} · image {Math.min(frameAt(time, fps) + 1, frames)}/{frames}
        </span>
      </div>
    </div>
  );
}

/** One item fitted in its box, without zoom: a pane of the comparison. */
function Pane({ item, tag }: { item: MediaItem; tag: string }) {
  const [ref, size] = useSize<HTMLDivElement>();
  const box = fitBox(mediaRatio(item), size.width, Math.max(0, size.height - 24));
  return (
    <figure
      data-testid="viewer-compare-pane"
      data-item-id={item.id}
      className="flex min-w-0 flex-1 flex-col items-center gap-1"
    >
      <div ref={ref} className="flex min-h-0 w-full flex-1 items-center justify-center">
        {size.width > 0 &&
          (item.kind === "video" ? (
            <video
              src={item.src}
              poster={item.thumbSrc ?? undefined}
              controls
              playsInline
              preload="auto"
              style={{ width: box.width, height: box.height }}
              className="block bg-black object-contain"
            />
          ) : (
            // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio
            <img
              src={item.src}
              alt={item.label}
              draggable={false}
              style={{ width: box.width, height: box.height }}
              className="block object-contain select-none"
            />
          ))}
      </div>
      <figcaption className="h-5 truncate text-xs text-ink-muted">
        <span className="font-semibold text-ink">{tag}</span> · {item.label}
      </figcaption>
    </figure>
  );
}

/** The pinned item on the left, the one navigated to on the right (C to stop). */
function CompareStage({ a, b }: { a: MediaItem; b: MediaItem }) {
  return (
    <div data-testid="viewer-compare" className="flex h-full w-full gap-4">
      <Pane item={a} tag="A" />
      <Pane item={b} tag="B" />
    </div>
  );
}

/** Every item at once (a whole sheet): a click shows one alone. */
function ViewerGrid({
  items,
  index,
  onPick,
}: {
  items: readonly MediaItem[];
  index: number;
  onPick: (index: number) => void;
}) {
  const height = 200;
  return (
    <ul
      data-testid="viewer-grid"
      aria-label="Tous les médias"
      className="flex h-full w-full flex-wrap content-start justify-center gap-3 overflow-y-auto"
    >
      {items.map((item, i) => {
        const ratio = mediaRatio(item);
        return (
          <li key={item.id}>
            <button
              type="button"
              data-testid="viewer-grid-item"
              data-index={i}
              aria-current={i === index ? "true" : undefined}
              aria-label={`Voir ${item.label}`}
              onClick={() => onPick(i)}
              className={cn(
                "flex flex-col items-center gap-1 rounded-chip p-1 outline-offset-2 hover:bg-raised",
                i === index && "ring-2 ring-ink",
              )}
            >
              <span className="block" style={{ width: height * ratio, height }}>
                <Thumb
                  src={item.thumbSrc ?? (item.kind === "image" ? item.src : undefined)}
                  alt=""
                  seed={item.id}
                  ratio={String(ratio)}
                  className="h-full w-full object-contain"
                />
              </span>
              <span className="max-w-48 truncate text-xs text-ink-muted">{item.label}</span>
            </button>
          </li>
        );
      })}
    </ul>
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
  "data-testid"?: string;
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
