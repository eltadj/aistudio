import Link from "next/link";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { TagChip } from "@/components/studio/tag-chip";
import { Thumb } from "@/components/studio/thumb";
import { initials, kindName } from "@/lib/entity";
import { type LibraryEntity, capsuleLine, thumbnailRatio, thumbnailUrl } from "@/lib/library";
import { cn } from "@/lib/utils";

/** Tags shown on a card; the rest is counted. */
const CARD_TAGS = 2;
/** A list of cards: rows of one height, each card as wide as its image (ST-21). */
export const CARD_WALL = "flex flex-wrap gap-4";
const CARD_HEIGHT = "h-76 max-w-full";
/** Ratios a card takes; beyond, the image is cropped rather than the card made unreadable. */
const RATIO = { min: 0.66, max: 1.9 };

/**
 * An entity in the library (docs/plan.md 17.5, S8; ST-21): its main image at its real ratio is
 * the card, its name, lifecycle, what backs it and its first tags written at the foot. The
 * whole card opens the entity sheet.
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
  const ratio = Math.min(RATIO.max, Math.max(RATIO.min, thumbnailRatio(entity)));
  const extra = entity.tags.length - CARD_TAGS;
  return (
    <Link
      href={href}
      data-testid="entity-card"
      data-entity-id={entity.id}
      data-lifecycle={entity.lifecycle}
      style={{ aspectRatio: String(ratio) }}
      className={cn(
        "group relative block overflow-hidden rounded-card bg-raised outline-offset-2",
        CARD_HEIGHT,
        entity.lifecycle === "draft" && "border border-dashed border-line-strong",
        className,
      )}
    >
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio
        <img
          src={src}
          alt={`Image principale de ${entity.name}`}
          data-testid="entity-card-image"
          loading="lazy"
          decoding="async"
          draggable={false}
          className="absolute inset-0 size-full object-cover transition-transform duration-300 group-hover:scale-[1.02]"
        />
      ) : (
        <Thumb
          alt=""
          seed={entity.id}
          label={initials(entity.name)}
          ratio="auto"
          rounded="rounded-none"
          className="absolute inset-0 size-full pb-16 text-4xl"
        />
      )}
      <div className="absolute inset-x-0 bottom-0 flex flex-col gap-1.5 bg-linear-to-t from-canvas via-canvas/85 to-transparent p-3 pt-12">
        <div className="flex min-w-0 items-center justify-between gap-2">
          <span className="truncate text-base font-semibold text-ink" data-slot="entity-name">
            {entity.name}
          </span>
          <LifecycleBadge lifecycle={entity.lifecycle} capsuleVersion={entity.capsule_version} />
        </div>
        <p className="truncate text-xs text-draft">
          {kindName(entity.kind)} · <span data-slot="capsule-line">{capsuleLine(entity)}</span>
        </p>
        {entity.tags.length > 0 && (
          <div className="flex min-w-0 flex-wrap items-center gap-1">
            {entity.tags.slice(0, CARD_TAGS).map((tag) => (
              <TagChip key={tag} label={tag} className="max-w-full truncate" />
            ))}
            {extra > 0 && (
              <span className="text-xs text-draft">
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
      className={cn(
        "aspect-[3/4] animate-pulse rounded-card bg-raised motion-reduce:animate-none",
        CARD_HEIGHT,
      )}
    />
  );
}
