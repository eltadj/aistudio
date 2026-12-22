"use client";

import { CompareChangesView, IdentityPair, type Recipe } from "@/components/media/compare-changes";
import type { Model } from "@/lib/lab";

const MODELS = [
  {
    backend_id: "one",
    label: "Nano Banana 3",
    params: [
      { name: "ratio", label: "Format" },
      { name: "resolution", label: "Définition" },
    ],
  },
  { backend_id: "two", label: "Muse Image 2", params: [{ name: "ratio", label: "Format" }] },
] as unknown as Model[];

const ref = (asset_id: string, label: string) => ({
  item: { asset_id, label, media: "video" as const },
});

const recipe = (over: object): Recipe =>
  ({
    prompt_doc: null,
    spec: {
      prompt: "Mira traverse la halle en manteau jaune, sous la pluie",
      instruction: "",
      references: [ref("face", "Mira, face"), ref("halle", "Halle, nuit")],
      source_asset_id: null,
      backend_id: "one",
      params: { ratio: "9:16", resolution: "2K" },
      n_outputs: 1,
      ...over,
    },
  }) as unknown as Recipe;

const A = recipe({});
const B = recipe({
  prompt: "Mira traverse la halle en manteau rouge, au lever du jour",
  references: [ref("face", "Mira, face"), ref("aube", "Halle, aube"), ref("bonnet", "Bonnet")],
  backend_id: "two",
  params: { ratio: "9:16" },
});
const check = { threshold: 0.6, compared_with: ["face"], cost_usd: 0 };

/** The comparison panel: everything differs and one image drifts; nothing differs; no
 * embedding service; a medium made elsewhere. */
export function CompareChangesDemo() {
  return (
    <div className="flex flex-wrap gap-4">
      <CompareChangesView
        a={A}
        b={B}
        models={MODELS}
        identity={
          <IdentityPair
            a="1"
            b="2"
            check={{
              ...check,
              model: "dinov2",
              reference: "anchors",
              scores: [
                { asset_id: "1", identity: 0.91, below: false },
                { asset_id: "2", identity: 0.48, below: true },
              ],
            }}
          />
        }
      />
      <CompareChangesView
        a={A}
        b={A}
        models={MODELS}
        identity={
          <IdentityPair
            a="1"
            b="2"
            check={{ ...check, model: null, reference: "anchors", scores: [] }}
          />
        }
      />
      <CompareChangesView a={A} b={null} models={MODELS} />
    </div>
  );
}
