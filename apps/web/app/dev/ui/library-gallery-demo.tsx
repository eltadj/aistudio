"use client";

import { useState } from "react";
import { GalleryFilterBar } from "@/components/library/gallery-filters";
import { GalleryGrid } from "@/components/library/gallery-grid";
import { GalleryLike } from "@/components/library/gallery-like";
import { SelectionProvider } from "@/components/selection-provider";
import {
  EMPTY_GALLERY,
  type GalleryFilters,
  type GalleryItem,
  type SavedFilter,
  type SimilarEstimate,
  galleryMedia,
} from "@/lib/gallery";
import { mediaSelection } from "@/lib/selection";
import { OUTPUT_COLOURS, estimate, fingerprint, output } from "./lab-demo";

const NOOP = () => undefined;

function item(
  index: number,
  over: Partial<GalleryItem> = {},
  state: "new" | "kept" | "rejected" = "new",
): GalleryItem {
  return {
    output: output(`gallery-${index}`, 0, state),
    media: "image",
    prompt: "Mira traverse la halle sous la pluie",
    backend_id: "one",
    exploration_id: "x1",
    exploration_title: "Mira",
    episode_id: null,
    entity_id: "mira",
    entity_ids: ["mira"],
    use: "free",
    cost_usd: 0.04,
    likeness: null,
    ...over,
  };
}

const ITEMS = [
  item(0, { use: "reference" }, "kept"),
  item(1, { use: "proposed" }),
  item(2, { exploration_title: "La halle, de nuit", cost_usd: 0.12 }, "kept"),
  item(3, {}, "rejected"),
  item(4),
];

const src = (i: GalleryItem) =>
  fingerprint(
    OUTPUT_COLOURS[ITEMS.indexOf(i) % OUTPUT_COLOURS.length] ?? "#6f9a8a",
    832,
    1216,
    [0.2, 0.6, 0.9, 0.4],
  );

const FILTERS: GalleryFilters = {
  ...EMPTY_GALLERY,
  entity: ["mira"],
  state: "kept",
  cost_max: 0.5,
  period: "week",
};

const SAVED = [
  { id: "f1", name: "Mira, gardées", filters: { entity: ["mira"], state: "kept" } },
  { id: "f2", name: "À trier", filters: { state: "new" } },
] as unknown as SavedFilter[];

const SUBJECTS = [
  { id: "mira", name: "Mira", kind: "character", thumbUrl: null },
  { id: "halle", name: "La halle", kind: "location", thumbUrl: null },
];

const TO_READ = {
  ...estimate(0.03),
  method: "image",
  to_read: 27,
  source: ITEMS[0],
} as unknown as SimilarEstimate;

/** The gallery of a universe (S11): its filters, its grid and grouped actions, and the search
 * of what looks like an output. */
export function LibraryGalleryDemo() {
  const [filters, setFilters] = useState(FILTERS);
  const like = { onRead: NOOP, onClose: NOOP, error: null, srcOf: src };
  return (
    <SelectionProvider
      initial={{ items: ITEMS.slice(0, 2).map((i) => mediaSelection("output", galleryMedia(i))) }}
    >
      <div className="space-y-6">
        <GalleryFilterBar
          filters={filters}
          subjects={SUBJECTS}
          models={[{ id: "one", label: "Nano Banana 3", count: 24 }]}
          saved={SAVED}
          saving={false}
          saveError={null}
          onChange={setFilters}
          onSave={(_, done) => done()}
          onForget={NOOP}
        />
        <GalleryGrid
          items={ITEMS}
          label="Créations"
          universeSlug="demo"
          srcOf={src}
          status="5 créations · Cliquez pour choisir, double clic pour agrandir"
          className="h-64"
          actions={{ busy: false, onState: NOOP, onTag: NOOP, onLike: NOOP }}
        />
        <GalleryLike
          {...like}
          source={ITEMS[0]!}
          estimate={{ data: TO_READ, isFetching: false, isError: false, error: null }}
          found={null}
          pending={false}
        />
        <GalleryLike
          {...like}
          source={ITEMS[2]!}
          estimate={{
            data: { ...TO_READ, to_read: 0 },
            isFetching: false,
            isError: false,
            error: null,
          }}
          found={{ method: "words", items: [], cost_usd: 0 }}
          pending={false}
        />
      </div>
    </SelectionProvider>
  );
}
