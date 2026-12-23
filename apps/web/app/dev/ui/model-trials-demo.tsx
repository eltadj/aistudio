"use client";

import { useState } from "react";
import { ModelTrialsSection } from "@/components/learning/model-trials";
import type { FilmModel, ModelTrials, Trial, TrialShot } from "@/lib/model-trials";
import { srcOf, take } from "./production-demo";

const MUSE: FilmModel = {
  id: "muse",
  name: "Muse Video 2",
  first: true,
  usd_per_s: 0.08,
  trials: { right: 0, clips: 0 },
  clips: { right: 0, clips: 0 },
  known: 0,
  dear: false,
  round_usd: 2.4,
};
const DEAR: FilmModel = {
  ...MUSE,
  id: "seedance",
  name: "Seedance 2.5",
  first: false,
  usd_per_s: 0.47,
  dear: true,
};
const NEW: FilmModel = { ...MUSE, id: "new", name: "Nouveau venu", first: false, usd_per_s: 0.09 };

const LABELS = [
  "Un visage",
  "Un geste",
  "Deux personnages",
  "Une marche à deux",
  "Un objet",
  "Un lieu vide",
];

function trials(over: Partial<ModelTrials>): ModelTrials {
  return {
    ready: true,
    needed: 6,
    every_days: 30,
    seconds: 4,
    running: 0,
    night_usd: null,
    max_night_usd: 20,
    models: [],
    shots: LABELS.map((label) => ({ label, says: "", chosen: "Muse Video 2", last: [] })),
    ...over,
  };
}

function trial(model: string, n: number, over: Partial<Trial> = {}): Trial {
  const still = `still-${n % 3}`;
  const clip = { ...take("stored").clip!, id: still, thumbnail_asset_id: still, duration_ms: 4000 };
  return {
    id: `${model}-${n}`,
    model,
    status: "judged",
    right: true,
    wrong: [],
    clip,
    at: "2026-12-24T03:20:00Z",
    ...over,
  };
}

function shot(n: number, chosen: string, last: Trial[]): TrialShot {
  return { label: LABELS[n]!, says: "", chosen, last };
}

const FIRST = trials({ models: [MUSE, DEAR] });
const RUNNING = trials({
  models: [MUSE],
  running: 4,
  night_usd: 3,
  shots: [
    shot(0, "Muse Video 2", [trial("Muse Video 2", 0)]),
    shot(1, "Muse Video 2", [trial("Muse Video 2", 1)]),
    ...[2, 3, 4, 5].map((n) =>
      shot(n, "Muse Video 2", [
        trial("Muse Video 2", n, { status: "filming", right: null, clip: null }),
      ]),
    ),
  ],
});
const COMPARED = trials({
  models: [
    { ...MUSE, trials: { right: 8, clips: 12 }, clips: { right: 51, clips: 73 }, known: 79 },
    { ...NEW, trials: { right: 12, clips: 12 }, clips: { right: 5, clips: 5 }, known: 11 },
    { ...DEAR, trials: { right: 10, clips: 12 }, known: 6 },
  ],
  night_usd: 5,
  shots: LABELS.map((_, n) =>
    shot(n, n % 3 === 2 ? "Nouveau venu" : "Muse Video 2", [
      trial(
        "Muse Video 2",
        n,
        n % 3 === 2 ? { right: false, wrong: ["Une troisième main apparaît"] } : {},
      ),
      trial("Nouveau venu", n + 1),
      n === 4
        ? trial("Seedance 2.5", n, { status: "failed", right: null, clip: null })
        : trial("Seedance 2.5", n + 2),
    ]),
  ),
});

const PRICE = { estimated_usd: 2.4, blocking: null, requires_confirmation: true };

function Demo({ value, id, start }: { value: ModelTrials; id: string; start: string[] }) {
  const [picked, setPicked] = useState(start);
  return (
    <ModelTrialsSection
      id={id}
      trials={value}
      picked={picked}
      onPick={setPicked}
      estimate={{ data: PRICE, isFetching: false, isError: false, error: null }}
      launching={false}
      onLaunch={() => undefined}
      saving={false}
      onNight={() => undefined}
      srcOf={srcOf}
    />
  );
}

/** « Quel modèle filme le mieux ? » (M9-07): nothing tried yet, trials under way, then compared. */
export function ModelTrialsDemo() {
  return (
    <div className="max-w-5xl space-y-10">
      <Demo value={FIRST} id="trials-first" start={["muse"]} />
      <Demo value={RUNNING} id="trials-running" start={["muse"]} />
      <Demo value={COMPARED} id="trials-compared" start={["new"]} />
    </div>
  );
}
