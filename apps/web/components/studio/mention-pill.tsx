"use client";

import Link from "next/link";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { ENTITY_KIND_LABELS, type EntityKind } from "@/lib/entity";
import type { Lifecycle } from "@/lib/lifecycle";
import { cn } from "@/lib/utils";
import { LifecycleBadge } from "./lifecycle-badge";
import { Thumb } from "./thumb";

export interface MentionEntity {
  id: string;
  name: string;
  kind: EntityKind;
  lifecycle: Lifecycle;
  capsuleVersion?: number | null;
  thumbnailUrl?: string | null;
  /** One line for the identity card (logline). */
  summary?: string | null;
}

/**
 * A mention (docs/plan.md 17.4): avatar, name and a mini lifecycle badge, always bound to
 * the entity id (never plain "@Name" text). Hover or focus shows the identity card.
 */
export function MentionPill({
  entity,
  href,
  className,
}: {
  entity: MentionEntity;
  href?: string;
  className?: string;
}) {
  const pill = cn(
    "inline-flex h-6 max-w-56 items-center gap-1 rounded-full border border-line-strong bg-overlay py-0.5 pr-1 pl-0.5 align-middle text-xs font-medium text-ink hover:border-ink-muted",
    className,
  );
  const body = (
    <>
      <Thumb
        src={entity.thumbnailUrl}
        alt=""
        seed={entity.id}
        label={entity.name.charAt(0).toUpperCase()}
        rounded="rounded-full"
        className="size-5 text-[0.6rem]"
      />
      <span className="truncate">{entity.name}</span>
      <LifecycleBadge
        lifecycle={entity.lifecycle}
        capsuleVersion={entity.capsuleVersion}
        size="mini"
      />
    </>
  );
  return (
    <HoverCard openDelay={300} closeDelay={100}>
      <HoverCardTrigger asChild>
        {href ? (
          <Link href={href} data-slot="mention-pill" data-entity-id={entity.id} className={pill}>
            {body}
          </Link>
        ) : (
          <span tabIndex={0} data-slot="mention-pill" data-entity-id={entity.id} className={pill}>
            {body}
          </span>
        )}
      </HoverCardTrigger>
      <HoverCardContent data-slot="mention-card" data-entity-id={entity.id}>
        <div className="flex gap-3">
          <Thumb
            src={entity.thumbnailUrl}
            alt={`Vignette de ${entity.name}`}
            seed={entity.id}
            className="size-16 shrink-0 text-xl"
          />
          <div className="min-w-0 space-y-1">
            <p className="truncate font-semibold">{entity.name}</p>
            <p className="text-xs text-ink-muted">{ENTITY_KIND_LABELS[entity.kind]}</p>
            <LifecycleBadge lifecycle={entity.lifecycle} capsuleVersion={entity.capsuleVersion} />
          </div>
        </div>
        {entity.summary && <p className="mt-2 text-xs text-ink-muted">{entity.summary}</p>}
      </HoverCardContent>
    </HoverCard>
  );
}
