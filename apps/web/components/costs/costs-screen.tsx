"use client";

import {
  ArrowLeftRight,
  BadgeCheck,
  CircleAlert,
  Film,
  Image as ImageIcon,
  Mic,
  RefreshCw,
  Scale,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError } from "@/lib/browser-api";
import {
  useApplyCorrections,
  useCostCorrections,
  useCostReport,
  usePriceCheck,
  useReconcile,
} from "@/lib/cost-queries";
import {
  BASIS_HINT,
  BASIS_LABEL,
  type CostReport,
  type CostRow,
  type CostTotals,
  GROUPINGS,
  type GenerationCost,
  PERIODS,
  PRICE_CHECK_LABEL,
  correctionsUsd,
  groupingOf,
  modelName,
  periodOf,
  repricingDelta,
  rowsOf,
  signedUsd,
} from "@/lib/costs";
import { episodeHref } from "@/lib/episode";
import { formatUsd } from "@/lib/format";
import { useUniverses } from "@/lib/queries";
import { toast } from "@/lib/toast";
import { replaceUrl } from "@/lib/url";
import { cn } from "@/lib/utils";
import { DayChart } from "./day-chart";

const MEDIA_ICON = { video: Film, image: ImageIcon, voice: Mic, audio: Mic } as const;

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "L’action a échoué.";
}

/** S17 Costs: the ledger per day, space and object (M7-05); prices and corrections (ST-12). */
export function CostsScreen() {
  const pathname = usePathname();
  const params = useSearchParams();
  const { universe, universeId } = useFrame();
  const universeName = useUniverses().data?.find((u) => u.slug === universe)?.name;
  const [now] = useState(() => Date.now());
  // Before the first universe there is nothing to narrow to.
  const allUniverses = params.get("scope") === "all" || !universe;
  const days = periodOf(params.get("days"));
  const grouping = groupingOf(params.get("by"));
  const report = useCostReport(allUniverses ? null : universeId, days);

  const setParam = (name: string, value: string | null) => {
    const next = new URLSearchParams(params.toString());
    if (value === null) next.delete(name);
    else next.set(name, value);
    const query = next.toString();
    replaceUrl(query ? `${pathname}?${query}` : pathname);
  };

  return (
    <div className="mx-auto max-w-6xl space-y-8 p-8" data-testid="costs-screen">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Coûts</h1>
          <p className="mt-1 text-sm text-ink-muted">
            {allUniverses ? "Tous les univers" : (universeName ?? "Cet univers")} · tout ce qui a
            été payé, Claude compris, et sur quoi repose chaque montant.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {universe && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setParam("scope", allUniverses ? null : "all")}
            >
              {allUniverses ? "Cet univers seulement" : "Tous les univers"}
            </Button>
          )}
          <div role="group" aria-label="Période" className="flex rounded-chip border border-line">
            {PERIODS.map((p) => (
              <button
                key={p}
                type="button"
                aria-pressed={p === days}
                onClick={() => setParam("days", p === 30 ? null : String(p))}
                className={cn(
                  "h-7 px-2.5 text-xs tabular-nums first:rounded-l-chip last:rounded-r-chip",
                  p === days ? "bg-overlay text-ink" : "text-ink-muted hover:text-ink",
                )}
              >
                {p} j
              </button>
            ))}
          </div>
        </div>
      </header>

      {report.isError && (
        <p role="alert" className="text-sm text-danger">
          Le rapport des coûts est indisponible : {errorText(report.error)}
        </p>
      )}
      {report.data ? (
        <>
          <CostKpis report={report.data} />
          {report.data.unassigned && (
            <Unassigned
              totals={report.data.unassigned}
              onShowAll={() => setParam("scope", "all")}
            />
          )}
          <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_20rem]">
            <div className="min-w-0 space-y-8">
              {report.data.by_day.some((d) => d.totals.spent_usd !== 0) && (
                <section aria-labelledby="costs-days" className="space-y-3">
                  <h2 id="costs-days" className="text-sm font-medium">
                    Jour par jour
                  </h2>
                  <DayChart report={report.data} now={now} />
                </section>
              )}
              <section aria-labelledby="costs-breakdown" className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h2 id="costs-breakdown" className="text-sm font-medium">
                    Répartition
                  </h2>
                  <Tabs
                    value={grouping}
                    onValueChange={(next) => setParam("by", next === "model" ? null : next)}
                  >
                    <TabsList>
                      {GROUPINGS.map((g) => (
                        <TabsTrigger key={g.id} value={g.id}>
                          {g.label}
                        </TabsTrigger>
                      ))}
                    </TabsList>
                  </Tabs>
                </div>
                <CostTable rows={rowsOf(report.data, grouping)} totals={report.data.totals} />
              </section>
              <section aria-labelledby="costs-generations" className="space-y-3">
                <h2 id="costs-generations" className="text-sm font-medium">
                  Générations récentes
                </h2>
                <CostGenerationList
                  items={report.data.generations}
                  modelOf={(id) =>
                    modelName(id, report.data.by_model.find((m) => m.key === id)?.label)
                  }
                />
              </section>
            </div>
            <aside className="space-y-4">
              <PriceCheckCard />
              <CorrectionsCard />
              <ReconcileCard days={days} />
            </aside>
          </div>
        </>
      ) : (
        !report.isError && (
          <div aria-busy="true" className="h-32 rounded-card border border-line bg-panel">
            <span className="sr-only">Chargement des coûts</span>
          </div>
        )
      )}
    </div>
  );
}

export function CostKpis({ report }: { report: Pick<CostReport, "totals" | "by_space"> }) {
  const { totals } = report;
  const space = (id: string) => report.by_space.find((s) => s.key === id)?.totals;
  const calls = (t: CostTotals | undefined) =>
    t?.calls ? `${t.calls} appel${t.calls > 1 ? "s" : ""}` : "Aucun appel";
  const studio = space("system");
  const tiles = [
    {
      id: "spent",
      label: "Dépensé",
      value: formatUsd(totals.spent_usd),
      hint: `Estimé ${formatUsd(totals.estimated_usd)} au lancement ; ${formatUsd(totals.provider_usd)} confirmés par le fournisseur`,
    },
    {
      id: "lab",
      label: "Creative Lab",
      value: formatUsd(space("lab")?.spent_usd ?? 0),
      hint: calls(space("lab")),
    },
    {
      id: "production",
      label: "Production",
      value: formatUsd(space("episode")?.spent_usd ?? 0),
      hint: calls(space("episode")),
    },
    ...(studio?.spent_usd
      ? [
          {
            id: "studio",
            label: "Studio",
            value: formatUsd(studio.spent_usd),
            hint: calls(studio),
          },
        ]
      : []),
    {
      id: "reserved",
      label: "Réservé en ce moment",
      value: formatUsd(totals.reserved_usd),
      hint: "Appels pas encore réglés",
    },
    {
      id: "corrections",
      label: "Corrections",
      value: signedUsd(correctionsUsd(totals), formatUsd),
      hint: "Déjà comptées dans le dépensé",
    },
  ];
  return (
    <dl
      className={cn(
        "grid grid-cols-2 gap-3",
        tiles.length > 5 ? "lg:grid-cols-6" : "lg:grid-cols-5",
      )}
    >
      {tiles.map((t) => (
        <div
          key={t.id}
          data-testid={`cost-kpi-${t.id}`}
          className="rounded-card border border-line bg-panel p-4"
        >
          <dt className="text-xs text-ink-muted">{t.label}</dt>
          <dd className="mt-1 text-xl font-semibold tabular-nums">{t.value}</dd>
          <dd className="mt-1 text-xs text-ink-muted">{t.hint}</dd>
        </div>
      ))}
    </dl>
  );
}

/** What this universe's figures leave out, said beside them. */
export function Unassigned({ totals, onShowAll }: { totals: CostTotals; onShowAll: () => void }) {
  if (totals.calls === 0 && totals.reserved_usd === 0) return null;
  return (
    <p className="text-sm text-ink-muted" data-testid="cost-unassigned">
      S’y ajoutent {formatUsd(totals.spent_usd)} qui ne sont rattachés à aucun univers : l’aide de
      Claude dans le Lab, surtout.{" "}
      <button
        type="button"
        onClick={onShowAll}
        className="text-ink underline underline-offset-4 hover:no-underline"
      >
        Tout compter
      </button>
    </p>
  );
}

const AMOUNTS: { label: string; of: (t: CostTotals) => string; strong?: boolean }[] = [
  { label: "Appels", of: (t) => String(t.calls) },
  { label: "Estimé", of: (t) => formatUsd(t.estimated_usd) },
  { label: "Dépensé", of: (t) => formatUsd(t.spent_usd), strong: true },
  { label: "Confirmé", of: (t) => formatUsd(t.provider_usd) },
  { label: "Corrections", of: (t) => signedUsd(correctionsUsd(t), formatUsd) },
];

/** The breakdown: its lines add up to the last one, which is the total of the page. */
export function CostTable({ rows, totals }: { rows: CostRow[]; totals: CostTotals }) {
  if (rows.length === 0) {
    return <p className="text-sm text-ink-muted">Rien n’a été payé sur cette période.</p>;
  }
  const amounts = (t: CostTotals) =>
    AMOUNTS.map((a) => (
      <td
        key={a.label}
        className={cn("px-3 py-2 text-right tabular-nums", !a.strong && "text-ink-muted")}
      >
        {a.of(t)}
      </td>
    ));
  return (
    <div className="overflow-x-auto rounded-card border border-line">
      <table className="w-full text-sm" data-testid="cost-groups">
        <thead className="bg-panel text-xs text-ink-muted">
          <tr>
            <th scope="col" className="px-3 py-2 text-left font-normal">
              Objet
            </th>
            {AMOUNTS.map((a) => (
              <th key={a.label} scope="col" className="px-3 py-2 text-right font-normal">
                {a.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.key || "none"}
              data-testid="cost-group"
              data-key={row.key}
              className="border-t border-line"
            >
              <th scope="row" className="px-3 py-2 text-left font-normal">
                {row.href ? (
                  <Link href={row.href} className="underline-offset-4 hover:underline">
                    {row.name}
                  </Link>
                ) : (
                  row.name
                )}
              </th>
              {amounts(row.totals)}
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t border-line-strong font-medium" data-testid="cost-total">
            <th scope="row" className="px-3 py-2 text-left font-medium">
              Total
            </th>
            {amounts(totals)}
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

export function BasisBadge({ basis }: { basis: string }) {
  const confirmed = basis === "provider" || basis === "reconciliation";
  return (
    <span
      title={BASIS_HINT[basis]}
      data-basis={basis}
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-chip border px-1.5 text-xs",
        confirmed ? "border-approved/40 text-approved" : "border-line text-ink-muted",
      )}
    >
      {confirmed && <BadgeCheck aria-hidden="true" className="size-3" />}
      {BASIS_LABEL[basis] ?? basis}
    </span>
  );
}

export function CostGenerationList({
  items,
  modelOf = (id) => id,
}: {
  items: GenerationCost[];
  modelOf?: (backendId: string) => string;
}) {
  if (items.length === 0) {
    return <p className="text-sm text-ink-muted">Aucune génération sur cette période.</p>;
  }
  return (
    <ul className="divide-y divide-line rounded-card border border-line" data-testid="cost-rows">
      {items.map((g) => {
        const Icon = MEDIA_ICON[g.media as keyof typeof MEDIA_ICON] ?? ImageIcon;
        return (
          <li
            key={g.generation_id}
            data-testid="cost-row"
            data-generation-id={g.generation_id}
            className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm"
          >
            <Icon aria-hidden="true" className="size-4 text-ink-muted" />
            <span className="min-w-0 flex-1 truncate">
              {g.episode_id ? (
                <Link
                  href={episodeHref(g.episode_id)}
                  className="underline-offset-4 hover:underline"
                >
                  Épisode {g.episode_number}
                </Link>
              ) : (
                (g.entity_name ?? g.exploration_title ?? "Sans exploration")
              )}
              <span className="text-ink-muted"> · {modelOf(g.backend_id)}</span>
            </span>
            <time className="text-xs text-ink-muted tabular-nums" dateTime={g.created_at}>
              {new Date(g.created_at).toLocaleString("fr-FR", {
                day: "numeric",
                month: "short",
                hour: "2-digit",
                minute: "2-digit",
              })}
            </time>
            <CostChip usd={g.estimated_usd} state="estimate" />
            {g.settled_usd != null && g.settled_basis ? (
              <>
                <CostChip usd={g.cost_usd} state="settled" />
                <BasisBadge basis={g.settled_basis} />
              </>
            ) : (
              <span className="text-xs text-ink-muted">
                {g.status === "failed" || g.status === "cancelled" ? "Rien de réglé" : "En cours"}
              </span>
            )}
            {g.adjustments.map((a) => (
              <span
                key={a.basis}
                title={BASIS_HINT[a.basis]}
                className="w-full pl-7 text-xs text-ink-muted"
                data-testid="cost-adjustment"
              >
                {signedUsd(a.usd, formatUsd)} — {a.note}
              </span>
            ))}
          </li>
        );
      })}
    </ul>
  );
}

function Card({
  title,
  icon: Icon,
  children,
  testId,
}: {
  title: string;
  icon: typeof Scale;
  children: React.ReactNode;
  testId: string;
}) {
  return (
    <section
      data-testid={testId}
      className="space-y-3 rounded-card border border-line bg-panel p-4"
    >
      <h2 className="flex items-center gap-2 text-sm font-medium">
        <Icon aria-hidden="true" className="size-4 text-ink-muted" />
        {title}
      </h2>
      {children}
    </section>
  );
}

function PriceCheckCard() {
  const check = usePriceCheck();
  return (
    <Card title="Tarifs" icon={Scale} testId="price-check">
      <p className="text-xs text-ink-muted">
        Les estimations suivent les tarifs enregistrés dans le studio (datés, promotions comprises).
        Comparez-les avec les prix que fal publie aujourd’hui : la vérification est gratuite.
      </p>
      <Button variant="outline" size="sm" disabled={check.isPending} onClick={() => check.mutate()}>
        <RefreshCw aria-hidden="true" className={cn(check.isPending && "animate-spin")} />
        Vérifier auprès de fal
      </Button>
      {check.isError && (
        <p role="alert" className="text-xs text-danger">
          {errorText(check.error)}
        </p>
      )}
      {check.data && (
        <ul className="space-y-1.5 text-xs" data-testid="price-check-results">
          {check.data.map((c) => (
            <li key={c.backend_id} data-status={c.status} className="flex justify-between gap-2">
              <span className="truncate">{c.endpoint_id}</span>
              <span
                className={cn(
                  "shrink-0 tabular-nums",
                  c.status === "differs" ? "text-danger" : "text-ink-muted",
                )}
              >
                {c.our_usd != null && `${formatUsd(c.our_usd)} · `}
                {PRICE_CHECK_LABEL[c.status]}
                {c.status === "differs" && c.fal_usd != null && ` (fal ${formatUsd(c.fal_usd)})`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function CorrectionsCard() {
  const preview = useCostCorrections();
  const apply = useApplyCorrections();
  const items = preview.data ?? [];
  const delta = repricingDelta(items);
  return (
    <Card title="Corriger l’historique" icon={ArrowLeftRight} testId="cost-corrections">
      {preview.isPending ? (
        <p className="text-xs text-ink-muted">Recherche des règlements à corriger…</p>
      ) : items.length === 0 ? (
        <p className="text-xs text-ink-muted" data-testid="cost-corrections-none">
          Aucun règlement fait à un tarif faux : rien à corriger.
        </p>
      ) : (
        <>
          <p className="text-xs" data-testid="cost-corrections-summary">
            {items.length} règlement{items.length > 1 ? "s" : ""} fait
            {items.length > 1 ? "s" : ""} à un ancien tarif : correction de{" "}
            <strong className="tabular-nums">{signedUsd(delta, formatUsd)}</strong>. Chaque
            correction est une ligne datée et motivée ; les règlements restent tels quels.
          </p>
          <ul className="max-h-40 space-y-1 overflow-y-auto text-xs text-ink-muted">
            {items.slice(0, 20).map((r) => (
              <li key={r.settlement_id} className="flex justify-between gap-2 tabular-nums">
                <span className="truncate">{r.provider}</span>
                <span>
                  {formatUsd(r.settled_usd)} → {formatUsd(r.correct_usd)}
                </span>
              </li>
            ))}
          </ul>
          <Button
            size="sm"
            disabled={apply.isPending}
            onClick={() =>
              apply.mutate(undefined, {
                onSuccess: (done) =>
                  toast(
                    `${done.length} correction${done.length > 1 ? "s" : ""} écrite${done.length > 1 ? "s" : ""} au registre`,
                  ),
                onError: (error) => toast(errorText(error), "info"),
              })
            }
          >
            Écrire les corrections
          </Button>
        </>
      )}
    </Card>
  );
}

function ReconcileCard({ days }: { days: number }) {
  const reconcile = useReconcile();
  const result = reconcile.data;
  return (
    <Card title="Rapprocher avec la facturation fal" icon={BadgeCheck} testId="cost-reconcile">
      <p className="text-xs text-ink-muted">
        Compare les {days} derniers jours avec les évènements de facturation de fal et corrige les
        écarts. La clé fal doit avoir la permission billing:usage:read.
      </p>
      <Button
        variant="outline"
        size="sm"
        disabled={reconcile.isPending}
        onClick={() => reconcile.mutate(days)}
      >
        Rapprocher
      </Button>
      {reconcile.isError && (
        <p role="alert" className="flex gap-1.5 text-xs text-danger">
          <CircleAlert aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
          {errorText(reconcile.error)}
        </p>
      )}
      {result && (
        <p className="text-xs" data-testid="cost-reconcile-result">
          {result.matched} appel{result.matched > 1 ? "s" : ""} retrouvé
          {result.matched > 1 ? "s" : ""} chez fal, {result.adjusted} corrigé
          {result.adjusted > 1 ? "s" : ""} ({signedUsd(result.adjusted_usd, formatUsd)}).
          {result.without_event > 0 &&
            ` ${result.without_event} pas encore dans la facturation de fal.`}
        </p>
      )}
    </Card>
  );
}
