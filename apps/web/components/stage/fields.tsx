"use client";

import { useId, useState } from "react";
import { cn } from "@/lib/utils";

const BOX =
  "h-8 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink disabled:opacity-60";

/** A measure: what is typed counts as soon as it is a value the stage can take. */
export function Measure({
  label,
  value,
  unit = "m",
  min = -100,
  max = 100,
  step = 0.05,
  onChange,
}: {
  label: string;
  value: number;
  unit?: string;
  min?: number;
  max?: number;
  step?: number;
  /** `together`: still the same typing, undone in one go. */
  onChange: (value: number, together: boolean) => void;
}) {
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  const refused = typed !== null && !ok(typed, min, max);
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-xs text-ink-muted">
        {label}
      </label>
      <span className="relative">
        <input
          id={id}
          type="number"
          inputMode="decimal"
          min={min}
          max={max}
          step={step}
          value={typed ?? String(value)}
          aria-invalid={refused || undefined}
          onChange={(event) => {
            const text = event.target.value;
            if (ok(text, min, max)) onChange(Number(text), typed !== null);
            setTyped(text);
          }}
          onBlur={() => setTyped(null)}
          className={cn(BOX, "w-full pr-7 tabular-nums", refused && "border-danger")}
        />
        <span
          aria-hidden="true"
          className="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2 text-xs text-ink-muted"
        >
          {unit}
        </span>
      </span>
    </div>
  );
}

const ok = (text: string, min: number, max: number) => {
  const value = Number(text);
  return text.trim() !== "" && Number.isFinite(value) && value >= min && value <= max;
};

/** A name, taken once it is written: on Enter or when the field is left. */
export function NameField({
  label,
  value,
  taken = [],
  onChange,
}: {
  label: string;
  value: string;
  /** Names somebody else has. */
  taken?: readonly string[];
  onChange: (name: string) => void;
}) {
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  const name = (typed ?? value).trim();
  const twice = taken.some((t) => t.toLowerCase() === name.toLowerCase());
  const commit = () => {
    if (name && !twice && name !== value) onChange(name);
    setTyped(null);
  };
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-xs text-ink-muted">
        {label}
      </label>
      <input
        id={id}
        value={typed ?? value}
        maxLength={60}
        aria-invalid={twice || undefined}
        aria-describedby={twice ? `${id}-twice` : undefined}
        onChange={(event) => setTyped(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === "Enter") commit();
          else if (event.key === "Escape") setTyped(null);
        }}
        className={cn(BOX, "w-full", twice && "border-danger")}
      />
      {twice && (
        <p id={`${id}-twice`} role="alert" className="text-xs text-danger">
          Ce nom est déjà pris.
        </p>
      )}
    </div>
  );
}
