"use client";

import { QuickActions, ResumeHero, ToValidate } from "@/components/home/home-screen";
import { DemoCard } from "@/components/start/start-screen";
import { UniverseForm } from "@/components/start/universe-form";
import { EMPTY_FORM, type UniverseForm as Form } from "@/lib/start";
import { exploration, fingerprint } from "./lab-demo";

// Frozen data for the S2 Start and S1 Home states (L2-10).
const NOOP = () => {};

const FILLED: Form = {
  ...EMPTY_FORM,
  name: "La Laverie de la Lune",
  logline: "Chaque nuit, une laverie recoud les vies de son quartier.",
  format: "16:9",
  episodeSeconds: 700,
  artDirection: "Gouache texturée, néons verts la nuit.",
  styleImages: [
    {
      asset_id: "5d1f0c4e-7a2b-4c1d-9e3f-0a1b2c3d4e01",
      sha256: "a1".repeat(32),
      width: 1280,
      height: 720,
    },
    {
      asset_id: "5d1f0c4e-7a2b-4c1d-9e3f-0a1b2c3d4e02",
      sha256: "b2".repeat(32),
      width: 768,
      height: 1024,
    },
  ],
};

export function StartFormDemo() {
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="rounded-card border border-line bg-panel p-4">
        <UniverseForm onSubmit={NOOP} />
      </div>
      <div className="rounded-card border border-line bg-panel p-4">
        <UniverseForm
          initial={FILLED}
          initialErrors={{ episodeSeconds: "Entre 10 et 600 secondes." }}
          error="Ce nom est déjà pris."
          onSubmit={NOOP}
          imageSrc={() => ""}
        />
      </div>
      <div className="flex flex-col gap-4">
        <DemoCard onImport={NOOP} />
        <DemoCard pending onImport={NOOP} />
      </div>
    </div>
  );
}

export function HomePartsDemo() {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <ResumeHero
        exploration={exploration({
          id: "x-arthur",
          title: "Arthur Penn",
          kind: "character",
          step: 7,
          generations: 3,
        })}
        href="/dev/ui"
        imageSrc={fingerprint("#6f9a8a", 832, 1216, [1, 5, 12, 3, 9, 2, 0, 15])}
      />
      <ResumeHero
        exploration={exploration({ id: "x-pluie", title: "Sous la pluie", kind: "free" })}
        href="/dev/ui"
      />
      <div className="flex flex-col gap-3">
        <QuickActions onNewCharacter={NOOP} onNewLocation={NOOP} onNewExploration={NOOP} />
        <QuickActions
          pending="character"
          onNewCharacter={NOOP}
          onNewLocation={NOOP}
          onNewExploration={NOOP}
        />
      </div>
      <div className="flex flex-col gap-4 rounded-card border border-line bg-panel p-4">
        <ToValidate references={0} changeSets={0} />
        <ToValidate references={50} moreReferences changeSets={1} />
        <ToValidate references={null} changeSets={null} />
      </div>
    </div>
  );
}
