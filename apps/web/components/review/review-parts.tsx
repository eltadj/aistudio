"use client";

import Link from "next/link";
import { type ReactNode, type Ref, useImperativeHandle, useRef } from "react";
import { assetContentUrl } from "@/lib/browser-api";
import { formatAgo } from "@/lib/format";
import type { Asset } from "@/lib/lab";
import { DEFAULT_FPS, stepFrame } from "@/lib/media";
import type { FilmKeys } from "./decision";

/** Where the item stands in the queue. */
export interface Position {
  at: number;
  total: number;
}

/** What is asked, about what, since when; the title leads to where it lives. */
export function ReviewHeader({
  title,
  asks,
  href,
  since,
  now,
  position,
}: {
  title: string;
  /** « Clip à regarder »: the decision, above the title. */
  asks: string;
  href: string | null;
  since: string;
  now: number;
  position?: Position;
}) {
  return (
    <header className="flex w-full items-start gap-4">
      <div className="min-w-0 flex-1">
        <p className="text-sm text-ink-muted">
          {asks}, {formatAgo(since, now)}
        </p>
        <h2 className="text-lg font-semibold" data-testid="review-title">
          {href ? (
            <Link href={href} className="hover:underline">
              {title}
            </Link>
          ) : (
            title
          )}
        </h2>
      </div>
      {position && (
        <span className="text-sm text-ink-muted tabular-nums" data-testid="review-position">
          {position.at} sur {position.total}
        </span>
      )}
    </header>
  );
}

/** One item under review: its picture on the left, what to know and decide on the right. */
export function ReviewShell({
  id,
  kind,
  label,
  header,
  picture,
  children,
}: {
  id: string;
  kind: string;
  label: string;
  header: ReactNode;
  picture?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={label}
      data-testid="review-item"
      data-item-id={id}
      data-kind={kind}
      className="flex flex-col gap-5 rounded-card bg-panel p-5"
    >
      {header}
      <div className="flex flex-wrap items-stretch gap-6">
        {picture}
        <div className="flex min-w-72 flex-1 flex-col gap-4">{children}</div>
      </div>
    </section>
  );
}

/** A film under review: it plays when it comes on screen, and answers the keys. */
export function ReviewFilm({
  asset,
  label,
  ref,
  autoPlay,
  srcOf = assetContentUrl,
}: {
  asset: Asset;
  label: string;
  ref: Ref<FilmKeys>;
  autoPlay: boolean;
  srcOf?: (assetId: string) => string;
}) {
  const video = useRef<HTMLVideoElement>(null);
  useImperativeHandle(
    ref,
    () => ({
      toggle: () => {
        const film = video.current;
        if (!film) return;
        if (film.paused) void film.play().catch(() => undefined);
        else film.pause();
      },
      step: (frames) => {
        const film = video.current;
        if (!film || !Number.isFinite(film.duration)) return;
        film.pause();
        film.currentTime = stepFrame(
          film.currentTime,
          asset.fps ?? DEFAULT_FPS,
          frames,
          film.duration,
        );
      },
      hold: () => {
        video.current?.pause();
        return Math.round((video.current?.currentTime ?? 0) * 1000);
      },
    }),
    [asset.fps],
  );
  return (
    <video
      ref={video}
      src={srcOf(asset.id)}
      poster={asset.thumbnail_asset_id ? srcOf(asset.thumbnail_asset_id) : undefined}
      aria-label={label}
      data-testid="review-film"
      data-asset-id={asset.id}
      autoPlay={autoPlay}
      controls
      loop
      playsInline
      preload="metadata"
      style={{ aspectRatio: `${asset.width ?? 9} / ${asset.height ?? 16}` }}
      className="h-[min(30rem,50vh)] max-w-full rounded-chip bg-canvas object-contain"
    />
  );
}
