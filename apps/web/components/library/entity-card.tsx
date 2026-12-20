import Link from "next/link";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { TagChip } from "@/components/studio/tag-chip";
import { Thumb } from "@/components/studio/thumb";
import { initials, kindName } from "@/lib/entity";
import { type LibraryEntity, capsuleLine, thumbnailRatio, thumbnailUrl } from "@/lib/library";
import { cn } from "@/lib/utils";

/** Tags shown on a card; the rest is counted. */
const CARD_TAGS = 2;

/**
 * An entity in the library (docs/plan.md 17.5, S8): its main image drawn whole at its real
 * ratio in a 3:4 frame, the lifecycle badge, what backs it and its first tags. The whole card
 * opens the entity sheet.
 */
export function EntityCard({
  entity,
  href,
  imageSrc,
  className,
}: {
  entity: LibraryEntity;
  href: string;
  /** The main image's URL, when not the entity's stored thumbnail (the /dev/ui gallery). */
  imageSrc?: string;
  className?: string;
}) {
  const src = imageSrc ?? thumbnailUrl(entity);
  const ratio = thumbnailRatio(entity);
  const extra = entity.tags.length - CARD_TAGS;
  return (
    <Link
      href={href}
      data-testid="entity-card"
      data-entity-id={entity.id}
      data-lifecycle={entity.lifecycle}
      className={cn(
        "group flex h-full flex-col overflow-hidden rounded-card border border-line bg-panel transition-colors hover:border-line-strong hover:bg-raised",
        entity.lifecycle === "draft" && "border-dashed",
        className,
      )}
    >
      <div className="flex aspect-[3/4] items-center justify-center bg-canvas">
        {src ? (
          // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio
          <img
            src={src}
            alt={`Image principale de ${entity.name}`}
            data-testid="entity-card-image"
            loading="lazy"
            decoding="async"
            draggable={false}
            style={{ aspectRatio: String(ratio) }}
            className={cn(
              "block max-h-full max-w-full object-contain",
              ratio < 0.75 ? "h-full" : "w-full",
            )}
          />
        ) : (
          <Thumb
            alt=""
            seed={entity.id}
            label={initials(entity.name)}
            ratio="3 / 4"
            rounded="rounded-none"
            className="h-full w-full text-3xl"
          />
        )}
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5 p-3">
        <div className="flex min-w-0 items-center justify-between gap-2">
          <span className="truncate text-sm font-semibold" data-slot="entity-name">
            {entity.name}
          </span>
          <LifecycleBadge lifecycle={entity.lifecycle} capsuleVersion={entity.capsule_version} />
        </div>
        <p className="truncate text-xs text-ink-muted">
          {kindName(entity.kind)} · <span data-slot="capsule-line">{capsuleLine(entity)}</span>
        </p>
        {entity.tags.length > 0 && (
          <div className="flex min-w-0 flex-wrap items-center gap-1">
            {entity.tags.slice(0, CARD_TAGS).map((tag) => (
              <TagChip key={tag} label={tag} className="max-w-full truncate" />
            ))}
            {extra > 0 && (
              <span className="text-xs text-ink-muted">
                +{extra}
                <span className="sr-only"> autres tags</span>
              </span>
            )}
          </div>
        )}
      </div>
    </Link>
  );
}

/** Placeholder while the cards load: same frame, no content. */
export function EntityCardSkeleton() {
  return (
    <div
      aria-hidden="true"
      className="flex animate-pulse flex-col overflow-hidden rounded-card border border-line bg-panel motion-reduce:animate-none"
    >
      <div className="aspect-[3/4] bg-raised" />
      <div className="space-y-2 p-3">
        <div className="h-4 w-2/3 rounded bg-raised" />
        <div className="h-3 w-1/2 rounded bg-raised" />
      </div>
    </div>
  );
}
