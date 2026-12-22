"use client";

import { Sparkles } from "lucide-react";
import { type ReactNode, useState } from "react";
import { LaunchButton } from "@/components/lab/launch-button";
import { ASPECT_LABELS, type IdentityComparison, VERDICT_LABELS, differing } from "@/lib/capsule";
import {
  type CompareIdentityBody,
  useAssistEstimate,
  useCompareIdentity,
} from "@/lib/journey-queries";
import { cn } from "@/lib/utils";

const VERDICT_STYLES = {
  same: "border-approved/40 bg-approved-soft text-approved",
  differs: "border-danger/40 bg-danger-soft text-danger",
  unclear: "border-line-strong bg-raised text-ink-muted",
} as const;

/**
 * Claude's reading of one image against the approved references (ST-17): face, silhouette,
 * hair, clothes and style, each the same, different or not visible, with what it sees. No
 * score: the panel says so, and the decision stays with the person looking at the images.
 */
export function IdentityAnalysisView({
  result,
  launch,
  error,
}: {
  result: IdentityComparison | null;
  /** « Analyser avec Claude », its estimate first. */
  launch: ReactNode;
  error: string | null;
}) {
  const differs = result ? differing(result) : [];
  return (
    <section
      aria-label="Analyse de l’identité par Claude"
      data-testid="identity-analysis"
      data-state={result ? "done" : "ready"}
      data-differs={result ? differs.length : undefined}
      className="flex flex-col gap-2 rounded-chip border border-line bg-raised p-3"
    >
      <header className="flex flex-wrap items-center gap-2">
        <h4 className="mr-auto flex items-center gap-1.5 text-xs font-medium">
          <Sparkles aria-hidden="true" className="size-3.5 text-ink-muted" />
          Analyse par Claude
        </h4>
        {!result && launch}
      </header>
      {result ? (
        <>
          <ul className="flex flex-col gap-1.5">
            {result.aspects.map((a) => (
              <li
                key={a.aspect}
                data-testid="identity-aspect"
                data-aspect={a.aspect}
                data-verdict={a.verdict}
                className="flex items-start gap-2 text-xs"
              >
                <span className="w-20 shrink-0 pt-0.5 text-ink-muted">
                  {ASPECT_LABELS[a.aspect]}
                </span>
                <span
                  className={cn(
                    "shrink-0 rounded-chip border px-1.5 py-0.5 text-[0.6875rem] font-medium",
                    VERDICT_STYLES[a.verdict],
                  )}
                >
                  {VERDICT_LABELS[a.verdict]}
                </span>
                <span className="min-w-0 pt-0.5 text-ink">{a.note}</span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-ink" data-testid="identity-summary">
            {result.summary}
          </p>
          <p className="text-[0.6875rem] text-ink-muted" data-testid="identity-analysis-basis">
            Comparée à {result.references.length} référence
            {result.references.length > 1 ? "s" : ""} approuvée
            {result.references.length > 1 ? "s" : ""}, l’officielle d’abord. Claude décrit ce qu’il
            voit, sans note ni score : la décision vous revient.
          </p>
        </>
      ) : (
        <p className="text-[0.6875rem] text-ink-muted">
          Claude regarde l’image à côté des références approuvées et dit, pour le visage, la
          silhouette, les cheveux, les vêtements et le style, ce qui est identique ou diffère. Il ne
          donne pas de score.
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </section>
  );
}

/** The analysis of one reference, estimated before it is launched (paid, Lab budget). */
export function IdentityAnalysis({
  entityId,
  assetId,
  disabledReason,
}: {
  entityId: string;
  assetId: string;
  /** Why it cannot run (no approved reference to compare with); null when ready. */
  disabledReason: string | null;
}) {
  const body: CompareIdentityBody = {
    action: "compare_identity",
    entity_id: entityId,
    asset_id: assetId,
    mode: "copilot",
  };
  const estimate = useAssistEstimate(disabledReason ? null : body);
  const compare = useCompareIdentity();
  const [confirming, setConfirming] = useState(false);
  const send = (usd: number | null) =>
    compare.mutate({ ...body, confirm_usd: usd }, { onSettled: () => setConfirming(false) });
  return (
    <IdentityAnalysisView
      result={compare.data ?? null}
      error={compare.isError ? `L’analyse a échoué : ${compare.error.message}` : null}
      launch={
        <LaunchButton
          label="Analyser avec Claude"
          testId="analyse-identity"
          estimate={estimate.data}
          estimating={estimate.isFetching}
          disabledReason={disabledReason ?? (estimate.isError ? estimate.error.message : null)}
          launching={compare.isPending}
          confirming={confirming}
          onRequest={() =>
            estimate.data?.requires_confirmation ? setConfirming(true) : send(null)
          }
          onConfirm={(usd) => send(usd)}
          onCancel={() => setConfirming(false)}
        />
      }
    />
  );
}
