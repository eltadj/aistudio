"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import { MentionPill } from "@/components/studio/mention-pill";
import { normalizeSegments } from "@/lib/prompt-doc";
import { cn } from "@/lib/utils";
import { useMentionSource } from "./mention-source";

function MentionInView({ id, label }: { id: string; label: string }) {
  const current = useMentionSource().useCurrent(id);
  return <MentionPill entity={current ?? { id, name: label }} />;
}

/** A `PromptDoc` as text with pills: each mention shows the entity's current name. */
export function PromptView({ prompt, className }: { prompt: PromptDoc; className?: string }) {
  return (
    <p className={cn("text-sm whitespace-pre-wrap text-ink", className)} data-slot="prompt-view">
      {normalizeSegments(prompt.segments ?? []).map((segment, i) => {
        if (segment.kind === "text") return <span key={i}>{segment.text}</span>;
        if (segment.kind === "mention") {
          return <MentionInView key={i} id={segment.entity.entity_id} label={segment.label} />;
        }
        return (
          <span
            key={i}
            className="mx-px inline-flex h-6 items-center rounded-chip border border-line-strong bg-overlay px-1.5 align-middle text-xs text-ink-muted"
          >
            image
          </span>
        );
      })}
    </p>
  );
}
