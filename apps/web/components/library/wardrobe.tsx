"use client";

import { FlaskConical, Shirt } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { useExperimentWith, useNewOutfit, useOutfits } from "@/lib/canon-queries";
import { isLifecycle } from "@/lib/lifecycle";
import { type Outfit, lookLine } from "@/lib/wardrobe";

/** One outfit: its image, its name, where it stands, and the one next thing to do with it. */
export function OutfitCard({
  look,
  labHref,
  sheetHref,
  imageSrc,
  busy = false,
  onUse,
}: {
  look: Outfit;
  /** The journey where it is made, while it is not in the story. */
  labHref: string | null;
  sheetHref: string | null;
  /** The image's URL, when not the stored one (the /dev/ui gallery). */
  imageSrc?: string;
  busy?: boolean;
  /** A scene with the character in it. */
  onUse: () => void;
}) {
  const src = imageSrc ?? (look.asset_id ? assetContentUrl(look.asset_id) : null);
  const ready = look.since !== null || look.images > 0;
  return (
    <li
      data-testid="outfit-card"
      data-slug={look.slug}
      className="flex w-44 flex-col gap-2 rounded-card border border-line bg-panel p-2"
    >
      <div className="flex h-52 items-center justify-center overflow-hidden rounded-chip bg-canvas">
        {src ? (
          /* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */
          <img src={src} alt={look.name} loading="lazy" className="size-full object-contain" />
        ) : (
          <Thumb alt="" seed={look.slug} label="Tenue" ratio="11 / 13" className="h-full" />
        )}
      </div>
      <div className="min-w-0 space-y-1">
        <p className="truncate text-sm font-medium" title={look.name}>
          {sheetHref ? (
            <Link href={sheetHref} className="hover:underline">
              {look.name}
            </Link>
          ) : (
            look.name
          )}
        </p>
        {look.lifecycle && isLifecycle(look.lifecycle) && (
          <LifecycleBadge lifecycle={look.lifecycle} capsuleVersion={null} />
        )}
        <p className="text-xs text-ink-muted" data-testid="outfit-line">
          {lookLine(look)}
        </p>
      </div>
      {ready ? (
        <Button variant="outline" size="sm" disabled={busy} onClick={onUse} className="mt-auto">
          Utiliser dans une scène
        </Button>
      ) : (
        labHref && (
          <Button variant="outline" size="sm" asChild className="mt-auto">
            <Link href={labHref}>Continuer</Link>
          </Button>
        )
      )}
    </li>
  );
}

/**
 * The wardrobe of a character (L2-02): « Nouvelle tenue » opens a guided journey whose images
 * are drawn on them; « Essayer une tenue » is a free try that changes nothing of who they are.
 */
export function Wardrobe({
  entity,
  universeId,
  universeSlug,
}: {
  entity: { id: string; slug: string; name: string };
  universeId: string | undefined;
  universeSlug: string;
}) {
  const router = useRouter();
  const outfits = useOutfits(entity.id);
  const create = useNewOutfit(universeId);
  const attempt = useExperimentWith(universeId);
  const lab = `/u/${universeSlug}/lab`;
  const busy = create.isPending || attempt.isPending;
  const looks = outfits.data ?? [];
  const failure = create.error ?? attempt.error ?? outfits.error;
  return (
    <section aria-label={`Tenues de ${entity.name}`} className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          data-testid="new-outfit"
          disabled={busy || !universeId}
          onClick={() =>
            create.mutate(entity, { onSuccess: (x) => router.push(`${lab}/${x.id}?step=2`) })
          }
        >
          <Shirt aria-hidden="true" />
          Nouvelle tenue
        </Button>
        <Button
          variant="outline"
          data-testid="try-outfit"
          disabled={busy || !universeId}
          onClick={() =>
            attempt.mutate(
              { ...entity, title: `Essayage · ${entity.name}`, then: "wearing" },
              { onSuccess: (x) => router.push(`${lab}/${x.id}`) },
            )
          }
        >
          <FlaskConical aria-hidden="true" />
          Essayer une tenue
        </Button>
        <p className="text-xs text-ink-muted">
          Un essai ne change rien à {entity.name} ; une nouvelle tenue rejoint sa garde-robe quand
          vous l’approuvez.
        </p>
      </div>
      {failure && (
        <p role="alert" className="text-sm text-danger">
          {failure.message}
        </p>
      )}
      {outfits.isPending ? (
        <div aria-busy="true" className="h-52 animate-pulse rounded-card bg-raised" />
      ) : looks.length === 0 ? (
        <p className="text-sm text-ink-muted" data-testid="wardrobe-empty">
          {entity.name} n’a que sa tenue habituelle.
        </p>
      ) : (
        <ul className="flex flex-wrap gap-3" data-testid="wardrobe">
          {looks.map((look) => (
            <OutfitCard
              key={look.slug}
              look={look}
              labHref={look.exploration_id ? `${lab}/${look.exploration_id}` : null}
              sheetHref={
                look.lifecycle && look.lifecycle !== "draft"
                  ? `/u/${universeSlug}/library/${look.slug}`
                  : null
              }
              busy={busy}
              onUse={() =>
                attempt.mutate(
                  { ...entity, title: `${entity.name} · ${look.name}` },
                  {
                    onSuccess: (x) =>
                      router.push(`${lab}/${x.id}?outfit=${entity.id}:${look.slug}`),
                  },
                )
              }
            />
          ))}
        </ul>
      )}
    </section>
  );
}
