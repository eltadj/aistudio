"use client";

import { BudgetBars, QuickActions, ToValidate } from "@/components/home/home-screen";
import { DemoCard } from "@/components/start/start-screen";
import { UniverseForm } from "@/components/start/universe-form";
import { EMPTY_FORM, type UniverseForm as Form } from "@/lib/start";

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

const cap = (cap_usd: number, spent_usd: number, reserved_usd = 0) => ({
  cap_usd,
  spent_usd,
  reserved_usd,
  remaining_usd: Math.max(0, cap_usd - spent_usd - reserved_usd),
});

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
    <div className="grid gap-4 lg:grid-cols-3">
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
        <BudgetBars lab={cap(30, 4.2, 0.8)} daily={cap(50, 5)} />
        <BudgetBars lab={cap(30, 24.5, 1.5)} daily={cap(50, 49.5, 1)} />
      </div>
      <div className="flex flex-col gap-4 rounded-card border border-line bg-panel p-4">
        <ToValidate references={0} changeSets={0} />
        <ToValidate references={50} moreReferences changeSets={1} />
        <ToValidate references={null} changeSets={null} />
      </div>
    </div>
  );
}
