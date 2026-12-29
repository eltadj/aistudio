"use client";

import { ChevronDown, History as HistoryIcon } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { FilmTable } from "@/lib/film";
import { formatAgo } from "@/lib/format";
import { seconds } from "@/lib/episode";
import { useNow } from "@/lib/use-now";

/** The montages this film has had: any of them can be taken up again, and undone. */
export function Versions({
  table,
  busy,
  onTake,
}: {
  table: Pick<FilmTable, "versions" | "in_use" | "editable">;
  busy: boolean;
  /** null: the one the studio makes by itself. */
  onTake: (number: number | null) => void;
}) {
  const now = useNow();
  const [open, setOpen] = useState(false);
  const take = (number: number | null) => {
    setOpen(false);
    onTake(number);
  };
  const last = table.versions.find((v) => v.number === table.in_use);
  const lines = [
    ...table.versions.map((v) => ({
      number: v.number as number | null,
      name: `Version ${v.number}`,
      detail: [
        formatAgo(v.at, now),
        v.seconds === null ? "celui du studio" : seconds(v.seconds),
      ].join(" · "),
      used: v.number === table.in_use,
    })),
    {
      number: null,
      name: "Montage du studio",
      detail: "Chaque plan à sa durée du storyboard",
      used: !last || last.seconds === null,
    },
  ];
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" data-testid="versions">
          <HistoryIcon aria-hidden="true" />
          Versions
          <ChevronDown aria-hidden="true" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80">
        <ul className="flex flex-col gap-2">
          {lines.map((line) => (
            <li key={line.name} className="flex items-center gap-2" data-testid="version">
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{line.name}</span>
                <span className="block text-xs text-ink-muted">
                  {line.detail}
                  {line.used && " · dans le film"}
                </span>
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={busy || !table.editable}
                onClick={() => take(line.number)}
              >
                Reprendre
              </Button>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs text-ink-muted">
          Reprendre met ce montage sur la table à la place du vôtre. « Revenir en arrière » vous le
          rend.
        </p>
      </PopoverContent>
    </Popover>
  );
}
