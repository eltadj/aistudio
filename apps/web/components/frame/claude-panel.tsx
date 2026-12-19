"use client";

import { PanelRightClose, Sparkles } from "lucide-react";
import { usePathname } from "next/navigation";
import { type KeyboardEvent, type PointerEvent, useRef } from "react";
import { useSelection } from "@/components/selection-provider";
import { ContextChip } from "@/components/studio/context-chip";
import { CLAUDE_WIDTH } from "@/lib/frame";
import { activeSpace, spaceById } from "@/lib/spaces";
import { useFrame } from "./frame-provider";

/**
 * Claude panel (docs/plan.md 17.3): permanent, resizable, collapsible (⌘J). The selection
 * is its context; the conversation arrives with L1-12.
 */
export function ClaudePanel() {
  const { frame, toggleClaude, setClaudeWidth } = useFrame();
  const selection = useSelection((s) => s.items);
  const clearSelection = useSelection((s) => s.clear);
  const pathname = usePathname();
  const space = activeSpace(pathname);
  const where = space ? spaceById(space).label : "Studio";
  const drag = useRef<{ x: number; width: number } | null>(null);

  if (!frame.claudeOpen) {
    return (
      <aside
        aria-label="Panneau Claude"
        data-testid="chat-panel"
        data-open="false"
        className="flex flex-col items-center border-l border-line bg-panel py-2"
      >
        <button
          type="button"
          onClick={toggleClaude}
          aria-expanded="false"
          aria-keyshortcuts="Control+J Meta+J"
          aria-label={
            selection.length > 0
              ? `Ouvrir le panneau Claude (${selection.length} en contexte)`
              : "Ouvrir le panneau Claude"
          }
          className="relative flex size-8 items-center justify-center rounded-chip text-claude-ink hover:bg-claude-soft"
        >
          <Sparkles aria-hidden="true" className="size-4" />
          {selection.length > 0 && (
            <span
              aria-hidden="true"
              data-testid="claude-context-count"
              className="absolute -top-1 -right-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-claude px-1 text-[10px] font-semibold text-white tabular-nums"
            >
              {selection.length}
            </span>
          )}
        </button>
      </aside>
    );
  }

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    drag.current = { x: event.clientX, width: frame.claudeWidth };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    // The handle is on the left edge: moving left widens the panel.
    setClaudeWidth(drag.current.width + drag.current.x - event.clientX);
  };
  const onPointerUp = () => {
    drag.current = null;
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "ArrowLeft") setClaudeWidth(frame.claudeWidth + 16);
    else if (event.key === "ArrowRight") setClaudeWidth(frame.claudeWidth - 16);
    else return;
    event.preventDefault();
  };

  return (
    <aside
      aria-label="Panneau Claude"
      data-testid="chat-panel"
      data-open="true"
      className="relative flex min-h-0 flex-col border-l border-line bg-panel"
    >
      <div
        role="separator"
        tabIndex={0}
        aria-orientation="vertical"
        aria-label="Largeur du panneau Claude"
        aria-valuemin={CLAUDE_WIDTH.min}
        aria-valuemax={CLAUDE_WIDTH.max}
        aria-valuenow={frame.claudeWidth}
        data-testid="claude-resize"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onKeyDown={onKeyDown}
        className="absolute inset-y-0 -left-1 z-10 w-2 cursor-col-resize hover:bg-claude/40 focus-visible:bg-claude/40"
      />
      <header className="flex h-11 items-center gap-2 border-b border-line px-3">
        <Sparkles aria-hidden="true" className="size-4 text-claude-ink" />
        <h2 className="flex-1 text-sm font-semibold">
          Claude <span className="font-normal text-ink-muted">· {where}</span>
        </h2>
        <button
          type="button"
          onClick={toggleClaude}
          aria-expanded="true"
          aria-keyshortcuts="Control+J Meta+J"
          aria-label="Replier le panneau Claude"
          className="flex size-7 items-center justify-center rounded-chip text-ink-muted hover:bg-raised hover:text-ink"
        >
          <PanelRightClose aria-hidden="true" className="size-4" />
        </button>
      </header>
      <div className="border-b border-line px-3 py-2">
        <ContextChip items={selection} onClear={clearSelection} />
      </div>
      <div className="flex-1 overflow-y-auto p-3 text-sm text-ink-muted">
        Claude voit ce que vous sélectionnez et propose ici des cartes à appliquer. La conversation
        arrive avec le jalon L1.
      </div>
      <form className="border-t border-line p-3" onSubmit={(e) => e.preventDefault()}>
        <label htmlFor="claude-message" className="sr-only">
          Message à Claude
        </label>
        <textarea
          id="claude-message"
          disabled
          rows={3}
          placeholder="Message à Claude (bientôt) · @ pour mentionner"
          className="w-full resize-none rounded-chip border border-line bg-raised px-3 py-2 text-sm text-ink placeholder:text-ink-muted disabled:cursor-not-allowed"
        />
      </form>
    </aside>
  );
}
