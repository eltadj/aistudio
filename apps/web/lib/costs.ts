/** S17 Costs (docs/plan.md 17.5; ST-12, M7-05): what the ledger says and rests on, in words. */
import type { components } from "@studio/ts-types/api";
import { episodeHref } from "./episode";

export type CostReport = components["schemas"]["CostReportOut"];
export type CostTotals = components["schemas"]["CostTotalsOut"];
export type CostGroup = components["schemas"]["CostGroupOut"];
export type CostDay = components["schemas"]["CostDayOut"];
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

/** Where money is spent, in the order of their colours: a space keeps its own, always. */
export const SPACES = [
  { id: "lab", label: "Creative Lab" },
  { id: "episode", label: "Production" },
  { id: "system", label: "Studio" },
  { id: "distribution", label: "Diffusion" },
] as const;
export type Space = (typeof SPACES)[number]["id"];

export const GROUPINGS = [
  { id: "space", label: "Espace" },
  { id: "model", label: "Modèle" },
  { id: "episode", label: "Épisode" },
  { id: "exploration", label: "Exploration" },
  { id: "entity", label: "Personnage ou lieu" },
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

/** A line of the breakdown: what it is about, and where to open it. */
export interface CostRow {
  key: string;
  name: string;
  href: string | null;
  totals: CostTotals;
}

/** What belongs to no object of the grouping is a line too: the lines add up to the total. */
const NONE: Record<"entity" | "exploration" | "episode", string> = {
  entity: "Aucun en particulier",
  exploration: "Hors exploration",
  episode: "Hors épisode",
};

export function rowsOf(report: CostReport, grouping: Grouping): CostRow[] {
  if (grouping === "day") {
    return report.by_day.map((d) => ({
      key: d.day,
      name: dayLabel(d.day),
      href: null,
      totals: d.totals,
    }));
  }
  const groups: Record<Exclude<Grouping, "day">, CostGroup[]> = {
    space: report.by_space,
    model: report.by_model,
    episode: report.by_episode,
    exploration: report.by_exploration,
    entity: report.by_entity,
  };
  return groups[grouping].map((g) => ({
    key: g.key,
    name: nameOf(g, grouping),
    href: hrefOf(g, grouping),
    totals: g.totals,
  }));
}

function nameOf(g: CostGroup, grouping: Exclude<Grouping, "day">): string {
  if (grouping === "space") return SPACES.find((s) => s.id === g.key)?.label ?? g.key;
  if (grouping === "model") return modelName(g.key, g.label);
  if (!g.key) return NONE[grouping];
  if (grouping === "episode") {
    return g.label ? `Épisode ${g.number} · ${g.label}` : `Épisode ${g.number}`;
  }
  return g.label ?? "Sans titre";
}

function hrefOf(g: CostGroup, grouping: Grouping): string | null {
  if (!g.key || !g.universe) return null;
  if (grouping === "episode") return episodeHref(g.key);
  if (grouping === "exploration") return `/u/${g.universe}/lab/${g.key}`;
  if (grouping === "entity" && g.slug) return `/u/${g.universe}/library/${g.slug}`;
  return null;
}

/** The studio's name of a model; Claude's from its id ("claude-x-5-5": « Claude X 5.5 »). */
export function modelName(id: string, label?: string | null): string {
  if (label) return label;
  const claude = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/.exec(id);
  if (!claude) return id;
  const [, family, major, minor] = claude;
  return `Claude ${family![0]!.toUpperCase()}${family!.slice(1)} ${major}${minor ? `.${minor}` : ""}`;
}

// ------------------------------------------------------------------ day by day
/** What a day cost in each space, a day without a call included. */
export interface DayBar {
  day: string;
  usd: number;
  spaces: { id: Space; label: string; usd: number }[];
}

const DAY_MS = 86_400_000;

/** The date at `timezone`, as the report writes its days ("2026-12-21"). */
export function dayAt(ms: number, timezone: string): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: timezone }).format(ms);
}

/** Every day of the period, the oldest first. */
export function dayBars(
  report: Pick<CostReport, "since" | "timezone" | "by_day">,
  now: number,
): DayBar[] {
  const found = new Map(report.by_day.map((d) => [d.day, d]));
  const last = Date.parse(`${dayAt(now, report.timezone)}T12:00:00Z`);
  const first = Date.parse(`${dayAt(Date.parse(report.since), report.timezone)}T12:00:00Z`);
  const bars: DayBar[] = [];
  for (let at = first; at <= last; at += DAY_MS) {
    const day = new Date(at).toISOString().slice(0, 10);
    const known = found.get(day);
    bars.push({
      day,
      usd: known?.totals.spent_usd ?? 0,
      spaces: SPACES.map((s) => ({ ...s, usd: known?.spaces[s.id] ?? 0 })),
    });
  }
  return bars;
}

/** The first round amount (1, 2 or 5 times a power of ten) that holds every bar. */
export function topOf(bars: readonly DayBar[]): number {
  const most = Math.max(
    0,
    ...bars.map((b) => b.spaces.reduce((sum, s) => sum + Math.max(0, s.usd), 0)),
  );
  if (most === 0) return 1;
  const power = 10 ** Math.floor(Math.log10(most));
  const step = [1, 2, 5, 10].find((n) => most <= n * power * (1 + 1e-9)) ?? 10;
  return Number((step * power).toPrecision(1));
}

/** « lundi 21 décembre : 1,20 $, Creative Lab 0,80 $, Production 0,40 $ ». */
export function barText(bar: DayBar, format: (n: number) => string): string {
  const parts = bar.spaces.filter((s) => s.usd !== 0).map((s) => `${s.label} ${format(s.usd)}`);
  return `${dayLabel(bar.day)} : ${bar.usd === 0 ? "rien" : [format(bar.usd), ...parts].join(", ")}`;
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
