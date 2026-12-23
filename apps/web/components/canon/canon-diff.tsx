"use client";

import { Eraser, Lightbulb, type LucideIcon, Minus, Plus, Waypoints } from "lucide-react";
import type { ReactNode } from "react";
import { type CanonEvent, describeEvent, eventSubject } from "@/lib/canon";
import { type CanonDiff, diffGroups, diffNames, sinceText } from "@/lib/canon-diff";
import { cn } from "@/lib/utils";
import { WhoCell } from "./event-row";

const SIGNS: Partial<Record<CanonEvent["type"], { icon: LucideIcon; label: string }>> = {
  FactDeclared: { icon: Lightbulb, label: "Le monde" },
  ThreadOpened: { icon: Waypoints, label: "Fils de l’histoire" },
  ThreadPaidOff: { icon: Waypoints, label: "Fils de l’histoire" },
  Retcon: { icon: Eraser, label: "Correction" },
};

function Side({ sign, children }: { sign: "before" | "after"; children: ReactNode }) {
  const Icon = sign === "before" ? Minus : Plus;
  return (
    <p data-sign={sign} className="flex items-start gap-1.5">
      <Icon
        aria-label={sign === "before" ? "Avant" : "Après"}
        className={cn(
          "mt-0.5 size-3.5 shrink-0",
          sign === "before" ? "text-danger" : "text-approved",
        )}
      />
      <span className={cn("min-w-0", sign === "before" && "text-ink-muted")}>{children}</span>
    </p>
  );
}

/**
 * What a change set changes in the canon (S16, M7-04): for each one it speaks of, what was true
 * until then and what becomes true. `of` adds what a sentence cannot show, such as the images of
 * a version.
 */
export function CanonDiffView({
  diff,
  hrefOf,
  of,
  className,
}: {
  diff: CanonDiff;
  /** The sheet of someone it speaks of. */
  hrefOf?: (slug: string) => string;
  of?: (event: CanonEvent) => ReactNode;
  className?: string;
}) {
  const names = diffNames(diff);
  return (
    <ul data-testid="canon-changes" className={cn("flex flex-col gap-4 text-sm", className)}>
      {diffGroups(diff).map((group) => {
        const sign = group.who ? null : SIGNS[group.changes[0]!.event.type];
        return (
          <li key={group.key} data-testid="canon-group" className="flex flex-col gap-2">
            {group.who ? (
              <WhoCell who={group.who} href={hrefOf?.(group.who.slug)} />
            ) : (
              sign && (
                <span className="flex items-center gap-2.5 font-medium">
                  <span className="flex size-7 items-center justify-center rounded-chip bg-raised">
                    <sign.icon aria-hidden="true" className="size-4 text-ink-muted" />
                  </span>
                  {sign.label}
                </span>
              )
            )}
            <ul className="flex flex-col gap-2 pl-9.5">
              {group.changes.map((change, i) => (
                <li
                  key={i}
                  data-testid="canon-change"
                  data-type={change.event.type}
                  className="flex flex-col gap-0.5"
                >
                  {change.before && (
                    <Side sign="before">
                      {describeEvent(change.before, names)}
                      {change.since && (
                        <>
                          {" "}
                          <span className="text-xs whitespace-nowrap text-ink-muted">
                            {sinceText(change.since)}
                          </span>
                        </>
                      )}
                    </Side>
                  )}
                  <Side sign="after">
                    {!group.who && eventSubject(change.event, change.subject_id)
                      ? null
                      : describeEvent(change.event, names)}
                  </Side>
                  {of?.(change.event)}
                </li>
              ))}
            </ul>
          </li>
        );
      })}
    </ul>
  );
}
