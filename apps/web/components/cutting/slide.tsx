"use client";

import { useId } from "react";

/** A setting one drags; a double click puts it back. */
export function Slide({
  label,
  value,
  min,
  max,
  step,
  shown,
  rest,
  disabled,
  testId,
  onChange,
  onDone,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  /** The value in words: « 80 % ». */
  shown: string;
  /** Where a double click puts it back. */
  rest?: number;
  disabled?: boolean;
  testId?: string;
  onChange: (value: number) => void;
  /** The hand let go. */
  onDone?: () => void;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <label htmlFor={id}>{label}</label>
        <span className="text-ink-muted tabular-nums">{shown}</span>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={shown}
        disabled={disabled}
        data-testid={testId}
        onChange={(e) => onChange(Number(e.target.value))}
        onPointerUp={onDone}
        onBlur={onDone}
        onDoubleClick={() => {
          if (rest === undefined) return;
          onChange(rest);
          onDone?.();
        }}
        title={rest === undefined ? undefined : "Double-clic : valeur d’origine"}
        className="w-full accent-ink disabled:opacity-50"
      />
    </div>
  );
}
