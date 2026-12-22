"use client";

import { QueryClientContext } from "@tanstack/react-query";
import { type ReactNode, useContext, useState } from "react";
import { IdentityAnalysis } from "@/components/capsule/identity-analysis";
import { IdentityGauge } from "@/components/capsule/identity-gauge";
import { LaunchButton } from "@/components/lab/launch-button";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type DiffPart,
  type ReferenceShown,
  promptText,
  referencesDiff,
  settingsDiff,
  wordDiff,
} from "@/lib/compare";
import {
  type IdentityCheck,
  useIdentityCheck,
  useIdentityEstimate,
  useMeasureIdentity,
} from "@/lib/identity-queries";
import type { GenerationSpec, Model } from "@/lib/lab";
import { type GenerationDetailData, useCapabilities, useGeneration } from "@/lib/lab-queries";
import type { MediaItem } from "@/lib/media";
import { cn } from "@/lib/utils";

/** What was asked for one of the two results. */
export interface Recipe {
  spec: Pick<
    GenerationSpec,
    | "prompt"
    | "instruction"
    | "references"
    | "source_asset_id"
    | "backend_id"
    | "params"
    | "n_outputs"
  >;
  prompt_doc: GenerationDetailData["prompt_doc"];
}

const WORDS: Record<DiffPart["side"], string> = {
  both: "",
  a: "rounded-sm bg-danger-soft text-danger line-through decoration-danger/60",
  b: "rounded-sm bg-approved-soft text-approved",
};

/**
 * What changes between two results (L2-04): the words of the prompt, the references and the
 * settings that differ, then how close each is to the character's official references.
 */
export function CompareChangesView({
  a,
  b,
  models,
  loading = false,
  identity = null,
}: {
  a: Recipe | null;
  b: Recipe | null;
  models: readonly Model[];
  loading?: boolean;
  identity?: ReactNode;
}) {
  const known = a && b;
  const words = known
    ? wordDiff(promptText(a.prompt_doc, a.spec), promptText(b.prompt_doc, b.spec))
    : [];
  const changed = words.some((w) => w.side !== "both");
  const references = known ? referencesDiff(a.spec, b.spec) : null;
  const settings = known ? settingsDiff(a.spec, b.spec, models) : [];
  const same =
    known &&
    !changed &&
    settings.length === 0 &&
    references!.onlyA.length + references!.onlyB.length === 0;
  return (
    <aside
      aria-label="Ce qui change"
      data-testid="compare-changes"
      data-state={loading ? "loading" : known ? "ready" : "unknown"}
      className="flex w-80 shrink-0 flex-col gap-5 overflow-y-auto border-l border-line bg-panel p-4 text-xs"
    >
      <h3 className="text-sm font-semibold">Ce qui change de A à B</h3>
      {loading && (
        <p role="status" className="text-ink-muted">
          Lecture des deux demandes…
        </p>
      )}
      {!loading && !known && (
        <p className="text-ink-muted">
          {a || b
            ? `${a ? "B" : "A"} n’a pas été créée ici : sa demande n’est pas connue.`
            : "Ces médias n’ont pas été créés ici : leurs demandes ne sont pas connues."}
        </p>
      )}
      {same && (
        <p data-testid="changes-none">
          Même demande, mêmes références, mêmes réglages : seul le tirage diffère.
        </p>
      )}
      {known && changed && (
        <Block title="Demande">
          <p className="leading-relaxed break-words" data-testid="changes-prompt">
            {words.map((w, i) => (
              <span key={i} data-side={w.side}>
                {w.side === "a" ? (
                  <del className={WORDS.a}>{w.text}</del>
                ) : w.side === "b" ? (
                  <ins className={cn(WORDS.b, "no-underline")}>{w.text}</ins>
                ) : (
                  w.text
                )}{" "}
              </span>
            ))}
          </p>
        </Block>
      )}
      {references && references.onlyA.length + references.onlyB.length > 0 && (
        <Block title="Références">
          <div className="flex flex-col gap-3" data-testid="changes-references">
            <References title="Seulement dans A" side="a" references={references.onlyA} />
            <References title="Seulement dans B" side="b" references={references.onlyB} />
            {references.both > 0 && (
              <p className="text-ink-muted">
                {references.both} référence{references.both > 1 ? "s" : ""} en commun
              </p>
            )}
          </div>
        </Block>
      )}
      {settings.length > 0 && (
        <Block title="Réglages">
          <table className="w-full table-fixed" data-testid="changes-settings">
            <thead>
              <tr className="text-left text-ink-muted">
                <th className="w-1/3 pb-1 font-normal">
                  <span className="sr-only">Réglage</span>
                </th>
                <th className="pb-1 font-semibold text-ink">A</th>
                <th className="pb-1 font-semibold text-ink">B</th>
              </tr>
            </thead>
            <tbody>
              {settings.map((row) => (
                <tr key={row.label} className="border-t border-line align-top">
                  <th scope="row" className="py-1.5 pr-2 text-left font-normal text-ink-muted">
                    {row.label}
                  </th>
                  <td className="py-1.5 pr-2 break-words">{row.a}</td>
                  <td className="py-1.5 break-words">{row.b}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Block>
      )}
      {identity}
    </aside>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h4 className="font-medium text-ink-muted">{title}</h4>
      {children}
    </section>
  );
}

function References({
  title,
  side,
  references,
}: {
  title: string;
  side: "a" | "b";
  references: ReferenceShown[];
}) {
  if (references.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <p className={side === "a" ? "text-danger" : "text-approved"}>{title}</p>
      <ul className="grid grid-cols-3 gap-2">
        {references.map((r) => (
          <li key={r.assetId} data-side={side} data-asset-id={r.assetId} className="min-w-0">
            <Thumb
              src={r.media === "image" ? assetContentUrl(r.assetId) : null}
              alt={r.label}
              seed={r.assetId}
              label={r.media === "image" ? undefined : r.media === "video" ? "Vidéo" : "Son"}
              className="w-full object-cover"
            />
            <span className="line-clamp-2 text-[0.6875rem] text-ink-muted">{r.label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** How close A and B are to the official references: measured, or said not to be (ST-17). */
export function IdentityPair({
  check,
  a,
  b,
  launch,
}: {
  check: IdentityCheck | null;
  a: string;
  b: string;
  /** « Mesurer », its price first; null when nothing is to pay. */
  launch?: ReactNode;
}) {
  if (check && check.model === null) {
    return <IdentityGauge identity={null} threshold={check.threshold} measured={false} />;
  }
  if (check && check.reference === null) {
    return (
      <p className="text-ink-muted">
        Pas encore de référence validée : il n’y a rien à quoi comparer.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3" data-testid="identity-pair">
      {(
        [
          ["A", a],
          ["B", b],
        ] as const
      ).map(([side, id]) => (
        <div key={side} className="flex items-start gap-2" data-side={side.toLowerCase()}>
          <span className="w-3 font-semibold">{side}</span>
          <IdentityGauge
            className="flex-1"
            identity={check?.scores.find((s) => s.asset_id === id)?.identity ?? null}
            threshold={check?.threshold ?? 0}
          />
        </div>
      ))}
      {launch}
    </div>
  );
}

function IdentityBlock({ entityId, a, b }: { entityId: string; a: string; b: string }) {
  const ids = [a, b];
  const [confirming, setConfirming] = useState(false);
  const [side, setSide] = useState<"a" | "b">("b");
  const estimate = useIdentityEstimate(entityId, ids);
  const free = estimate.data?.estimated_usd === 0;
  const check = useIdentityCheck(entityId, ids, free);
  const measure = useMeasureIdentity(entityId, ids);
  const compared = check.data ?? null;
  const send = (usd: number | null) =>
    measure.mutate(usd, { onSettled: () => setConfirming(false) });
  return (
    <Block title="Ressemblance aux références officielles">
      {estimate.isSuccess && (
        <IdentityPair
          check={compared}
          a={a}
          b={b}
          launch={
            !compared && !free ? (
              <LaunchButton
                label="Mesurer la ressemblance"
                testId="measure-identity"
                quiet
                estimate={estimate.data}
                estimating={estimate.isFetching}
                disabledReason={null}
                launching={measure.isPending}
                confirming={confirming}
                onRequest={() =>
                  estimate.data.requires_confirmation ? setConfirming(true) : send(null)
                }
                onConfirm={(usd) => send(usd)}
                onCancel={() => setConfirming(false)}
              />
            ) : null
          }
        />
      )}
      {(estimate.error ?? check.error ?? measure.error) && (
        <p role="alert" className="text-danger">
          {(estimate.error ?? check.error ?? measure.error)!.message}
        </p>
      )}
      {compared && compared.reference !== null && (
        <>
          <div role="group" aria-label="Image à analyser" className="flex gap-1">
            {(["a", "b"] as const).map((s) => (
              <button
                key={s}
                type="button"
                aria-pressed={side === s}
                onClick={() => setSide(s)}
                className="h-7 rounded-chip px-2 text-ink-muted aria-pressed:bg-overlay aria-pressed:font-medium aria-pressed:text-ink"
              >
                Image {s.toUpperCase()}
              </button>
            ))}
          </div>
          <IdentityAnalysis
            key={side}
            entityId={entityId}
            assetId={side === "a" ? a : b}
            disabledReason={null}
          />
        </>
      )}
    </Block>
  );
}

/** Whose likeness is compared: the entity shown, else the one both prompts mention first. */
function subjectOf(
  a: MediaItem,
  b: MediaItem,
  recipes: readonly (Recipe | null | undefined)[],
): string | null {
  const shown = a.entityId ?? b.entityId;
  if (shown) return shown;
  const [x, y] = recipes.map((r) =>
    (r?.prompt_doc?.segments ?? []).flatMap((s) =>
      s.kind === "mention" ? [s.entity.entity_id] : [],
    ),
  );
  return x?.find((id) => y?.includes(id)) ?? null;
}

/** The panel of two items open in the viewer. The component gallery (`/dev/ui`) shows the
 * viewer without a server: nothing is read there. */
export function CompareChanges(props: { a: MediaItem; b: MediaItem }) {
  const connected = useContext(QueryClientContext) !== undefined;
  if (!connected) return <CompareChangesView a={null} b={null} models={[]} />;
  return <ConnectedChanges {...props} />;
}

function ConnectedChanges({ a, b }: { a: MediaItem; b: MediaItem }) {
  const first = useGeneration(a.generationId ?? null);
  const second = useGeneration(b.generationId ?? null);
  const capabilities = useCapabilities();
  // Until its own answer comes, a query shows the previous one: not this item's.
  const x = a.generationId && !first.isPlaceholderData ? (first.data ?? null) : null;
  const y = b.generationId && !second.isPlaceholderData ? (second.data ?? null) : null;
  const waiting =
    (Boolean(a.generationId) && !x && !first.isError) ||
    (Boolean(b.generationId) && !y && !second.isError);
  const subject = subjectOf(a, b, [x, y]);
  const images = a.kind === "image" && b.kind === "image" && a.assetId && b.assetId;
  return (
    <CompareChangesView
      a={x}
      b={y}
      models={capabilities.data ?? []}
      loading={waiting}
      identity={
        images && subject ? (
          <IdentityBlock
            key={`${subject}:${a.assetId}:${b.assetId}`}
            entityId={subject}
            a={a.assetId!}
            b={b.assetId!}
          />
        ) : null
      }
    />
  );
}
