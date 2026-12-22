"use client";

import { Send } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import type { GenerationOutput } from "@/lib/lab";
import { cn } from "@/lib/utils";
import { type AssetSrc, RefImage, storedSrc } from "./reference-review";

export interface ProposalItem {
  output: GenerationOutput;
  /** The sheet cell ("Trois-quarts gauche", "Sourire"). */
  label: string;
  /** Its set ("Vues", "Expressions"). */
  group: string;
}

/**
 * Step 10, first part: the sheet images not yet proposed, all ticked; « Proposer » makes them
 * candidate references of the character, each with its set's role and its metadata and tags.
 * Approving them stays a decision taken one by one below.
 */
export function ProposalTray({
  items,
  busy,
  error,
  disabled,
  srcOf = storedSrc,
  onPropose,
}: {
  items: readonly ProposalItem[];
  busy: boolean;
  error: string | null;
  disabled: boolean;
  srcOf?: AssetSrc;
  onPropose: (outputIds: string[]) => void;
}) {
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set());
  const chosen = items.filter((i) => !unticked.has(i.output.id)).map((i) => i.output.id);
  const toggle = (id: string) =>
    setUnticked((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const groups = [...new Set(items.map((i) => i.group))];
  return (
    <section
      aria-label="Images à proposer"
      data-testid="proposal-tray"
      className="flex flex-col gap-3 rounded-card border border-line bg-panel p-4"
    >
      <header className="flex flex-wrap items-center gap-3">
        <h2 className="mr-auto text-sm font-semibold">
          Images à proposer comme références{" "}
          <span className="font-normal text-ink-muted">
            ({items.length} image{items.length > 1 ? "s" : ""} de la planche)
          </span>
        </h2>
        <Button
          data-testid="propose-references"
          disabled={disabled || busy || chosen.length === 0}
          onClick={() => onPropose(chosen)}
        >
          <Send aria-hidden="true" />
          {busy ? "Envoi…" : `Proposer ${chosen.length} référence${chosen.length > 1 ? "s" : ""}`}
        </Button>
      </header>
      {groups.map((group) => (
        <div key={group} className="flex flex-col gap-1.5">
          <h3 className="text-xs font-medium text-ink-muted">{group}</h3>
          <ul className="flex flex-wrap gap-2">
            {items
              .filter((i) => i.group === group)
              .map((i) => {
                const on = !unticked.has(i.output.id);
                return (
                  <li key={i.output.id} data-testid="proposal-item" data-output-id={i.output.id}>
                    <label
                      className={cn(
                        "flex cursor-pointer flex-col gap-1 rounded-chip p-0.5",
                        !on && "opacity-50",
                      )}
                    >
                      <RefImage asset={i.output.asset} alt={i.label} height={72} srcOf={srcOf} />
                      <span className="flex items-center gap-1 text-[0.6875rem] text-ink">
                        <input
                          type="checkbox"
                          checked={on}
                          disabled={disabled || busy}
                          onChange={() => toggle(i.output.id)}
                          aria-label={`Proposer ${i.label}`}
                        />
                        <span className="max-w-24 truncate">{i.label}</span>
                      </span>
                    </label>
                  </li>
                );
              })}
          </ul>
        </div>
      ))}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </section>
  );
}
