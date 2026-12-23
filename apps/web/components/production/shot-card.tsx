"use client";

import { CircleAlert, LoaderCircle, PencilLine } from "lucide-react";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";
import { MOVES, type StoryboardShot, isSerious, seconds, shotNumber } from "@/lib/episode";
import { isActive } from "@/lib/lab";
import { FRAMINGS } from "@/lib/meta";
import { cn } from "@/lib/utils";

const nameIn = (choices: readonly { value: string; label: string }[], value: string) =>
  choices.find((c) => c.value === value)?.label ?? value;

/** "Gros plan, avance": what the camera does, in two words. */
export function cameraLabel(shot: StoryboardShot["shot"]): string {
  const move =
    shot.camera.move === "static" ? "" : `, ${nameIn(MOVES, shot.camera.move).toLowerCase()}`;
  return `${nameIn(FRAMINGS, shot.camera.framing)}${move}`;
}

/** What stands in the way of a shot, or what a person should look at; null when all is well. */
export function shotAlert(s: StoryboardShot): { text: string; serious: boolean } | null {
  if (s.job?.error) return { text: s.job.error.title ?? "L’image a échoué", serious: true };
  const problem = s.problems.find((p) => p.blocking) ?? s.problems[0];
  if (problem) return { text: problem.message, serious: problem.blocking };
  const finding = s.findings.find(isSerious) ?? s.findings[0];
  if (finding) return { text: finding.message, serious: isSerious(finding) };
  return null;
}

/** A shot of the storyboard: its key image, the camera, and whether something is wrong. */
export function ShotCard({
  shot: s,
  aspect,
  selected,
  imageSrc,
  onSelect,
}: {
  shot: StoryboardShot;
  /** "9 / 16". */
  aspect: string;
  selected: boolean;
  /** The image's URL, when not the stored asset (the /dev/ui gallery). */
  imageSrc?: string;
  onSelect: () => void;
}) {
  const working = Boolean(s.job && isActive({ status: s.job.status as "running" }));
  const src =
    imageSrc ?? (s.image ? assetContentUrl(s.image.thumbnail_asset_id ?? s.image.id) : null);
  const alert = shotAlert(s);
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      data-testid="shot-card"
      data-shot={s.key}
      data-fresh={s.fresh}
      data-asset-id={s.image?.id}
      className={cn(
        "flex w-full flex-col gap-2 rounded-card p-2 text-left hover:bg-raised",
        selected ? "bg-raised outline-2 outline-ink" : "bg-panel",
      )}
    >
      <span className="relative block w-full overflow-hidden rounded-chip bg-canvas">
        {src ? (
          <Thumb
            src={src}
            alt=""
            seed={s.id}
            ratio={aspect}
            className={cn("w-full", !s.fresh && "opacity-55")}
          />
        ) : (
          <span
            style={{ aspectRatio: aspect }}
            className="flex w-full items-center justify-center rounded-chip border border-dashed border-line-strong px-2 text-center text-xs text-ink-muted"
          >
            {working ? "" : "À dessiner"}
          </span>
        )}
        {working && (
          <span className="absolute inset-0 flex items-center justify-center bg-canvas/50">
            <LoaderCircle aria-hidden="true" className="size-6 text-ink motion-safe:animate-spin" />
            <span className="sr-only">Image en cours</span>
          </span>
        )}
        <span className="absolute top-1 left-1 rounded bg-canvas/85 px-1.5 text-xs font-semibold tabular-nums">
          {shotNumber(s.key)}
        </span>
        <span className="absolute right-1 bottom-1 rounded bg-canvas/85 px-1.5 text-[0.6875rem] tabular-nums">
          {seconds(s.shot.duration_s)}
        </span>
        {src && !s.fresh && !working && (
          <span className="absolute bottom-1 left-1 inline-flex items-center gap-1 rounded bg-canvas/85 px-1.5 text-[0.6875rem] text-cost">
            <PencilLine aria-hidden="true" className="size-3" />à refaire
          </span>
        )}
      </span>
      <span className="flex min-w-0 flex-col gap-0.5 px-0.5">
        <span className="truncate text-xs text-ink-muted">{cameraLabel(s.shot)}</span>
        <span className="line-clamp-2 text-sm">{s.shot.description}</span>
        {alert && (
          <span
            data-testid="shot-alert"
            className={cn(
              "flex items-start gap-1 text-xs",
              alert.serious ? "text-danger" : "text-cost",
            )}
          >
            <CircleAlert aria-hidden="true" className="mt-px size-3 shrink-0" />
            <span className="line-clamp-2">{alert.text}</span>
          </span>
        )}
      </span>
    </button>
  );
}
