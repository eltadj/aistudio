/** S17 Costs (docs/plan.md 17.5; ST-12): what the ledger rests on, in words. */
import type { components } from "@studio/ts-types/api";
import { type Model, modelLabel } from "./lab";

export type CostReport = components["schemas"]["CostReportOut"];
export type CostTotals = components["schemas"]["CostTotalsOut"];
export type CostGroup = components["schemas"]["CostGroupOut"];
export type GenerationCost = components["schemas"]["GenerationCostOut"];
export type Repricing = components["schemas"]["RepricingOut"];
export type PriceCheck = components["schemas"]["PriceCheckOut"];
export type PriceRate = components["schemas"]["PriceRateOut"];

/** What a settled amount rests on. */
export const BASIS_LABEL: Record<string, string> = {
  estimate: "Selon nos tarifs",
  provider: "Montant du fournisseur",
  fake: "Test, gratuit",
  repricing: "Tarif corrigé",
  reconciliation: "Rapproché avec la facturation",
};

export const BASIS_HINT: Record<string, string> = {
  estimate:
    "Réglé au montant estimé d’après nos tarifs : le fournisseur n’a pas donné son chiffre. Le rapprochement avec sa facturation le confirme ou le corrige.",
  provider: "Le fournisseur a indiqué le coût exact de l’appel.",
  fake: "Modèle de test : aucun appel payant.",
  repricing: "Correction écrite parce que le tarif appliqué à l’époque était faux.",
  reconciliation: "Correction écrite d’après la facturation du fournisseur.",
};

export const RATE_KIND_LABEL: Record<PriceRate["kind"], string> = {
  list: "Tarif publié",
  promotion: "Promotion",
  unconfirmed: "Tarif non confirmé",
};

export const BILLED_PER_LABEL: Record<PriceRate["billed_per"], string> = {
  second: "par seconde",
  minute: "par minute",
  image: "par image",
  "1k_chars": "par 1 000 caractères",
  token: "au token",
};

export const PRICE_CHECK_LABEL: Record<PriceCheck["status"], string> = {
  match: "Identique",
  differs: "Différent",
  missing: "Absent chez fal",
  usage: "Facturé à l’usage",
};

export const GROUPINGS = [
  { id: "model", label: "Modèle" },
  { id: "entity", label: "Personnage ou lieu" },
  { id: "exploration", label: "Exploration" },
  { id: "episode", label: "Épisode" },
  { id: "day", label: "Jour" },
] as const;
export type Grouping = (typeof GROUPINGS)[number]["id"];

export function groupingOf(value: string | null): Grouping {
  return GROUPINGS.find((g) => g.id === value)?.id ?? "model";
}

export const PERIODS = [7, 30, 90] as const;
export function periodOf(value: string | null): (typeof PERIODS)[number] {
  const days = Number(value);
  return PERIODS.find((p) => p === days) ?? 30;
}

export function groupsOf(report: CostReport, grouping: Grouping): CostGroup[] {
  const map: Record<Grouping, CostGroup[]> = {
    model: report.by_model,
    entity: report.by_entity,
    exploration: report.by_exploration,
    episode: report.by_episode,
    day: report.by_day,
  };
  return map[grouping];
}

/** A back end by the name the composer gives its model; its id when it left the catalogue. */
export function backendName(id: string, models: readonly Model[]): string {
  const model = models.find((m) => m.backend_id === id);
  return model ? modelLabel(model) : id;
}

/** What the calls outside a generation cost together, how many there were (ST-24), and for what:
 * Claude is billed under the names of its models, the rest are services that read a media. */
export function otherCalls(report: Pick<CostReport, "other_calls">): {
  usd: number;
  calls: number;
  claude: number;
  services: number;
} {
  const sum = { usd: 0, calls: 0, claude: 0, services: 0 };
  for (const { key, totals } of report.other_calls) {
    sum.usd += totals.spent_usd;
    sum.calls += totals.generations;
    sum[key.startsWith("claude-") ? "claude" : "services"] += totals.spent_usd;
  }
  return sum;
}

/** Corrections in a group, all bases together. */
export function correctionsUsd(totals: CostTotals): number {
  return Object.values(totals.adjusted).reduce((sum, usd) => sum + usd, 0);
}

/** Settled amounts that rest on our own rules, not on a figure of the provider. */
export function unconfirmedUsd(totals: CostTotals): number {
  return totals.settled.estimate ?? 0;
}

/** "−0,48 $" / "+0,02 $": a correction is signed. */
export function signedUsd(usd: number, format: (n: number) => string): string {
  if (usd === 0) return format(0);
  return `${usd < 0 ? "−" : "+"}${format(Math.abs(usd))}`;
}

/** The total a list of corrections would write. */
export function repricingDelta(items: Repricing[]): number {
  return items.reduce((sum, item) => sum + item.delta_usd, 0);
}

/** "Ma 21 déc." style label of an ISO day key. */
export function dayLabel(iso: string): string {
  const date = new Date(`${iso}T12:00:00Z`);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("fr-FR", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(date);
}
