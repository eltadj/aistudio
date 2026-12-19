"use client";

import { ChevronDown } from "lucide-react";
import type { KeyboardEvent, ReactNode } from "react";
import { formatYaw, yawLabel } from "@/lib/format";
import { type Choice, stepYaw } from "@/lib/meta";
import { cn } from "@/lib/utils";

/** A list of structured metadata rows (`<dl>`). */
export function MetaList({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <dl data-slot="meta-list" className={cn("divide-y divide-line", className)}>
      {children}
    </dl>
  );
}

/**
 * One "key: value" row (docs/plan.md 17.4) with its dedicated control. A value set by the
 * planner or Claude carries the violet edge and the "auto" label.
 */
export function MetaRow({
  label,
  origin = "manual",
  children,
  className,
}: {
  label: string;
  origin?: "auto" | "manual";
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      data-slot="meta-row"
      data-origin={origin}
      className={cn(
        "grid min-h-9 grid-cols-[7.5rem_1fr] items-center gap-3 border-l-2 py-1.5 pl-2 text-sm",
        origin === "auto" ? "border-l-claude" : "border-l-transparent",
        className,
      )}
    >
      <dt className="flex items-center gap-1.5 text-ink-muted">
        {label}
        {origin === "auto" && (
          <span className="rounded bg-claude-soft px-1 text-[0.6875rem] leading-4 text-claude-ink">
            auto
          </span>
        )}
      </dt>
      <dd className="flex min-w-0 items-center gap-2">{children}</dd>
    </div>
  );
}

/**
 * Compass for `view_yaw` (-180..180, 0 = facing the camera), seen from above: the camera is
 * the dot at the bottom, the needle is where the subject looks. Arrow keys turn it by 45°.
 */
export function AngleControl({
  yaw,
  label,
  onChange,
}: {
  yaw: number;
  label: string;
  onChange?: (yaw: number) => void;
}) {
  const text = `${yawLabel(yaw)}, ${formatYaw(yaw)}`;
  const onKeyDown = (event: KeyboardEvent<HTMLSpanElement>) => {
    if (!onChange) return;
    if (event.key === "ArrowLeft" || event.key === "ArrowDown") onChange(stepYaw(yaw, -1));
    else if (event.key === "ArrowRight" || event.key === "ArrowUp") onChange(stepYaw(yaw, 1));
    else return;
    event.preventDefault();
  };
  return (
    <span className="inline-flex items-center gap-2">
      <span
        role="slider"
        tabIndex={onChange ? 0 : -1}
        aria-label={label}
        aria-valuemin={-180}
        aria-valuemax={180}
        aria-valuenow={yaw}
        aria-valuetext={text}
        aria-readonly={!onChange || undefined}
        data-slot="angle-control"
        data-yaw={yaw}
        onKeyDown={onKeyDown}
        className="inline-flex size-8 shrink-0 rounded-full"
      >
        <svg viewBox="0 0 32 32" className="size-8" aria-hidden="true">
          <circle
            cx="16"
            cy="16"
            r="14"
            className="fill-raised stroke-line-strong"
            strokeWidth="1.5"
          />
          <circle cx="16" cy="29" r="1.75" className="fill-ink-muted" />
          <g transform={`rotate(${yaw} 16 16)`}>
            <path d="M16 16 L16 27" className="stroke-ink" strokeWidth="2" strokeLinecap="round" />
            <path
              d="M12.5 23.5 L16 27.5 L19.5 23.5"
              className="fill-none stroke-ink"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>
          <circle cx="16" cy="16" r="2.5" className="fill-ink" />
        </svg>
      </span>
      <span className="text-ink">
        {yawLabel(yaw)} · {formatYaw(yaw)}
      </span>
    </span>
  );
}

/** List control for a closed vocabulary (expression, pose, outfit, lighting). */
export function ChoiceControl({
  value,
  choices,
  label,
  onChange,
}: {
  value: string;
  choices: Choice[];
  label: string;
  onChange?: (value: string) => void;
}) {
  const known = choices.some((c) => c.value === value);
  return (
    <span className="relative inline-flex">
      <select
        aria-label={label}
        data-slot="choice-control"
        value={value}
        disabled={!onChange}
        onChange={(event) => onChange?.(event.target.value)}
        className="h-7 appearance-none rounded-chip border border-line-strong bg-raised pr-7 pl-2 text-sm text-ink disabled:opacity-100"
      >
        {/* A free value ("libre" in ReferenceAttrs) stays visible as itself. */}
        {!known && <option value={value}>{value}</option>}
        {choices.map((choice) => (
          <option key={choice.value} value={choice.value}>
            {choice.label}
          </option>
        ))}
      </select>
      <ChevronDown
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 right-2 size-3.5 -translate-y-1/2 text-ink-muted"
      />
    </span>
  );
}
