"use client";

import { useState } from "react";
import { DirectionsView } from "@/components/lab/journey/directions-panel";
import { LaunchButton } from "@/components/lab/launch-button";
import { StyleForm } from "@/components/world/style-editor";
import type { Direction } from "@/lib/directions";
import type { StyleImage } from "@/lib/start";
import { fingerprint } from "./lab-demo";

const COLOURS: Record<string, string> = {
  encre: "#c9b48a",
  gouache: "#33456e",
  ombres: "#8c5a3c",
};
const image = (id: string): StyleImage => ({ asset_id: id, sha256: id, width: 90, height: 160 });
const srcOf = (i: StyleImage) => fingerprint(COLOURS[i.asset_id] ?? "#666", 90, 160, []);
const noop = () => {};

const LOOKS: Direction[] = [
  {
    axis: "line",
    title: "Encre épaisse",
    pitch: "Un contour noir irrégulier porte tout le dessin.",
    prompt: "A girl folding sheets in a night laundromat, thick uneven black ink outlines",
  },
  {
    axis: "colour",
    title: "Gouache nocturne",
    pitch: "Deux couleurs seulement : bleu nuit et rose néon.",
    prompt: "A girl folding sheets in a night laundromat, gouache masses, deep blue and neon pink",
  },
  {
    axis: "light",
    title: "Théâtre d’ombres",
    pitch: "Une lampe unique découpe des silhouettes.",
    prompt: "Paper silhouettes behind a lit screen, one hard lamp, shadow theatre",
  },
  {
    axis: "texture",
    title: "Pâte à modeler",
    pitch: "Tout est modelé à la main, on voit les doigts.",
    prompt: "Clay puppets and felt laundry on a tiny handmade set, visible fingerprints",
  },
];

/** Four looks to compare, then the form that makes some of them the universe's style. */
export function StyleDemo() {
  const [images, setImages] = useState([image("encre"), image("gouache")]);
  const [guide, setGuide] = useState(
    "Contour à l’encre noire, irrégulier. Aplats bleu nuit et ocre, ombres hachurées, grain de papier.",
  );
  return (
    <div className="flex max-w-3xl flex-col gap-4">
      <DirectionsView
        directions={LOOKS}
        picked={[0, 1, 3]}
        prices={[0.13, 0.13, 0.13, 0.13]}
        onToggle={noop}
      />
      <StyleForm
        images={images}
        current={[image("ombres")]}
        guide={guide}
        srcOf={srcOf}
        onImages={setImages}
        onGuide={setGuide}
        onUpload={noop}
        onAdopt={noop}
        onCancel={noop}
        drafting={
          <LaunchButton
            quiet
            label="Rédiger avec Claude"
            estimate={{ estimated_usd: 0.03, blocking: null, requires_confirmation: false }}
            estimating={false}
            disabledReason={null}
            launching={false}
            confirming={false}
            onRequest={noop}
            onConfirm={noop}
            onCancel={noop}
          />
        }
      />
    </div>
  );
}
