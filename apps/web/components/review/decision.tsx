"use client";

import { Check, ChevronLeft, ChevronRight, MessageSquareWarning, X } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Key } from "@/components/studio/key";
import { Button } from "@/components/ui/button";
import { decisionKey } from "@/lib/review";
import { isTypingTarget } from "@/lib/shortcuts";

/** Moving through the queue. */
export interface Walk {
  onNext: (() => void) | null;
  onPrevious: (() => void) | null;
  /** Keys act on the item shown (false in /dev/ui, where several are). */
  keyboard: boolean;
}

export interface Approve {
  label: string;
  icon?: ReactNode;
  testId: string;
  /** Its price, before the button. */
  cost?: ReactNode;
  /** Why it cannot be done yet. */
  blocked?: string | null;
  /** Asked before it is done: a spend above the threshold, what cannot be undone. */
  confirm?: string | null;
  onApprove: () => void;
}

export interface Refuse {
  label: string;
  reasons: readonly string[];
  /** A reason in the person's words can be given too. */
  own?: boolean;
  testId: string;
  onRefuse: (reason: string) => void;
}

/** What a video under review answers to the space bar and the arrows. */
export interface FilmKeys {
  toggle: () => void;
  step: (frames: number) => void;
  /** Stops it, and says where it is. */
  hold: () => number;
}

/**
 * The decision on the item shown (S16, docs/plan.md 17.5 and 17.11): A approves, R refuses then
 * 1 to 9 says why, F has it done again, N notes what is wrong at this moment, J and K move. Nothing needs the mouse, and nothing that
 * costs above the threshold or cannot be undone goes on one key.
 */
export function Decision({
  walk,
  busy,
  error,
  approve,
  refuse = null,
  fix = null,
  onFix = null,
  onNote = null,
  film = null,
  children,
  initial = null,
}: {
  walk: Walk;
  busy: boolean;
  error: string | null;
  approve: Approve;
  refuse?: Refuse | null;
  /** The button of `onFix`, drawn by its panel. */
  fix?: ReactNode;
  onFix?: (() => void) | null;
  /** Notes what is wrong in the film, at the moment it shows. */
  onNote?: ((atMs: number) => void) | null;
  film?: FilmKeys | null;
  /** Other ways, never the main one. */
  children?: ReactNode;
  /** A question open from the start (/dev/ui shows each one). */
  initial?: "confirm" | "refuse" | null;
}) {
  const [asking, setAsking] = useState(initial);
  const [own, setOwn] = useState("");
  const ready = !busy && !approve.blocked;
  const say = () => {
    if (!ready) return;
    if (approve.confirm) setAsking("confirm");
    else approve.onApprove();
  };
  const note = onNote && (() => onNote(film?.hold() ?? 0));
  const refused = (reason: string) => {
    if (busy || !refuse) return;
    setAsking(null);
    refuse.onRefuse(reason);
  };

  // The listener reads what is on screen now, without being set again at each render.
  const act = useRef<(event: KeyboardEvent) => void>(() => undefined);
  useEffect(() => {
    act.current = (event) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.defaultPrevented) return;
      const target = event.target as HTMLElement | null;
      if (isTypingTarget(target) || target?.closest("[role='dialog']")) return;
      const key = decisionKey(event, asking === "refuse", refuse?.reasons ?? []);
      if (!key) return;
      switch (key.kind) {
        case "play":
          // The space bar belongs to the button or the player that has the focus.
          if (!film || target?.closest("button, a, summary, video")) return;
          film.toggle();
          break;
        case "step":
          if (!film || target?.closest("video")) return;
          film.step(key.frames);
          break;
        case "cancel":
          if (!asking) return;
          setAsking(null);
          break;
        case "next":
          if (!walk.onNext) return;
          walk.onNext();
          break;
        case "previous":
          if (!walk.onPrevious) return;
          walk.onPrevious();
          break;
        case "approve":
          // Held down, it would decide the next item too.
          if (event.repeat || !ready || asking) return;
          say();
          break;
        case "refuse":
          if (!refuse || busy || asking === "confirm") return;
          setAsking("refuse");
          break;
        case "reason":
          refused(key.reason);
          break;
        case "fix":
          if (busy) return;
          if (onFix) onFix();
          else if (note) note();
          else return;
          break;
        case "note":
          if (!note || busy) return;
          note();
          break;
      }
      event.preventDefault();
    };
  });
  const { keyboard } = walk;
  useEffect(() => {
    if (!keyboard) return;
    const onKey = (event: KeyboardEvent) => act.current(event);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [keyboard]);

  return (
    <div className="mt-auto flex flex-col gap-3" data-testid="decision">
      {error && (
        <p role="alert" className="text-sm text-danger">
          La décision n’est pas enregistrée : {error}
        </p>
      )}
      {asking === "confirm" ? (
        <div
          role="alertdialog"
          aria-label="Confirmer"
          data-testid="decision-confirm"
          className="flex flex-col gap-2 rounded-chip border border-candidate/50 bg-candidate-soft p-3"
        >
          <p className="text-sm">{approve.confirm}</p>
          <div className="flex gap-2">
            <Button
              size="sm"
              autoFocus
              disabled={!ready}
              onClick={() => {
                setAsking(null);
                approve.onApprove();
              }}
            >
              Confirmer
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setAsking(null)}>
              Annuler
            </Button>
          </div>
        </div>
      ) : asking === "refuse" && refuse ? (
        <div
          role="group"
          aria-label="Pourquoi ?"
          data-testid="reject-reasons"
          className="flex flex-col gap-2"
        >
          <span className="text-sm text-ink-muted">
            Pourquoi ? <Key>1</Key> à <Key>{refuse.reasons.length}</Key>, <Key>Échap</Key> pour
            annuler
          </span>
          <div className="flex flex-wrap gap-1.5">
            {refuse.reasons.map((reason, i) => (
              <button
                key={reason}
                type="button"
                data-testid="reject-reason"
                disabled={busy}
                onClick={() => refused(reason)}
                className="inline-flex h-8 items-center gap-1.5 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink hover:bg-overlay"
              >
                <span className="text-ink-muted tabular-nums">{i + 1}</span>
                {reason}
              </button>
            ))}
          </div>
          {refuse.own && (
            <form
              onSubmit={(event) => {
                event.preventDefault();
                if (own.trim()) refused(own.trim());
              }}
              className="flex items-center gap-2"
            >
              <input
                aria-label="Une autre raison"
                placeholder="Une autre raison…"
                value={own}
                maxLength={500}
                onChange={(event) => setOwn(event.target.value)}
                className="h-8 min-w-0 flex-1 rounded-chip border border-line-strong bg-canvas px-2 text-sm"
              />
              <Button size="sm" type="submit" variant="outline" disabled={busy || !own.trim()}>
                {refuse.label}
              </Button>
            </form>
          )}
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          {approve.cost}
          <Button
            disabled={!ready}
            title={approve.blocked ?? undefined}
            data-testid={approve.testId}
            onClick={say}
          >
            {approve.icon ?? <Check aria-hidden="true" />}
            {approve.label} <Key>A</Key>
          </Button>
          {refuse && (
            <Button
              variant="outline"
              disabled={busy}
              data-testid={refuse.testId}
              onClick={() => setAsking("refuse")}
            >
              <X aria-hidden="true" />
              {refuse.label} <Key>R</Key>
            </Button>
          )}
          {fix}
          {note && (
            <Button variant="outline" disabled={busy} data-testid="note-open" onClick={note}>
              <MessageSquareWarning aria-hidden="true" />
              Signaler un défaut <Key>N</Key>
            </Button>
          )}
          {children}
        </div>
      )}
      {approve.blocked && <p className="text-xs text-ink-muted">{approve.blocked}</p>}
      <div className="flex items-center gap-1 text-xs text-ink-muted">
        <Button
          size="sm"
          variant="ghost"
          disabled={!walk.onPrevious}
          onClick={() => walk.onPrevious?.()}
          aria-label="Précédent, touche K"
        >
          <ChevronLeft aria-hidden="true" />
          <Key>K</Key>
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={!walk.onNext}
          onClick={() => walk.onNext?.()}
          aria-label="Suivant, touche J"
        >
          <Key>J</Key>
          <ChevronRight aria-hidden="true" />
        </Button>
        {film && (
          <span className="ml-2">
            <Key>Espace</Key> lecture, <Key>←</Key> <Key>→</Key> image par image
          </span>
        )}
      </div>
    </div>
  );
}
