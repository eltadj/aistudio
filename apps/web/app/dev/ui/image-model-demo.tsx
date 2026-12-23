"use client";

import { useState } from "react";
import { ImageModelChoices, ImageModelMenu } from "@/components/lab/image-model";
import type { ImageChoice, Manner } from "@/lib/image-model";
import { mannerOf, modelInForce } from "@/lib/image-model";
import type { Model, Param } from "@/lib/lab";

const RATE = { currency: "USD" } as unknown as Model["cost"];

function param(p: Partial<Param> & Pick<Param, "name" | "label">): Param {
  return {
    type: "enum",
    help: null,
    default: null,
    min: null,
    max: null,
    max_length: null,
    values: null,
    value_labels: null,
    operators: null,
    ...p,
  };
}

function model(backendId: string, label: string, about: string | null, params: Param[]): Model {
  return {
    backend_id: backendId,
    kind: "image",
    label,
    about,
    model: label,
    fake: false,
    operators: ["generate", "edit", "variation"],
    params,
    supports: {},
    limits: { max_outputs: 4 } as Model["limits"],
    cost: RATE,
    price: null,
    output_retention_days: null,
  };
}

const RESOLUTION = param({
  name: "resolution",
  label: "Résolution",
  values: ["1K", "2K", "4K"],
  default: "1K",
});
const QUALITY = param({
  name: "quality",
  label: "Qualité",
  values: ["low", "medium", "high", "xhigh", "max"],
  value_labels: {
    low: "Basse",
    medium: "Moyenne",
    high: "Haute",
    xhigh: "Très haute",
    max: "Maximale",
  },
  default: "high",
  help: "C’est surtout elle qui fait le prix. « Haute » est le réglage habituel.",
});

const MODELS = [
  model("nano", "Nano Banana 3 (fal)", null, [RESOLUTION]),
  model("flare", "ChatGPT Image 2.6 Flare (fal)", "Rapide, pour tous les jours", [
    QUALITY,
    RESOLUTION,
  ]),
  model("sunburst", "ChatGPT Image 2.6 Sunburst (fal)", "Plus lent, pour les détails fins", [
    QUALITY,
    RESOLUTION,
  ]),
  model("muse", "Muse Image 2 (fal)", null, []),
];
const USD = { nano: 0.059, flare: 0.046, sunburst: 0.046, muse: 0.01 };
const OPTIONS = {
  "quality=low": 0.025,
  "quality=medium": 0.04,
  "quality=high": 0.046,
  "quality=xhigh": 0.078,
  "quality=max": 0.169,
  "resolution=1K": 0.046,
  "resolution=2K": 0.087,
  // 4K is still being priced.
};

/** The choice open, then the button that opens it: in the top bar, beside a launch, locked. */
export function ImageModelDemo() {
  const [choice, setChoice] = useState<ImageChoice>({ backend_id: "flare", params: {} });
  const chosen = modelInForce(MODELS, choice)!;
  const manner: Manner = mannerOf(chosen, choice);
  const common = {
    models: MODELS,
    model: chosen,
    manner,
    onModel: (backend_id: string) => setChoice((c) => ({ ...c, backend_id })),
    onManner: (name: string, value: Manner[string]) =>
      setChoice((c) => ({
        ...c,
        params: { ...c.params, [chosen.backend_id]: { ...manner, [name]: value } },
      })),
  };
  return (
    <div className="flex flex-wrap items-start gap-8" data-testid="image-model-demo">
      <div className="w-96 rounded-card border border-line bg-panel p-3 text-sm">
        <ImageModelChoices
          {...common}
          scope="Il fera toutes les prochaines images du studio. Prix pour une image."
          modelUsd={USD}
          optionUsd={OPTIONS}
        />
      </div>
      <div className="flex flex-col items-start gap-3">
        <ImageModelMenu {...common} look="bar" />
        <ImageModelMenu {...common} />
        <ImageModelMenu {...common} disabled />
      </div>
    </div>
  );
}
