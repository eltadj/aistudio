"use client";

import { type ReactNode, useId, useState } from "react";
import { PaidButton } from "@/components/lab/paid-button";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useStepEstimate } from "@/lib/episode-queries";
import type { LaunchableStep } from "@/lib/episode";
import { useDebounced } from "@/lib/lab-queries";

/**
 * « Demander des changements »: what to change in a sentence, and what doing it again costs.
 * Without a note nothing can be launched, unless `optional`.
 */
export function ChangeRequest({
  episodeId,
  step,
  shots,
  trigger,
  title,
  hint,
  placeholder,
  label,
  testId,
  optional = false,
  small = false,
  initial = "",
  pending,
  error,
  onLaunch,
}: {
  episodeId: string;
  step: LaunchableStep;
  shots?: string[];
  trigger: ReactNode;
  title: string;
  /** What else will be made again. */
  hint?: string;
  placeholder: string;
  /** The words of the button that launches it. */
  label: string;
  testId: string;
  optional?: boolean;
  /** Among the small buttons of a remark. */
  small?: boolean;
  /** Words already there, to keep or to change. */
  initial?: string;
  pending: boolean;
  error: string | null;
  onLaunch: (note: string, usd: number | null, done: () => void) => void;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState(initial);
  const settled = useDebounced(note.trim(), 400);
  const estimate = useStepEstimate(episodeId, open ? { step, shots, note: settled } : null);
  const asked = note.trim();
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size={small ? "sm" : undefined} data-testid={`${testId}-open`}>
          {trigger}
        </Button>
      </PopoverTrigger>
      <PopoverContent side="top" align="end" className="w-96" aria-label={title}>
        <div className="flex flex-col gap-3">
          <label htmlFor={id} className="text-sm font-medium">
            {title}
          </label>
          {hint && <p className="-mt-2 text-xs text-ink-muted">{hint}</p>}
          <textarea
            id={id}
            rows={3}
            maxLength={2000}
            value={note}
            placeholder={placeholder}
            onChange={(event) => setNote(event.target.value)}
            className="w-full rounded-chip border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
          />
          <PaidButton
            label={label}
            testId={testId}
            estimate={estimate}
            blocked={!optional && !asked ? "Dites ce qu’il faut changer" : null}
            pending={pending}
            onLaunch={(usd) =>
              onLaunch(asked, usd, () => {
                setOpen(false);
                setNote(initial);
              })
            }
          />
          {error && (
            <p role="alert" className="text-xs text-danger">
              {error}
            </p>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
