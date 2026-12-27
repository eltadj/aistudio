"use client";

import { useState } from "react";
import { StudioModelChoices, StudioModelMenu } from "@/components/lab/studio-model";
import {
  type Manner,
  type ModelChoice,
  type StudioMedia,
  mannerOf,
  modelInForce,
} from "@/lib/studio-model";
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

const film = (
  backendId: string,
  label: string,
  about: string | null,
  params: Param[] = [],
): Model => ({ ...model(backendId, label, about, params), kind: "video", operators: ["generate"] });

const FILMS = [
  film("muse-video", "Muse Video 2 (fal)", null),
  film("seedance", "Seedance 2.5 (fal)", null),
  film("heygen", "HeyGen Video 1 (fal)", null, [
    param({
      name: "resolution",
      label: "Définition",
      values: ["480p", "768p", "1080p", "2k"],
      value_labels: { "480p": "480p, brouillon", "2k": "2K" },
      default: "768p",
    }),
    param({
      name: "enhancement",
      label: "Texte envoyé",
      values: ["disabled", "turbo", "quality", "ultraquality"],
      value_labels: {
        disabled: "Vos mots, tels quels",
        turbo: "Réécrit, vite",
        quality: "Réécrit avec soin",
        ultraquality: "Réécrit au mieux, plus lent",
      },
      default: "disabled",
    }),
  ]),
];
const FILM_USD = { "muse-video": 0.4, seedance: 2.37, heygen: 0.175 };
const FILM_OPTIONS = {
  "resolution=480p": 0.1,
  "resolution=768p": 0.175,
  "resolution=1080p": 0.375,
  "resolution=2k": 0.375,
};

/** A choice kept here, as the studio keeps it. */
function useDemoChoice(media: StudioMedia, models: readonly Model[], first: ModelChoice) {
  const [choice, setChoice] = useState<ModelChoice>(first);
  const chosen = modelInForce(models, choice)!;
  const manner: Manner = mannerOf(chosen, choice);
  return {
    media,
    models,
    model: chosen,
    manner,
    chosen: choice.chosen ?? true,
    onModel: (backend_id: string) => setChoice((c) => ({ ...c, backend_id, chosen: true })),
    onManner: (name: string, value: Manner[string]) =>
      setChoice((c) => ({
        ...c,
        params: { ...c.params, [chosen.backend_id]: { ...manner, [name]: value } },
      })),
    onStudio:
      media === "video"
        ? () => setChoice((c) => ({ ...c, backend_id: null, chosen: false }))
        : undefined,
  };
}

/** The choice of what films: one of its own, then the studio's. */
export function VideoModelDemo() {
  const picked = useDemoChoice("video", FILMS, { backend_id: "heygen", chosen: true, params: {} });
  const left = useDemoChoice("video", FILMS, { backend_id: null, chosen: false, params: {} });
  const scope = "Il fera toutes les prochaines vidéos du studio. Prix pour un nouveau clip de 5 s.";
  return (
    <div className="flex flex-wrap items-start gap-8" data-testid="video-model-demo">
      {[picked, left].map((common, n) => (
        <div key={n} className="flex w-96 flex-col items-start gap-3">
          <div className="w-full rounded-card border border-line bg-panel p-3 text-sm">
            <StudioModelChoices
              {...common}
              scope={scope}
              modelUsd={FILM_USD}
              optionUsd={FILM_OPTIONS}
            />
          </div>
          <StudioModelMenu {...common} look="bar" />
          <StudioModelMenu {...common} named />
        </div>
      ))}
    </div>
  );
}

/** The choice open, then the button that opens it: in the top bar, beside a launch, locked. */
export function StudioModelDemo() {
  const common = useDemoChoice("image", MODELS, { backend_id: "flare", params: {} });
  return (
    <div className="flex flex-wrap items-start gap-8" data-testid="studio-model-demo">
      <div className="w-96 rounded-card border border-line bg-panel p-3 text-sm">
        <StudioModelChoices
          {...common}
          scope="Il fera toutes les prochaines images du studio. Prix pour une image."
          modelUsd={USD}
          optionUsd={OPTIONS}
        />
      </div>
      <div className="flex flex-col items-start gap-3">
        <StudioModelMenu {...common} look="bar" />
        <StudioModelMenu {...common} />
        <StudioModelMenu {...common} disabled />
      </div>
    </div>
  );
}
