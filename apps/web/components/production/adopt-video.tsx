"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Film, X } from "lucide-react";
import { useState } from "react";
import { MediaCard } from "@/components/media/media-card";
import { PaidButton } from "@/components/lab/paid-button";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { useAdoptVideo, useLabVideos } from "@/lib/episode-queries";
import { theClip } from "@/lib/episode";
import { assetMedia } from "@/lib/lab";
import { type LabVideo, type LabVideos, misfitText } from "@/lib/reading";
import { cn } from "@/lib/utils";

const nameOf = (video: LabVideo) =>
  video.prompt || video.exploration?.title || "Vidéo sans description";

function VideoChoice({
  video,
  chosen,
  why,
  srcOf,
  onChoose,
}: {
  video: LabVideo;
  chosen: boolean;
  /** Why it cannot be taken; it is then only shown. */
  why: string | null;
  srcOf: (assetId: string) => string;
  onChoose: () => void;
}) {
  const media = assetMedia(video.asset, nameOf(video));
  return (
    <button
      type="button"
      role="radio"
      aria-checked={chosen}
      disabled={why !== null}
      data-testid="lab-video"
      data-generation-id={video.generation_id}
      data-misfit={video.misfit ?? ""}
      onClick={onChoose}
      className={cn(
        "flex w-36 flex-col gap-1.5 rounded-chip p-1.5 text-left text-xs",
        chosen ? "bg-overlay outline-2 outline-ink" : "enabled:hover:bg-raised",
        why && "opacity-70",
      )}
    >
      <MediaCard
        item={{
          ...media,
          src: srcOf(video.asset.id),
          thumbSrc: video.asset.thumbnail_asset_id ? srcOf(video.asset.thumbnail_asset_id) : null,
        }}
        width={132}
        height={180}
        className="self-center"
      />
      <span className="line-clamp-2 font-medium">{nameOf(video)}</span>
      <span className="text-ink-muted">
        {why ?? (video.from_here ? "Filmée à partir de ce plan" : video.exploration?.title)}
      </span>
    </button>
  );
}

/** The videos of the Lab to choose from: those that fit the clip, the others folded with why. */
export function AdoptChoice({
  offer,
  srcOf = assetContentUrl,
  pending,
  error,
  onAdopt,
}: {
  offer: LabVideos;
  srcOf?: (assetId: string) => string;
  pending: boolean;
  error: string | null;
  onAdopt: (generationId: string, usd: number | null) => void;
}) {
  const fitting = offer.videos.filter((v) => !v.misfit);
  const others = offer.videos.filter((v) => v.misfit);
  const [picked, setPicked] = useState<string | null>(null);
  const chosen = fitting.find((v) => v.generation_id === picked) ?? fitting[0] ?? null;
  const tile = (video: LabVideo) => (
    <VideoChoice
      key={video.generation_id}
      video={video}
      chosen={video === chosen}
      why={misfitText(video, offer)}
      srcOf={srcOf}
      onChoose={() => setPicked(video.generation_id)}
    />
  );
  return (
    <div className="flex min-h-0 flex-col gap-4">
      <div
        className="flex min-h-0 flex-col gap-4 overflow-y-auto p-0.5"
        tabIndex={0}
        role="region"
        aria-label="Vidéos du Lab"
      >
        {fitting.length > 0 ? (
          <div role="radiogroup" aria-label="Vidéo à adopter" className="flex flex-wrap gap-2">
            {fitting.map(tile)}
          </div>
        ) : (
          <p data-testid="no-lab-video" className="max-w-prose text-sm text-ink-muted">
            Aucune vidéo du Lab n’a le format et la durée de ce clip ({offer.aspect},{" "}
            {offer.duration_s} s). « Ouvrir dans le Lab » part de ce plan : filmez-y avec ces
            réglages, puis revenez ici.
          </p>
        )}
        {others.length > 0 && (
          <details open={fitting.length === 0 || undefined}>
            <summary className="cursor-pointer text-sm text-ink-muted hover:text-ink">
              {others.length} autre{others.length > 1 ? "s" : ""}, d’un autre format ou d’une autre
              durée
            </summary>
            <div className="mt-2 flex flex-wrap gap-2">{others.map(tile)}</div>
          </details>
        )}
      </div>
      {chosen && (
        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-line pt-4">
          <p className="min-w-52 flex-1 text-sm text-ink-muted">
            Elle devient une prise du clip, vérifiée comme les autres. Rien n’est filmé de nouveau.
          </p>
          <PaidButton
            label="Adopter comme prise"
            testId="adopt-video"
            estimate={{
              data: {
                estimated_usd: offer.estimated_usd,
                blocking: null,
                requires_confirmation: offer.estimated_usd > offer.confirm_above_usd,
              },
              isFetching: false,
              isError: false,
              error: null,
            }}
            pending={pending}
            onLaunch={(usd) => onAdopt(chosen.generation_id, usd)}
          />
        </div>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

/** « Adopter une vidéo du Lab » (docs/plan.md 17.9): a video made freely enters the episode. */
export function AdoptVideo({
  episodeId,
  unitId,
  unitKey,
  onAdopted,
}: {
  episodeId: string;
  unitId: string;
  unitKey: string;
  onAdopted: (takeId: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const videos = useLabVideos(episodeId, open ? unitId : null);
  const adopt = useAdoptVideo();
  return (
    <DialogPrimitive.Root open={open} onOpenChange={setOpen}>
      <DialogPrimitive.Trigger asChild>
        <Button variant="outline" data-testid="adopt-open">
          <Film aria-hidden="true" />
          Adopter une vidéo du Lab
        </Button>
      </DialogPrimitive.Trigger>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-canvas/80" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          data-testid="adopt-panel"
          className="fixed top-1/2 left-1/2 z-50 flex max-h-[85vh] w-[min(56rem,calc(100vw-2rem))] -translate-1/2 flex-col gap-4 rounded-card bg-panel p-5 shadow-2xl"
        >
          <div className="flex items-start justify-between gap-3">
            <DialogPrimitive.Title className="text-lg font-semibold">
              Une vidéo du Lab pour {theClip(unitKey)}
            </DialogPrimitive.Title>
            <DialogPrimitive.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Fermer">
                <X aria-hidden="true" />
              </Button>
            </DialogPrimitive.Close>
          </div>
          {videos.isPending && (
            <div role="status" aria-label="Chargement des vidéos" className="flex gap-2">
              {[0, 1, 2].map((i) => (
                <div key={i} className="h-56 w-36 animate-pulse rounded-chip bg-raised" />
              ))}
            </div>
          )}
          {videos.isError && (
            <p role="alert" className="text-sm text-danger">
              {videos.error.message}
            </p>
          )}
          {videos.data && (
            <AdoptChoice
              offer={videos.data}
              pending={adopt.isPending}
              error={adopt.error?.message ?? null}
              onAdopt={(generationId, usd) =>
                void adopt.mutateAsync({ unitId, generationId, usd }).then(
                  (take) => {
                    setOpen(false);
                    onAdopted(take.id);
                  },
                  () => undefined, // shown in the panel
                )
              }
            />
          )}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
