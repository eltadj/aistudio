"use client";

import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/browser-api";
import { formatAgo } from "@/lib/format";
import {
  type Faces,
  type Learning,
  type ReferenceChoice,
  choiceText,
  countedShare,
  facesText,
  percent,
  tilesOf,
} from "@/lib/learning";
import { useLearnNow, useLearning } from "@/lib/learning-queries";
import { toast } from "@/lib/toast";
import { useNow } from "@/lib/use-now";
import { ConfidenceChart, ConfidenceTable } from "./confidence-chart";
import { ModelTrialsPanel } from "./model-trials";

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Le studio ne répond pas.";
}

/** S18 « Qualité » (ADR 0019): what the checks of the studio are worth, held against the
 * decisions of a person, and what it learned from them. */
export function QualityScreen() {
  const learning = useLearning();
  const learn = useLearnNow();
  const now = useNow();
  return (
    <div className="mx-auto max-w-6xl space-y-8 p-8" data-testid="quality-screen">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Qualité</h1>
          <p className="mt-1 max-w-2xl text-sm text-ink-muted">
            Ce que valent les vérifications du studio, comparées à vos décisions. Il en tire les
            leçons chaque nuit, dans tous les univers.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          disabled={learn.isPending}
          onClick={() =>
            learn.mutate(undefined, {
              onSuccess: () => toast("Le studio a relu vos décisions."),
            })
          }
          data-testid="learn-now"
        >
          <RefreshCw aria-hidden="true" className={learn.isPending ? "animate-spin" : undefined} />
          {learn.isPending ? "Relecture…" : "Relire mes décisions maintenant"}
        </Button>
      </header>
      {learn.isError && (
        <p role="alert" className="text-sm text-danger">
          Vos décisions n’ont pas pu être relues : {errorText(learn.error)}
        </p>
      )}
      {learning.isError && (
        <p role="alert" className="text-sm text-danger">
          Ces mesures sont indisponibles : {errorText(learning.error)}
        </p>
      )}
      {learning.data ? (
        <>
          <QualityTiles learning={learning.data} />
          <ConfidenceSection learning={learning.data} now={now} />
          <FacesSection faces={learning.data.faces} />
          <ReferencesSection choice={learning.data.references} />
          <ModelTrialsPanel />
        </>
      ) : (
        !learning.isError && (
          <div aria-busy="true" className="h-32 rounded-card border border-line bg-panel">
            <span className="sr-only">Chargement des mesures</span>
          </div>
        )
      )}
    </div>
  );
}

export function QualityTiles({ learning }: { learning: Learning }) {
  return (
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {tilesOf(learning).map((t) => (
        <div
          key={t.id}
          data-testid={`quality-${t.id}`}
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

export function ConfidenceSection({
  learning,
  now,
  id = "quality",
}: {
  learning: Learning;
  now: number;
  id?: string;
}) {
  const { calibration } = learning;
  return (
    <section aria-labelledby={`${id}-confidence`} className="space-y-4">
      <div>
        <h2 id={`${id}-confidence`} className="text-sm font-medium">
          Quand le studio se dit sûr d’un clip, l’est-il ?
        </h2>
        <p className="mt-1 max-w-2xl text-sm text-ink-muted">
          En pilote automatique, il garde seul un clip dont il est sûr à{" "}
          {percent(learning.accept_at)} ou plus.
          {calibration &&
            ` Dernière lecture de vos décisions ${formatAgo(calibration.learned_at, now)}.`}
        </p>
      </div>
      {calibration ? (
        <div className="space-y-4 rounded-card border border-line bg-panel p-5">
          <ConfidenceChart calibration={calibration} />
          <ConfidenceTable calibration={calibration} />
        </div>
      ) : (
        <p
          className="rounded-card border border-dashed border-line-strong p-5 text-sm text-ink-muted"
          data-testid="confidence-waiting"
        >
          Gardez ou refusez des clips dans « Production » : à partir de {learning.needed} décisions,
          le studio compare sa confiance à vos choix et la corrige. Vous en êtes à{" "}
          {learning.decisions}.
        </p>
      )}
    </section>
  );
}

/** Who is who in a clip: what the studio learned of the faces of each universe (M9-04). */
export function FacesSection({ faces, id = "quality" }: { faces: Faces; id?: string }) {
  return (
    <section aria-labelledby={`${id}-faces`} className="space-y-4" data-testid="faces">
      <div>
        <h2 id={`${id}-faces`} className="text-sm font-medium">
          Reconnaît-il vos personnages ?
        </h2>
        <p className="mt-1 max-w-2xl text-sm text-ink-muted">
          {faces.measured
            ? "Il suit chaque silhouette dans les clips et la compare aux références officielles. Les clips que vous gardez lui apprennent, univers par univers, ce qui distingue vos personnages."
            : "Le service qui suit chaque silhouette n’est pas branché : Claude compare lui-même les images des clips aux références officielles. Rien n’est à faire pour continuer."}
        </p>
      </div>
      {faces.universes.length > 0 && (
        <ul className="grid gap-3 lg:grid-cols-2">
          {faces.universes.map((u) => (
            <li
              key={u.slug}
              data-testid="faces-universe"
              className="space-y-3 rounded-card border border-line bg-panel p-4"
            >
              <h3 className="text-sm font-medium">{u.name}</h3>
              <p className="text-sm text-ink-muted">{facesText(u, faces.needed)}</p>
              <ul className="flex flex-wrap gap-2 text-xs">
                {u.people.map((p) => (
                  <li key={p.name} className="rounded-chip border border-line px-2 py-1">
                    {p.name}{" "}
                    <span className="text-ink-muted tabular-nums">
                      {p.figures} image{p.figures > 1 ? "s" : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Which images go with a clip: the rules, or what the studio tried beside them (M9-06). */
export function ReferencesSection({
  choice,
  id = "quality",
}: {
  choice: ReferenceChoice;
  id?: string;
}) {
  const tried = choice.learned.clips > 0;
  return (
    <section
      aria-labelledby={`${id}-references`}
      className="space-y-4"
      data-testid="references"
      data-stage={choice.stage}
    >
      <div>
        <h2 id={`${id}-references`} className="text-sm font-medium">
          Choisit-il mieux les images de référence ?
        </h2>
        <p className="mt-1 max-w-2xl text-sm text-ink-muted">{choiceText(choice)}</p>
        <p className="mt-1 max-w-2xl text-sm text-ink-muted">
          Un clip qui part de l’image validée de son plan n’emporte pas d’autre image : cet essai ne
          concerne que les autres clips.
        </p>
      </div>
      {tried && (
        <div className="overflow-x-auto rounded-card border border-line bg-panel">
          <table className="w-full text-sm">
            <caption className="sr-only">Clips bons du premier coup, par choix d’images</caption>
            <thead className="text-left text-xs text-ink-muted">
              <tr className="border-b border-line">
                <th scope="col" className="px-4 py-2 font-normal">
                  Choix des images
                </th>
                <th scope="col" className="px-4 py-2 text-right font-normal">
                  Bons du premier coup
                </th>
              </tr>
            </thead>
            <tbody>
              {choice.ways.map((way) => (
                <tr key={way.label ?? "rules"} className="border-b border-line last:border-0">
                  <th scope="row" className="px-4 py-2 text-left font-normal">
                    {way.label ?? "Ses règles"}
                  </th>
                  <td className="px-4 py-2 text-right tabular-nums">{countedShare(way.share)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
