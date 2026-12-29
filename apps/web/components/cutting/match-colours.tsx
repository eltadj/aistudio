"use client";

import { LoaderCircle, Palette } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  type Matched,
  coloursOf,
  matched,
  matching,
  neighbourOf,
  besideIn,
  stillMatched,
} from "@/lib/colour-match";
import type { Piece } from "@/lib/film";
import { pieceName } from "@/lib/film-edit";
import { useDesk } from "./desk-context";
import { Slide } from "./slide";

/**
 * The colours of this piece brought to those of the one beside it, or the other shots of the place
 * brought to it (TM-06). The images are read here, for free; what comes out are the settings
 * below, that a person softens, changes or takes back.
 */
export function MatchColours({
  piece,
  last,
  onMatch,
}: {
  piece: Piece;
  /** What was brought together last, whatever is picked since. */
  last: Matched | null;
  onMatch: (next: Matched) => void;
}) {
  const { edit, editable, table, drawings, adjust, settle } = useDesk();
  const [looking, setLooking] = useState(false);
  const [problem, setProblem] = useState(false);
  const near = neighbourOf(edit, piece.id);
  const beside = besideIn(edit, table, piece.id);
  const { match } = table.settings;
  const mine = last && (last.anchor === piece.id || last.full.has(piece.id)) ? last : null;
  const kept = mine && stillMatched(edit, mine) ? mine : null;
  const anchor = kept && edit.pieces.find((p) => p.id === kept.anchor);
  if (!near) return null;

  const bring = (pieces: Piece[], to: Piece) => {
    setLooking(true);
    setProblem(false);
    const read = (p: Piece) => drawings.pixels(p, edit.fps);
    Promise.all([read(to), ...pieces.map(read)])
      .then(([there, ...from]) => {
        const target = coloursOf(there!, to.grade);
        const full = new Map(
          pieces.flatMap((p, n) => {
            const own = coloursOf(from[n]!);
            return own && target ? [[p.id, matching(own, target, match)] as const] : [];
          }),
        );
        if (full.size === 0) throw new Error("no image");
        const next = { anchor: to.id, full, strength: match.strength };
        adjust((now) => matched(now, next));
        onMatch(next);
      })
      .catch(() => setProblem(true))
      .then(() => setLooking(false));
  };
  return (
    <div className="flex flex-col gap-2" data-testid="match-colours">
      <div className="flex flex-wrap gap-1.5">
        <Button
          variant="outline"
          size="sm"
          disabled={!editable || looking}
          data-testid="match-near"
          title="Rapproche sa lumière et ses couleurs de celles de l’autre plan"
          onClick={() => bring([piece], near)}
        >
          {looking ? (
            <LoaderCircle aria-hidden="true" className="animate-spin" />
          ) : (
            <Palette aria-hidden="true" />
          )}
          Accorder à « {pieceName(near, table)} »
        </Button>
        {beside.length > 0 && (
          <Button
            variant="outline"
            size="sm"
            disabled={!editable || looking}
            data-testid="match-place"
            title="Les autres plans du même décor prennent la lumière et les couleurs de celui-ci"
            onClick={() => bring(beside, piece)}
          >
            Accorder les autres plans du décor à celui-ci
          </Button>
        )}
      </div>
      {problem && (
        <p role="alert" className="text-xs text-danger">
          Ces images ne se lisent pas dans ce navigateur : réglez les couleurs à la main.
        </p>
      )}
      {kept && anchor && (
        <>
          <p className="text-xs text-ink-muted" data-testid="match-note">
            {kept.anchor !== piece.id
              ? `Accordé à « ${pieceName(anchor, table)} ».`
              : kept.full.size > 1
                ? `Les ${kept.full.size} autres plans du décor sont accordés à celui-ci.`
                : "L’autre plan du décor est accordé à celui-ci."}
          </p>
          <Slide
            label="Force de l’accord"
            value={kept.strength}
            min={0}
            max={1}
            step={0.05}
            shown={`${Math.round(kept.strength * 100)}\u202f%`}
            rest={match.strength}
            disabled={!editable}
            testId="match-strength"
            onChange={(strength) => {
              const next = { ...kept, strength };
              adjust((now) => matched(now, next), "match");
              onMatch(next);
            }}
            onDone={settle}
          />
        </>
      )}
    </div>
  );
}
