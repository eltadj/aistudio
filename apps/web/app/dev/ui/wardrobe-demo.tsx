"use client";

import { OutfitCard } from "@/components/library/wardrobe";
import type { Outfit } from "@/lib/wardrobe";

const at = (episode: number) => ({ ir_version: "1" as const, episode, scene: 0, beat: 0, shot: 0 });
const BASE: Outfit = {
  slug: "le-cire-jaune",
  name: "Le Ciré jaune",
  entity_id: "o1",
  lifecycle: "canonical",
  exploration_id: "x1",
  asset_id: null,
  images: 7,
  version: 2,
  since: at(5),
  worn: true,
};
const LOOKS: Outfit[] = [
  BASE,
  { ...BASE, slug: "costume", name: "Le Costume du dimanche", since: at(0), worn: false },
  {
    ...BASE,
    slug: "blouse",
    name: "La Blouse",
    lifecycle: "candidate",
    images: 0,
    since: null,
    worn: false,
  },
  {
    ...BASE,
    slug: "draft-1",
    name: "Tenue de Arthur Penn",
    lifecycle: "draft",
    images: 0,
    since: null,
    worn: false,
  },
];

/** A wardrobe: in the story and worn, in the story, waiting for a decision, being made. */
export function WardrobeDemo() {
  return (
    <ul className="flex flex-wrap gap-3">
      {LOOKS.map((look) => (
        <OutfitCard
          key={look.slug}
          look={look}
          labHref="/dev/ui"
          sheetHref={look.lifecycle === "draft" ? null : "/dev/ui"}
          onUse={() => undefined}
        />
      ))}
    </ul>
  );
}
