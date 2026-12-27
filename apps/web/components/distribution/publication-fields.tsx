"use client";

import { ImageIcon } from "lucide-react";
import { type ReactNode, useId, useRef, useState } from "react";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { assetContentUrl } from "@/lib/browser-api";
import { type Publication, fromLocalInput, nextHour, over, toLocalInput } from "@/lib/distribution";
import { cn } from "@/lib/utils";

export const FIELD =
  "w-full rounded-chip border border-line-strong bg-canvas px-2.5 text-sm text-ink disabled:opacity-60";

/** What is typed until it is saved, when the field is left. What is saved elsewhere meanwhile
 * (Claude's words) takes its place. */
export function useSaved(saved: string, onSave: (text: string) => void) {
  const [typed, setTyped] = useState<string | null>(null);
  const [known, setKnown] = useState(saved);
  if (known !== saved) {
    setKnown(saved);
    setTyped(null);
  }
  return {
    value: typed ?? saved,
    onChange: (event: { target: { value: string } }) => setTyped(event.target.value),
    onBlur: () => {
      if (typed !== null && typed !== saved) onSave(typed);
    },
  };
}

/** A label, how much of its limit a text takes, and what its network says of it. */
export function Field({
  id,
  label,
  text = "",
  limit = 0,
  problem = null,
  children,
}: {
  id: string;
  label: string;
  text?: string;
  /** Characters; 0: no count is shown. */
  limit?: number;
  problem?: string | null;
  children: ReactNode;
}) {
  const long = over(text, limit);
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={id} className="text-sm font-medium">
          {label}
        </label>
        {limit > 0 && (
          <span
            data-testid="count"
            className={cn("text-xs tabular-nums", long ? "text-danger" : "text-ink-muted")}
          >
            {text.trim().length.toLocaleString("fr-FR")} / {limit.toLocaleString("fr-FR")}
          </span>
        )}
      </div>
      {children}
      {problem && (
        <p id={`${id}-problem`} className="text-xs text-danger" data-testid="refusal">
          {problem}
        </p>
      )}
    </div>
  );
}

/** One answer among a few, all in sight. */
export function Choice<V extends string>({
  label,
  options,
  value,
  disabled,
  testId,
  onChoose,
}: {
  label: string;
  options: readonly { value: V; label: string }[];
  value: V | null;
  disabled: boolean;
  testId: string;
  onChoose: (value: V) => void;
}) {
  const name = useId();
  return (
    <fieldset className="flex flex-col gap-1.5" data-testid={testId}>
      <legend className="mb-1.5 text-sm font-medium">{label}</legend>
      <div className="flex flex-wrap gap-x-4 gap-y-1.5">
        {options.map((o) => (
          <label key={o.value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name={name}
              value={o.value}
              checked={value === o.value}
              disabled={disabled}
              onChange={() => onChoose(o.value)}
              className="accent-ink"
            />
            {o.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** As soon as it is confirmed, or at an hour of the device's own time. */
export function WhenField({
  dueAt,
  now,
  disabled,
  problem = null,
  label = "Quand",
  onChange,
}: {
  dueAt: string | null;
  now: number;
  disabled: boolean;
  problem?: string | null;
  label?: string;
  onChange: (dueAt: string | null) => void;
}) {
  const id = useId();
  const saved = toLocalInput(dueAt);
  const field = useSaved(saved, (text) => {
    const at = fromLocalInput(text);
    if (at) onChange(at);
  });
  return (
    <div className="flex flex-col gap-1.5" data-testid="when">
      <Choice
        label={label}
        testId="when-choice"
        disabled={disabled}
        value={dueAt ? "later" : "now"}
        options={[
          { value: "now", label: "Dès la confirmation" },
          { value: "later", label: "Programmer" },
        ]}
        onChoose={(v) => onChange(v === "now" ? null : nextHour(now))}
      />
      {dueAt && (
        <>
          <label htmlFor={id} className="sr-only">
            Date et heure
          </label>
          <input
            id={id}
            type="datetime-local"
            data-testid="due-at"
            min={toLocalInput(new Date(now).toISOString())}
            disabled={disabled}
            aria-describedby={problem ? `${id}-problem` : undefined}
            {...field}
            className={cn(FIELD, "h-9 w-56")}
          />
        </>
      )}
      {problem && (
        <p id={`${id}-problem`} className="text-xs text-danger" data-testid="refusal">
          {problem}
        </p>
      )}
    </div>
  );
}

/** The thumbnail: a moment of the very video that leaves, seen before it is taken. */
export function ThumbnailField({
  card,
  network,
  disabled,
  srcOf = assetContentUrl,
  onChange,
}: {
  card: Publication;
  network: string;
  disabled: boolean;
  srcOf?: (assetId: string) => string;
  onChange: (atS: number | null) => void;
}) {
  const id = useId();
  const video = useRef<HTMLVideoElement>(null);
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(card.thumbnail_at_s ?? 0);
  const lasts = Math.max(0, (card.file.duration_ms ?? 0) / 1000 - 0.1);
  const show = (seconds: number) => {
    setAt(seconds);
    if (video.current) video.current.currentTime = seconds;
  };
  const take = (seconds: number | null) => {
    setOpen(false);
    onChange(seconds);
  };
  return (
    <div className="flex items-center gap-3" data-testid="thumbnail">
      <Thumb
        src={card.thumbnail ? srcOf(card.thumbnail.id) : null}
        alt=""
        seed={card.id}
        ratio={String((card.file.width ?? 9) / (card.file.height ?? 16))}
        label=""
        className="w-10 shrink-0"
      />
      <div className="flex min-w-0 flex-col items-start gap-1">
        <p className="text-sm">
          <span className="font-medium">Miniature</span>{" "}
          <span className="text-ink-muted">
            {card.thumbnail ? "choisie par vous" : `choisie par ${network}`}
          </span>
        </p>
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger asChild>
            <Button variant="outline" size="sm" disabled={disabled} data-testid="choose-thumbnail">
              <ImageIcon aria-hidden="true" />
              {card.thumbnail ? "Changer l’image" : "Choisir l’image"}
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" aria-label="Choisir la miniature" className="w-64">
            <video
              ref={video}
              src={srcOf(card.file.id)}
              muted
              playsInline
              preload="auto"
              onLoadedMetadata={() => show(at)}
              className="mx-auto max-h-72 rounded-chip bg-canvas"
            />
            <label htmlFor={id} className="mt-3 block text-xs text-ink-muted">
              Moment de la vidéo : {at.toFixed(1).replace(".", ",")} s
            </label>
            <input
              id={id}
              type="range"
              min={0}
              max={lasts}
              step={0.1}
              value={at}
              onChange={(event) => show(Number(event.target.value))}
              className="w-full accent-ink"
            />
            <div className="mt-3 flex flex-col gap-1.5">
              <Button size="sm" onClick={() => take(at)} data-testid="take-thumbnail">
                Prendre cette image
              </Button>
              {card.thumbnail && (
                <Button size="sm" variant="ghost" onClick={() => take(null)}>
                  Laisser {network} choisir
                </Button>
              )}
            </div>
          </PopoverContent>
        </Popover>
      </div>
    </div>
  );
}
