"use client";

import { ArrowRight } from "lucide-react";
import { useMemo } from "react";
import { ProposalTray, type ProposalItem } from "@/components/capsule/proposal-tray";
import { EntityReferences } from "@/components/capsule/reference-board";
import { Button } from "@/components/ui/button";
import { proposable } from "@/lib/capsule";
import { useCapsuleBoard, usePromoteOutputs } from "@/lib/capsule-queries";
import type { Exploration, Generation } from "@/lib/lab";

/** Every image of the exploration's sheets, with its cell and set (a sheet that made only the
 * missing cells counts too). */
export function sheetOutputs(generations: readonly Generation[]): ProposalItem[] {
  return [...generations]
    .filter((g) => g.sheet)
    .sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id))
    .flatMap((g) =>
      g.outputs.map((output) => ({
        output,
        label: g.sheet!.cells[output.index]?.label ?? `Case ${output.index + 1}`,
        group: g.sheet!.label,
      })),
    );
}

/**
 * Step 10, Références (docs/plan.md 17.7): the sheet images to propose, then the board where
 * each candidate is approved, rejected with a reason or marked as an anchor, one by one at the
 * keyboard.
 */
export function ReferencesStep({
  exploration,
  generations,
  disabled,
  onSheet,
  onContinue,
}: {
  exploration: Exploration;
  generations: readonly Generation[];
  disabled: boolean;
  onSheet: () => void;
  onContinue: () => void;
}) {
  const entityId = exploration.entity_id;
  const board = useCapsuleBoard(entityId);
  const promote = usePromoteOutputs(entityId);
  const tray = useMemo(() => {
    const items = sheetOutputs(generations);
    const open = proposable(
      items.map((i) => i.output),
      board.data ?? [],
    );
    const ids = new Set(open.map((o) => o.id));
    return items.filter((i) => ids.has(i.output.id));
  }, [generations, board.data]);

  if (!entityId) {
    return (
      <p className="rounded-card border border-dashed border-line p-6 text-sm text-ink-muted">
        Cette exploration ne travaille sur aucun personnage.
      </p>
    );
  }
  const sheets = generations.some((g) => g.sheet);
  return (
    <div className="flex flex-col gap-4" data-testid="references-step">
      {tray.length > 0 && board.isSuccess && (
        <ProposalTray
          key={tray.map((i) => i.output.id).join(",")}
          items={tray}
          disabled={disabled}
          busy={promote.isPending}
          error={promote.isError ? `Rien n’est proposé : ${promote.error.message}` : null}
          onPropose={(ids) => promote.mutate(ids)}
        />
      )}
      {!sheets && (
        <div className="flex flex-wrap items-center gap-3 rounded-card border border-dashed border-line p-4 text-sm text-ink-muted">
          Les références viennent de la planche : lancez-la d’abord.
          <Button variant="outline" size="sm" onClick={onSheet}>
            Aller à la planche
          </Button>
        </div>
      )}
      <EntityReferences entityId={entityId} keyboard={!disabled} />
      <div className="flex justify-end">
        <Button variant="outline" onClick={onContinue} data-testid="to-capsule">
          Vérifier la capsule
          <ArrowRight aria-hidden="true" />
        </Button>
      </div>
    </div>
  );
}
