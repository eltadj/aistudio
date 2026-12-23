"use client";

/** Frozen fixtures for the S17 cost components (ST-12): every basis a settled amount can rest on. */
import { BasisBadge, CostGenerationList, CostKpis } from "@/components/costs/costs-screen";
import type { CostTotals, GenerationCost } from "@/lib/costs";

const TOTALS: CostTotals = {
  generations: 4,
  estimated_usd: 1.4,
  reserved_usd: 0.48,
  settled: { estimate: 0.96, provider: 0.0413, fake: 0 },
  adjusted: { repricing: -0.48, reconciliation: 0.02 },
  provider_usd: 0.0413,
  spent_usd: 0.5813,
};

const BASE: Pick<
  GenerationCost,
  "entity_id" | "exploration_id" | "operator" | "provider_request_id" | "status" | "adjustments"
> = {
  entity_id: null,
  exploration_id: "5d1c2b3a-0000-4000-8000-000000000001",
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
    exploration_title: "La laverie la nuit",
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
    <div className="max-w-4xl space-y-4">
      <CostKpis totals={TOTALS} other={{ usd: 0.0306, calls: 5, claude: 0.0306, services: 0 }} />
      <div className="flex flex-wrap items-center gap-2">
        {["estimate", "provider", "fake", "repricing", "reconciliation"].map((b) => (
          <BasisBadge key={b} basis={b} />
        ))}
      </div>
      <CostGenerationList items={ROWS} />
    </div>
  );
}
