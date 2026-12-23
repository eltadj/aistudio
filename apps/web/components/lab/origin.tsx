"use client";

import { Check, ChevronRight, Copy } from "lucide-react";
import type { PromptDoc } from "@studio/ts-types/ir";
import { type ReactNode, useState } from "react";
import { PromptView } from "@/components/prompt/prompt-view";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { shortHash } from "@/lib/lab";
import type { GenerationDetailData as GenerationDetail } from "@/lib/lab-queries";
import { formatDuration } from "@/lib/media";
import { REF_ROLE_LABELS } from "@/lib/refs";
import { OutputLineage } from "./lineage-graph";

function Fold({
  title,
  children,
  testId,
  open,
}: {
  title: ReactNode;
  children: ReactNode;
  testId?: string;
  open?: boolean;
}) {
  return (
    <details className="group border-t border-line py-2" data-testid={testId} open={open}>
      <summary className="cursor-pointer list-none text-xs font-medium text-ink select-none marker:hidden">
        <span className="mr-1 inline-block text-ink-muted transition-transform group-open:rotate-90">
          ▸
        </span>
        {title}
      </summary>
      <div className="pt-2 text-xs text-ink-muted">{children}</div>
    </details>
  );
}

export function CopyHash({
  value,
  label,
  testId,
}: {
  value: string;
  label: string;
  testId?: string;
}) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="flex items-center gap-1">
      <code
        className="rounded bg-raised px-1 font-mono text-[0.6875rem] text-ink"
        title={value}
        data-testid={testId}
        data-value={value}
      >
        {shortHash(value, 12)}
      </code>
      <Button
        variant="ghost"
        size="icon-xs"
        aria-label={`Copier ${label}`}
        title={copied ? "Copié" : `Copier ${label}`}
        onClick={() =>
          void navigator.clipboard?.writeText(value).then(
            () => setCopied(true),
            () => setCopied(false),
          )
        }
      >
        {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
      </Button>
    </span>
  );
}

/** « Origine et suites » (L2-05): read when it opens, so choosing images stays quick. */
export function LineageFold({ outputId }: { outputId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details
      data-testid="lineage"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
      className="group/lineage rounded-card bg-panel"
    >
      <summary className="flex h-9 cursor-pointer list-none items-center gap-2 px-3 text-sm text-ink-muted select-none marker:hidden hover:text-ink">
        <ChevronRight
          aria-hidden="true"
          className="size-4 transition-transform group-open/lineage:rotate-90"
        />
        Origine et suites
      </summary>
      <div className="px-3 pb-3">
        {open && <OutputLineage key={outputId} outputId={outputId} />}
      </div>
    </details>
  );
}

/** What made it: the prompt sent, the references, the parameters, the exact request. */
export function Origin({
  detail,
  asset,
  references = true,
}: {
  detail: GenerationDetail;
  /** Its references as a list; not where they are shown already. */
  references?: boolean;
  /** What it made: the zone changed is drawn at its ratio. */
  asset: { width?: number | null; height?: number | null };
}) {
  return (
    <div className="flex flex-col">
      <Fold title="Prompt envoyé" testId="inspector-prompt">
        {detail.prompt_doc && (
          <PromptView prompt={detail.prompt_doc as PromptDoc} className="mb-2 text-xs" />
        )}
        <p className="font-mono text-[0.6875rem] whitespace-pre-wrap text-ink">{detail.prompt}</p>
      </Fold>
      {references && (
        <Fold title={`Références (${detail.spec.references.length})`} testId="inspector-references">
          <ol className="flex flex-col gap-1">
            {detail.spec.references.map((r, i) => (
              <li
                key={r.item.asset_id}
                className="flex items-center gap-2"
                data-asset-id={r.item.asset_id}
                data-sha256={r.item.sha256}
              >
                <span className="w-12 shrink-0 tabular-nums">@Image{i + 1}</span>
                <Thumb
                  src={assetContentUrl(r.item.asset_id)}
                  alt=""
                  seed={r.item.asset_id}
                  className="size-6"
                />
                <span className="truncate text-ink">{r.item.label}</span>
                <span>{REF_ROLE_LABELS[r.item.role]}</span>
                <span>{r.source === "auto" ? "auto" : "manuel"}</span>
                <code className="ml-auto font-mono text-[0.6875rem]">
                  {shortHash(r.item.sha256)}
                </code>
              </li>
            ))}
          </ol>
        </Fold>
      )}
      <Fold title="Paramètres" testId="inspector-params">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
          <dt>Opération</dt>
          <dd className="text-ink">{detail.spec.operator}</dd>
          <dt>Images</dt>
          <dd className="text-ink tabular-nums">{detail.spec.n_outputs}</dd>
          {Object.entries(detail.spec.params).map(([name, value]) => (
            <div key={name} className="contents">
              <dt>{name}</dt>
              <dd className="text-ink">{String(value)}</dd>
            </div>
          ))}
          {detail.spec.planner_version && (
            <>
              <dt>Planificateur</dt>
              <dd className="text-ink">{detail.spec.planner_version}</dd>
            </>
          )}
        </dl>
      </Fold>
      <Fold title="Requête exacte" testId="inspector-request">
        {detail.request ? (
          <pre
            className="max-h-72 overflow-auto rounded bg-raised p-2 font-mono text-[0.6875rem] break-all whitespace-pre-wrap text-ink"
            data-testid="inspector-request-body"
            tabIndex={0}
            aria-label="Requête envoyée au fournisseur"
          >
            {JSON.stringify(detail.request, null, 2)}
          </pre>
        ) : (
          <p>Pas encore écrite : elle l’est juste avant l’envoi au fournisseur.</p>
        )}
      </Fold>
      <div className="flex items-center justify-between gap-2 border-t border-line py-2 text-xs">
        <span className="text-ink-muted">Hash de la requête</span>
        {detail.request_hash ? (
          <CopyHash
            value={detail.request_hash}
            label="le hash de la requête"
            testId="inspector-request-hash"
          />
        ) : (
          <span className="text-ink-muted">—</span>
        )}
      </div>
      {detail.region && (
        <span
          className="flex items-center gap-2 border-t border-line py-2 text-xs text-ink-muted"
          data-testid="edited-zone"
        >
          {detail.region.mask_asset_id && (
            <Thumb
              src={assetContentUrl(detail.region.mask_asset_id)}
              alt="Zone modifiée, en blanc"
              seed={detail.region.mask_asset_id}
              ratio={`${asset.width ?? 1} / ${asset.height ?? 1}`}
              className="h-12 w-auto"
            />
          )}
          Zone modifiée{detail.region.mask_asset_id ? " (en blanc)" : ""}
          {detail.region.t_end_ms != null &&
            ` · de ${formatDuration(detail.region.t_start_ms ?? 0)} à ${formatDuration(detail.region.t_end_ms)}`}
        </span>
      )}
    </div>
  );
}
