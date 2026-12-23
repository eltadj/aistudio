"use client";

/** Frozen fixtures for S17 Costs (ST-12, M7-05): a period day by day, what it was spent on, and
 * every basis a settled amount can rest on. The lines add up, as the ledger's do. */
import {
  BasisBadge,
  CostGenerationList,
  CostKpis,
  CostTable,
  Unassigned,
} from "@/components/costs/costs-screen";
import { DayChart } from "@/components/costs/day-chart";
import { type CostReport, type CostTotals, type GenerationCost, rowsOf } from "@/lib/costs";

const NOW = Date.parse("2026-12-21T15:00:00Z");

const totals = (calls: number, spent: number, over: Partial<CostTotals> = {}): CostTotals => ({
  calls,
  estimated_usd: spent * 1.1,
  reserved_usd: 0,
  settled: { estimate: spent },
  adjusted: {},
  provider_usd: 0,
  spent_usd: spent,
  ...over,
});

const day = (date: string, calls: number, lab: number, episode: number) => ({
  day: date,
  totals: totals(calls, lab + episode),
  spaces: { ...(lab ? { lab } : {}), ...(episode ? { episode } : {}) },
});

const NOWHERE = { universe: null, slug: null, number: null };
const MOON = { ...NOWHERE, universe: "moon-laundromat" };
const EPISODE = "e0000000-0000-4000-8000-000000000014";
const LAB = "5d1c2b3a-0000-4000-8000-000000000001";

const REPORT: CostReport = {
  since: "2026-11-21T15:00:00Z",
  timezone: "UTC",
  totals: totals(74, 11.2, {
    estimated_usd: 12.6,
    reserved_usd: 0.48,
    settled: { estimate: 9.1, provider: 2.56 },
    adjusted: { repricing: -0.48, reconciliation: 0.02 },
    provider_usd: 2.58,
  }),
  by_day: [
    day("2026-12-21", 22, 0.62, 4.1),
    day("2026-12-20", 19, 0.4, 2.35),
    day("2026-12-18", 9, 1.13, 0),
    day("2026-12-17", 11, 1.74, 0),
    day("2026-12-09", 8, 0.7, 0),
    day("2026-12-02", 5, 0.16, 0),
  ],
  by_space: [
    { key: "episode", label: null, ...NOWHERE, totals: totals(35, 6.45, { provider_usd: 1.2 }) },
    { key: "lab", label: null, ...NOWHERE, totals: totals(39, 4.75, { provider_usd: 1.38 }) },
  ],
  by_model: [],
  by_episode: [
    {
      key: EPISODE,
      label: "La lettre",
      ...MOON,
      number: 14,
      totals: totals(35, 6.45, { provider_usd: 1.2 }),
    },
    {
      key: "",
      label: null,
      ...NOWHERE,
      totals: totals(39, 4.75, {
        adjusted: { repricing: -0.48, reconciliation: 0.02 },
        provider_usd: 1.38,
      }),
    },
  ],
  by_exploration: [],
  by_entity: [],
  unassigned: totals(12, 0.31),
  generations: [],
};

const BASE: Pick<
  GenerationCost,
  | "entity_id"
  | "episode_id"
  | "episode_number"
  | "exploration_id"
  | "operator"
  | "provider_request_id"
  | "status"
  | "adjustments"
> = {
  entity_id: null,
  episode_id: null,
  episode_number: null,
  exploration_id: LAB,
  operator: "generate",
  provider_request_id: null,
  status: "succeeded",
  adjustments: [],
};

const ROWS: GenerationCost[] = [
  {
    ...BASE,
    generation_id: "7a000000-0000-4000-8000-000000000001",
    backend_id: "fal.muse-video-2",
    media: "video",
    entity_name: "Mira",
    exploration_title: "Mira sur le toit",
    created_at: "2026-12-20T09:15:00Z",
    estimated_usd: 0.96,
    settled_usd: 0.96,
    settled_basis: "estimate",
    cost_usd: 0.48,
    adjustments: [
      {
        basis: "repricing",
        usd: -0.48,
        note: "Tarif corrigé (ST-12) : 0,96 $ réglés au lieu de 0,48 $ (6 secondes à 0,08 $ ; source : https://fal.ai/models/meta/muse-video-2, vérifié le 2026-12-21).",
      },
    ],
  },
  {
    ...BASE,
    generation_id: "7a000000-0000-4000-8000-000000000002",
    backend_id: "fal.nano-banana-3",
    media: "image",
    entity_name: "Mira",
    exploration_title: "Mira sur le toit",
    created_at: "2026-12-20T10:02:00Z",
    estimated_usd: 0.0517,
    settled_usd: 0.0413,
    settled_basis: "provider",
    cost_usd: 0.0413,
    provider_request_id: "req-demo-1",
  },
  {
    ...BASE,
    generation_id: "7a000000-0000-4000-8000-000000000003",
    backend_id: "fake.image",
    media: "image",
    entity_name: null,
    exploration_title: "Essais de lumière",
    created_at: "2026-12-20T11:30:00Z",
    estimated_usd: 0,
    settled_usd: 0,
    settled_basis: "fake",
    cost_usd: 0,
  },
  {
    ...BASE,
    generation_id: "7a000000-0000-4000-8000-000000000004",
    backend_id: "fal.muse-video-2",
    media: "video",
    entity_name: null,
    exploration_id: null,
    exploration_title: null,
    episode_id: EPISODE,
    episode_number: 14,
    created_at: "2026-12-20T12:45:00Z",
    status: "running",
    estimated_usd: 0.48,
    settled_usd: null,
    settled_basis: null,
    cost_usd: 0,
  },
];

export function CostDemo() {
  return (
    <div className="max-w-4xl space-y-6">
      <CostKpis report={REPORT} />
      <Unassigned totals={REPORT.unassigned!} onShowAll={() => undefined} />
      <DayChart report={REPORT} now={NOW} />
      <CostTable rows={rowsOf(REPORT, "episode")} totals={REPORT.totals} />
      <div className="flex flex-wrap items-center gap-2">
        {["estimate", "provider", "fake", "repricing", "reconciliation"].map((b) => (
          <BasisBadge key={b} basis={b} />
        ))}
      </div>
      <CostGenerationList items={ROWS} />
    </div>
  );
}
