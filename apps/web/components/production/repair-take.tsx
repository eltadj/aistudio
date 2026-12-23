"use client";

import { Wrench } from "lucide-react";
import { type ReactNode, useId, useMemo, useState } from "react";
import { PaidButton } from "@/components/lab/paid-button";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { Line, Take } from "@/lib/episode";
import { useRepairTake, useRepairs } from "@/lib/episode-queries";
import { type RepairOption, repairWay, wayKey } from "@/lib/quality";
import { cn } from "@/lib/utils";

/** The ways to repair a clip, the advised one ticked, each with what it leaves alone. */
export function RepairWays({
  options,
  lines,
  chosen,
  onChoose,
}: {
  options: readonly RepairOption[];
  lines: readonly Line[];
  chosen: string;
  onChoose: (key: string) => void;
}) {
  const name = useId();
  return (
    <fieldset className="flex flex-col gap-1">
      <legend className="mb-2 text-sm font-medium">Comment réparer ce clip ?</legend>
      {options.map((option) => {
        const key = wayKey(option);
        const way = repairWay(option, lines);
        return (
          <label
            key={key}
            data-testid="repair-way"
            data-operator={option.operator}
            className={cn(
              "flex cursor-pointer items-start gap-2.5 rounded-chip p-2.5 hover:bg-raised",
              key === chosen && "bg-raised",
            )}
          >
            <input
              type="radio"
              name={name}
              value={key}
              checked={key === chosen}
              onChange={() => onChoose(key)}
              className="mt-1 accent-[var(--color-accent)]"
            />
            <span className="flex min-w-0 flex-1 flex-col gap-0.5 text-sm">
              <span className="font-medium">
                {way.title}
                {option.recommended && (
                  <span className="ml-2 text-xs font-medium text-approved">Conseillé</span>
                )}
              </span>
              <span className="text-xs text-ink-muted">{way.what}</span>
            </span>
            <CostChip usd={option.estimated_usd} state="estimate" />
          </label>
        );
      })}
    </fieldset>
  );
}

/** The ways to repair a take with their price, and the launch of one: another take is made,
 * this one stays as it is. */
export function RepairForm({
  episodeId,
  takeId,
  defects,
  lines,
  precise = true,
  onLaunched,
}: {
  episodeId: string;
  takeId: string;
  /** Only these; by default the open ones that count. */
  defects?: string[];
  lines: readonly Line[];
  /** Asks for the person's words; a note has said them already. */
  precise?: boolean;
  onLaunched: () => void;
}) {
  const id = useId();
  const [picked, setPicked] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const repairs = useRepairs(episodeId, takeId, defects);
  const launch = useRepairTake();
  const options = useMemo(() => repairs.data?.options ?? [], [repairs.data]);
  const chosen =
    options.find((o) => wayKey(o) === picked) ??
    options.find((o) => o.recommended) ??
    options[0] ??
    null;
  const above = repairs.data?.confirm_above_usd ?? 0;
  if (repairs.isPending)
    return (
      <p role="status" className="text-sm text-ink-muted">
        Le prix de chaque réparation se calcule…
      </p>
    );
  if (repairs.isError)
    return (
      <p role="alert" className="text-sm text-danger">
        {repairs.error.message}
      </p>
    );
  if (chosen === null)
    return (
      <p className="text-sm text-ink-muted">
        Rien à réparer séparément : refaites le clip, ou gardez-le.
      </p>
    );
  return (
    <div className="flex flex-col gap-3">
      <RepairWays options={options} lines={lines} chosen={wayKey(chosen)} onChoose={setPicked} />
      {precise && (
        <>
          <label htmlFor={id} className="text-sm font-medium">
            Une précision ?{" "}
            <span className="font-normal text-ink-muted">(facultatif, avec vos mots)</span>
          </label>
          <textarea
            id={id}
            rows={2}
            maxLength={2000}
            value={note}
            placeholder="Mira tient son parapluie de la main droite."
            onChange={(event) => setNote(event.target.value)}
            className="-mt-1 w-full rounded-chip border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
          />
        </>
      )}
      <p className="text-xs text-ink-muted">
        Une nouvelle prise est créée et vérifiée. Celle-ci ne change pas.
      </p>
      <PaidButton
        label="Lancer la réparation"
        testId="repair"
        estimate={{
          data: {
            estimated_usd: chosen.estimated_usd,
            blocking: null,
            requires_confirmation: chosen.estimated_usd > above,
          },
          isFetching: false,
          isError: false,
          error: null,
        }}
        pending={launch.isPending}
        onLaunch={(usd) =>
          void launch.mutateAsync({ takeId, option: chosen, defects, note: note.trim(), usd }).then(
            onLaunched,
            () => undefined, // shown below
          )
        }
      />
      {launch.isError && (
        <p role="alert" className="text-xs text-danger">
          {launch.error.message}
        </p>
      )}
    </div>
  );
}

/** « Réparer » a take, over its button. */
export function RepairTake({
  episodeId,
  take,
  lines,
  open: opened,
  onOpenChange,
  onLaunched,
  trigger,
}: {
  episodeId: string;
  take: Take;
  lines: readonly Line[];
  /** Opened from outside too: a key of « À valider ». */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  onLaunched?: () => void;
  trigger?: ReactNode;
}) {
  const [own, setOwn] = useState(false);
  const open = opened ?? own;
  const setOpen = onOpenChange ?? setOwn;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        {trigger ?? (
          <Button variant="outline" data-testid="repair-open">
            <Wrench aria-hidden="true" />
            Réparer
          </Button>
        )}
      </PopoverTrigger>
      <PopoverContent
        side="top"
        align="start"
        aria-label="Réparer ce clip"
        className="max-h-[70vh] w-[26rem] max-w-[92vw] overflow-y-auto"
      >
        <RepairForm
          episodeId={episodeId}
          takeId={take.id}
          lines={lines}
          onLaunched={() => {
            setOpen(false);
            onLaunched?.();
          }}
        />
      </PopoverContent>
    </Popover>
  );
}
