"use client";

import {
  Check,
  CirclePause,
  Hand,
  LoaderCircle,
  Minus,
  Pause,
  PencilLine,
  Play,
} from "lucide-react";
import { Fragment, type ReactNode, useId, useState } from "react";
import { useNextSlot } from "@/components/lab/journey/next-slot";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  type AutopilotRun,
  type AutopilotStepKey,
  STEP_LABELS,
  STEP_VIEWS,
  currentStep,
  isConducting,
  largerBudget,
  parseBudget,
  stopWay,
  usedShare,
  waitingFor,
} from "@/lib/autopilot";
import { formatUsd } from "@/lib/format";
import { cn } from "@/lib/utils";

const FIELD =
  "rounded-chip border border-line bg-raised px-2 text-sm text-ink focus-visible:border-line-strong";

/** « Modifier la consigne » : what the next images take into account. */
export function AmendButton({
  current = "",
  pending,
  onAmend,
  compact = false,
}: {
  current?: string;
  pending: boolean;
  onAmend: (instruction: string) => void;
  /** An icon alone, in a job card. */
  compact?: boolean;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(current);
  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        if (next) setText(current);
        setOpen(next);
      }}
    >
      <PopoverTrigger asChild>
        {compact ? (
          <Button variant="ghost" size="icon" aria-label="Modifier la consigne">
            <PencilLine aria-hidden="true" />
          </Button>
        ) : (
          <Button variant="outline" data-testid="autopilot-amend">
            <PencilLine aria-hidden="true" />
            Modifier la consigne
          </Button>
        )}
      </PopoverTrigger>
      <PopoverContent side="top" className="w-80">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            onAmend(text.trim());
            setOpen(false);
          }}
          className="flex flex-col gap-2"
        >
          <label htmlFor={id} className="text-sm font-medium">
            Pour les prochaines images
          </label>
          <textarea
            id={id}
            rows={3}
            maxLength={1000}
            className={cn(FIELD, "w-full py-1.5")}
            placeholder="Une casquette rouge, un fond plus clair…"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <p className="text-xs text-ink-muted">Celle en cours se termine sans changement.</p>
          <Button type="submit" size="sm" disabled={!text.trim() || pending} className="self-end">
            Appliquer
          </Button>
        </form>
      </PopoverContent>
    </Popover>
  );
}

function StepMark({ status }: { status: AutopilotRun["steps"][number]["status"] | "paused" }) {
  const shape = "flex size-5 shrink-0 items-center justify-center rounded-full";
  switch (status) {
    case "done":
      return (
        <span className={cn(shape, "bg-approved-soft text-approved")}>
          <Check aria-hidden="true" className="size-3.5" />
        </span>
      );
    case "running":
      return (
        <span className={cn(shape, "bg-claude-soft text-claude-ink")}>
          <LoaderCircle aria-hidden="true" className="size-3.5 motion-safe:animate-spin" />
        </span>
      );
    case "paused":
      return (
        <span className={cn(shape, "bg-claude-soft text-claude-ink")}>
          <CirclePause aria-hidden="true" className="size-3.5" />
        </span>
      );
    case "skipped":
      return (
        <span className={cn(shape, "text-ink-muted")}>
          <Minus aria-hidden="true" className="size-3.5" />
        </span>
      );
    case "planned":
      return <span className={cn(shape, "ring-1 ring-line-strong ring-inset")} />;
  }
}

const STATUS_WORDS = {
  done: "faite",
  running: "en cours",
  paused: "en pause",
  skipped: "passée",
  planned: "prévue",
} as const;

/** The frieze: what is done, under way and planned, with its cost. A step opens its images. */
function Frieze({ run, onStep }: { run: AutopilotRun; onStep: (step: number) => void }) {
  const at = isConducting(run) ? currentStep(run) : null;
  return (
    <ol className="flex flex-wrap items-center gap-x-1 gap-y-1" data-testid="autopilot-frieze">
      {run.steps.map((step, i) => {
        const status =
          step.key === at
            ? run.status === "paused"
              ? "paused"
              : "running"
            : step.status === "running"
              ? "planned" // stopped in the middle of it
              : step.status;
        return (
          <Fragment key={step.key}>
            {i > 0 && <li aria-hidden="true" className="h-px w-4 shrink-0 bg-line-strong" />}
            <li>
              <button
                type="button"
                data-step={step.key}
                data-state={status}
                title={step.note || undefined}
                onClick={() => onStep(STEP_VIEWS[step.key])}
                className="flex h-9 items-center gap-2 rounded-chip px-1.5 text-sm hover:bg-raised"
              >
                <StepMark status={status} />
                <span className={cn(status === "planned" && "text-ink-muted")}>
                  {STEP_LABELS[step.key]}
                  <span className="sr-only"> {STATUS_WORDS[status]}</span>
                </span>
                {step.cost_usd > 0 ? (
                  <CostChip state="settled" usd={step.cost_usd} />
                ) : status === "planned" || status === "running" ? (
                  <CostChip state="estimate" usd={step.estimated_usd} />
                ) : null}
              </button>
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}

function Spent({ run }: { run: AutopilotRun }) {
  const share = usedShare(run);
  return (
    <div className="w-40 shrink-0" data-testid="autopilot-spent">
      <p className="text-xs text-ink-muted tabular-nums">
        {formatUsd(run.budget.spent_usd)} sur {formatUsd(run.budget.cap_usd)}
      </p>
      <div
        role="progressbar"
        aria-label="Budget utilisé"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(share * 100)}
        className="mt-1 h-1.5 overflow-hidden rounded-full bg-raised"
      >
        <div
          className={cn("h-full rounded-full", share >= 0.8 ? "bg-cost" : "bg-claude")}
          style={{ width: `${share * 100}%` }}
        />
      </div>
    </div>
  );
}

export interface ContinueWith {
  budget_usd?: number;
  max_steps?: number;
  instruction?: string;
}

/** What a stop asks for, then the way on. */
function StopActions({
  run,
  view,
  pending,
  onLook,
  onContinue,
  onTakeBack,
}: {
  run: AutopilotRun;
  /** The step on screen: no button to go where one already is. */
  view: number;
  pending: boolean;
  onLook: (step: number) => void;
  onContinue: (body: ContinueWith) => void;
  onTakeBack: () => void;
}) {
  const id = useId();
  const stop = run.stop!;
  const way = stopWay(stop.reason, stop.step);
  const [budgetText, setBudgetText] = useState(() => String(largerBudget(run)).replace(".", ","));
  const [actions, setActions] = useState(run.envelope.max_steps! + 10);
  const [words, setWords] = useState(run.instruction);
  const budget = parseBudget(budgetText);
  const waiting = waitingFor(run);
  const done = stop.reason === "canon";
  const blocked =
    waiting !== null ||
    (way.asks === "budget" && (budget === null || budget <= run.budget.cap_usd)) ||
    (way.asks === "actions" && actions <= run.actions);

  const body = (): ContinueWith =>
    way.asks === "budget"
      ? { budget_usd: budget! }
      : way.asks === "actions"
        ? { max_steps: actions }
        : way.asks === "instruction"
          ? { instruction: words }
          : {};
  return (
    <div className="flex flex-wrap items-center gap-3">
      {way.asks === "budget" && (
        <label htmlFor={id} className="flex items-center gap-2 text-sm">
          Nouveau budget
          <input
            id={id}
            inputMode="decimal"
            className={cn(FIELD, "h-9 w-20 text-right tabular-nums")}
            value={budgetText}
            onChange={(e) => setBudgetText(e.target.value)}
          />
          $
        </label>
      )}
      {way.asks === "actions" && (
        <label htmlFor={id} className="flex items-center gap-2 text-sm">
          Actions autorisées
          <input
            id={id}
            type="number"
            min={run.actions + 1}
            max={200}
            className={cn(FIELD, "h-9 w-20 text-right tabular-nums")}
            value={actions}
            onChange={(e) => setActions(Number(e.target.value))}
          />
        </label>
      )}
      {way.asks === "instruction" && (
        <label htmlFor={id} className="flex items-center gap-2 text-sm">
          Consigne
          <input
            id={id}
            maxLength={1000}
            placeholder="Facultatif : ce qui doit changer"
            className={cn(FIELD, "h-9 w-72")}
            value={words}
            onChange={(e) => setWords(e.target.value)}
          />
        </label>
      )}
      {!done && (
        <Button variant="ghost" data-testid="autopilot-take-back" onClick={onTakeBack}>
          <Hand aria-hidden="true" />
          Reprendre la main
        </Button>
      )}
      {way.look && view !== way.look.step && (
        <Button
          variant={run.ready && !done ? "outline" : undefined}
          data-testid="autopilot-look"
          onClick={() => onLook(way.look!.step)}
        >
          {way.look.label}
        </Button>
      )}
      <Button
        variant={done || blocked ? "outline" : undefined}
        data-testid="autopilot-continue"
        title={waiting ?? undefined}
        disabled={pending || (!done && blocked)}
        onClick={() => (done ? onTakeBack() : onContinue(body()))}
      >
        {pending ? "Un instant…" : way.go}
      </Button>
    </div>
  );
}

/**
 * The Autopilot at the foot of its journey (docs/plan.md 17.10; L2-09). While it works: the
 * frieze, what it spent, « Mettre en pause », « Modifier la consigne », « Reprendre la main ».
 * Once stopped: why, and what to do, on the journey's own screens; what a step launches keeps
 * its place in this bar (`NextSlot`), which stands for the journey's.
 */
export function RunBar({
  run,
  view,
  pending,
  error,
  onStep,
  onPause,
  onAmend,
  onContinue,
  onTakeBack,
  children,
}: {
  run: AutopilotRun;
  view: number;
  pending: boolean;
  error: string | null;
  onStep: (step: number) => void;
  onPause: (paused: boolean) => void;
  onAmend: (instruction: string) => void;
  onContinue: (body: ContinueWith) => void;
  onTakeBack: () => void;
  children?: ReactNode;
}) {
  const slot = useNextSlot();
  const conducting = isConducting(run);
  const at = currentStep(run);
  const paused = run.status === "paused";
  return (
    <section
      aria-label="Autopilot"
      data-testid="autopilot-bar"
      data-status={run.status}
      data-reason={run.stop?.reason}
      className={cn(
        "shrink-0 border-t bg-panel px-6 py-3",
        run.status === "stopped" ? "border-cost/60" : "border-claude/40",
      )}
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="min-w-64 flex-1" aria-live="polite">
          <p className="text-sm font-semibold" data-testid="autopilot-says">
            {run.stop
              ? run.stop.title
              : paused
                ? "L’Autopilot est en pause : rien de nouveau ne part."
                : at
                  ? working(at)
                  : "L’Autopilot termine."}
          </p>
          <p className="text-sm text-ink-muted">
            {run.stop
              ? run.ready && run.status === "stopped"
                ? "C’est fait : l’Autopilot peut continuer."
                : run.stop.detail
              : run.instruction
                ? `Consigne : ${run.instruction}`
                : "Il s’arrêtera dès qu’il aura besoin de vous."}
          </p>
          {error && (
            <p role="alert" className="text-sm text-danger">
              {error}
            </p>
          )}
        </div>
        {conducting ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              data-testid="autopilot-pause"
              disabled={pending}
              onClick={() => onPause(!paused)}
            >
              {paused ? <Play aria-hidden="true" /> : <Pause aria-hidden="true" />}
              {paused ? "Reprendre" : "Mettre en pause"}
            </Button>
            <AmendButton current={run.instruction} pending={pending} onAmend={onAmend} />
            <Button
              variant="outline"
              data-testid="autopilot-take-back"
              disabled={pending}
              onClick={onTakeBack}
            >
              <Hand aria-hidden="true" />
              Reprendre la main
            </Button>
          </div>
        ) : (
          run.stop && (
            <StopActions
              // Another stop starts from its own numbers.
              key={`${run.id}:${run.stop.at}`}
              run={run}
              view={view}
              pending={pending}
              onLook={onStep}
              onContinue={onContinue}
              onTakeBack={onTakeBack}
            />
          )
        )}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-6 gap-y-2">
        <Frieze run={run} onStep={onStep} />
        <Spent run={run} />
        {!conducting && (
          <div className="ml-auto flex items-center gap-3">
            {children}
            {/* What the step on screen still offers (launch, redo), as in the journey's bar. */}
            <div
              ref={slot?.setNode}
              data-testid="next-slot"
              className="flex items-center empty:hidden"
            />
          </div>
        )}
      </div>
    </section>
  );
}

function working(step: AutopilotStepKey): string {
  switch (step) {
    case "profile":
      return "L’Autopilot écrit la fiche.";
    case "concepts":
      return "L’Autopilot crée des concepts, puis choisit le plus fidèle.";
    case "sheet":
      return "L’Autopilot fait la planche, une image après l’autre.";
    case "voices":
      return "L’Autopilot propose des voix.";
  }
}
