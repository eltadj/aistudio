"use client";

import {
  Check,
  Columns2,
  ExternalLink,
  Film,
  type LucideIcon,
  Sparkles,
  Tag,
  X,
} from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { withAnimate } from "@/lib/animate";
import { episodeHref } from "@/lib/episode";
import { BULK_MAX, type GalleryItem } from "@/lib/gallery";

/** What a person can do with outputs of the gallery; none of it launches anything paid. */
export interface GalleryActions {
  busy: boolean;
  onState: (ids: string[], state: "new" | "kept" | "rejected") => void;
  onTag: (ids: string[], tag: string) => void;
  /** Two outputs in the viewer, side by side. */
  onCompare: (a: GalleryItem, b: GalleryItem) => void;
  /** « Plus comme celle-ci ». */
  onLike: (item: GalleryItem) => void;
}

function Act({
  icon: Icon,
  label,
  onClick,
  disabled,
  testId,
}: {
  icon: LucideIcon;
  label: string;
  onClick: () => void;
  disabled?: boolean;
  testId: string;
}) {
  return (
    <Button variant="outline" size="sm" onClick={onClick} disabled={disabled} data-testid={testId}>
      <Icon aria-hidden="true" />
      {label}
    </Button>
  );
}

function TagAct({ onTag, disabled }: { onTag: (tag: string) => void; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const id = useId();
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled} data-testid="gallery-tag">
          <Tag aria-hidden="true" />
          Ajouter un tag
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-64 p-3">
        <form
          className="flex flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const tag = text.trim();
            if (!tag) return;
            onTag(tag);
            setText("");
            setOpen(false);
          }}
        >
          <label htmlFor={id} className="text-sm">
            Tag à ajouter
          </label>
          <input
            id={id}
            value={text}
            maxLength={60}
            onChange={(e) => setText(e.target.value)}
            placeholder="écharpe rouge"
            className="h-9 rounded-chip border border-line bg-raised px-2.5 text-sm placeholder:text-ink-faint"
          />
          <Button type="submit" size="sm" disabled={!text.trim()} className="self-end">
            Ajouter
          </Button>
        </form>
      </PopoverContent>
    </Popover>
  );
}

/** Where an output was made: the exploration open on it, or its episode. */
export function outputHref(item: GalleryItem, universeSlug: string): string | null {
  if (item.episode_id) return episodeHref(item.episode_id, item.media);
  if (!item.exploration_id) return null;
  return `/u/${universeSlug}/lab/${item.exploration_id}?output=${item.output.id}`;
}

/**
 * What applies to the outputs picked (docs/plan.md 17.5, S11: « actions groupées »): keep,
 * reject, tag, compare two of them; for one alone, « Plus comme celle-ci » and where it was made.
 */
export function GallerySelectionBar({
  items,
  universeSlug,
  actions,
  onClear,
}: {
  items: readonly GalleryItem[];
  universeSlug: string;
  actions: GalleryActions;
  onClear: () => void;
}) {
  const ids = items.map((i) => i.output.id);
  const only = items.length === 1 ? items[0]! : null;
  const [a, b] = items;
  const pair = items.length === 2 && a!.media === b!.media && a!.media !== "audio" ? items : null;
  const tooMany = items.length > BULK_MAX;
  const rejected = items.every((i) => i.output.state === "rejected");
  const href = only && outputHref(only, universeSlug);
  return (
    <div
      role="toolbar"
      aria-label="Actions sur la sélection"
      data-testid="gallery-bar"
      className="sticky bottom-3 z-10 flex flex-wrap items-center gap-2 rounded-card border border-line-strong bg-overlay p-2 pl-3 shadow-lg"
    >
      <p className="mr-2 text-sm font-medium" role="status">
        {items.length} choisie{items.length > 1 ? "s" : ""}
      </p>
      <Act
        icon={Check}
        label="Garder"
        testId="gallery-keep"
        disabled={actions.busy || tooMany || items.every((i) => i.output.state === "kept")}
        onClick={() => actions.onState(ids, "kept")}
      />
      {rejected ? (
        <Act
          icon={X}
          label="Ne plus rejeter"
          testId="gallery-restore"
          disabled={actions.busy || tooMany}
          onClick={() => actions.onState(ids, "new")}
        />
      ) : (
        <Act
          icon={X}
          label="Rejeter"
          testId="gallery-reject"
          disabled={actions.busy || tooMany}
          onClick={() => actions.onState(ids, "rejected")}
        />
      )}
      <TagAct onTag={(tag) => actions.onTag(ids, tag)} disabled={actions.busy || tooMany} />
      {pair && (
        <Act
          icon={Columns2}
          label="Comparer"
          testId="gallery-compare"
          onClick={() => actions.onCompare(pair[0]!, pair[1]!)}
        />
      )}
      {only && (
        <Act
          icon={Sparkles}
          label="Plus comme celle-ci"
          testId="gallery-like"
          onClick={() => actions.onLike(only)}
        />
      )}
      {only && href && (
        <Button asChild variant="ghost" size="sm" data-testid="gallery-origin">
          <Link href={href}>
            <ExternalLink aria-hidden="true" />
            {only.episode_id ? "Ouvrir l’épisode" : "Ouvrir dans le Lab"}
          </Link>
        </Button>
      )}
      <span className="flex-1" />
      {tooMany && (
        <p className="text-xs text-warning">{BULK_MAX} au plus à la fois pour garder ou rejeter.</p>
      )}
      <Button variant="ghost" size="sm" onClick={onClear} data-testid="gallery-unpick">
        Tout désélectionner
      </Button>
    </div>
  );
}

/** The same actions for the output shown in the viewer, and « Animer » for an image. */
export function GalleryViewerActions({
  item,
  universeSlug,
  actions,
  close,
}: {
  item: GalleryItem;
  universeSlug: string;
  actions: GalleryActions;
  close: () => void;
}) {
  const { output } = item;
  const href = outputHref(item, universeSlug);
  return (
    <>
      <Button
        variant="outline"
        size="sm"
        aria-pressed={output.state === "kept"}
        disabled={actions.busy}
        onClick={() => actions.onState([output.id], output.state === "kept" ? "new" : "kept")}
      >
        <Check aria-hidden="true" />
        {output.state === "kept" ? "Gardée" : "Garder"}
      </Button>
      <Button
        variant="outline"
        size="sm"
        aria-pressed={output.state === "rejected"}
        disabled={actions.busy}
        onClick={() =>
          actions.onState([output.id], output.state === "rejected" ? "new" : "rejected")
        }
      >
        <X aria-hidden="true" />
        {output.state === "rejected" ? "Rejetée" : "Rejeter"}
      </Button>
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          close();
          actions.onLike(item);
        }}
      >
        <Sparkles aria-hidden="true" />
        Plus comme celle-ci
      </Button>
      {item.exploration_id && item.media === "image" && (
        <Button asChild variant="outline" size="sm">
          <Link
            href={`/u/${universeSlug}/lab/${item.exploration_id}${withAnimate("", output.asset.id)}`}
            onClick={close}
          >
            <Film aria-hidden="true" />
            Animer
          </Link>
        </Button>
      )}
      {href && (
        <Button asChild variant="outline" size="sm">
          <Link href={href} onClick={close}>
            <ExternalLink aria-hidden="true" />
            {item.episode_id ? "Ouvrir l’épisode" : "Ouvrir dans le Lab"}
          </Link>
        </Button>
      )}
    </>
  );
}
