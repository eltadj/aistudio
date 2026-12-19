"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import { useMutation } from "@tanstack/react-query";
import { PanelRightClose, SendHorizontal, Sparkles } from "lucide-react";
import { usePathname } from "next/navigation";
import { type KeyboardEvent, type PointerEvent, useRef, useState } from "react";
import { PromptEditor, type PromptEditorHandle } from "@/components/prompt/prompt-editor";
import { PromptView } from "@/components/prompt/prompt-view";
import { useSelection } from "@/components/selection-provider";
import { ContextChip } from "@/components/studio/context-chip";
import { Button } from "@/components/ui/button";
import { browserApi, unwrap } from "@/lib/browser-api";
import { CLAUDE_WIDTH } from "@/lib/frame";
import { isEmptyPrompt, toApiPromptDoc } from "@/lib/prompt-doc";
import { activeSpace, spaceById } from "@/lib/spaces";
import { useFrame } from "./frame-provider";

interface SentMessage {
  id: number;
  prompt: PromptDoc;
}

/**
 * Claude panel (docs/plan.md 17.3): permanent, resizable, collapsible (⌘J). The selection
 * is its context. The message box is the prompt editor: `@` mentions are bound to entity ids,
 * and a message is checked by `POST /prompts/resolve` before it is shown; Claude's answers
 * (`POST /chat`) arrive with L1-12.
 */
export function ClaudePanel() {
  const { frame, toggleClaude, setClaudeWidth, universeId, pendingMention, clearPendingMention } =
    useFrame();
  const selection = useSelection((s) => s.items);
  const clearSelection = useSelection((s) => s.clear);
  const pathname = usePathname();
  const space = activeSpace(pathname);
  const where = space ? spaceById(space).label : "Studio";
  const drag = useRef<{ x: number; width: number } | null>(null);
  const editor = useRef<PromptEditorHandle>(null);
  const [messages, setMessages] = useState<SentMessage[]>([]);
  const resolve = useMutation({
    mutationFn: async (prompt: PromptDoc) =>
      universeId
        ? unwrap(
            await browserApi.POST("/api/v1/prompts/resolve", {
              body: { universe_id: universeId, prompt: toApiPromptDoc(prompt) },
            }),
          ).prompt
        : prompt,
    onSuccess: (prompt) => {
      setMessages((all) => [...all, { id: all.length + 1, prompt }]);
      editor.current?.clear();
    },
  });
  const send = (prompt: PromptDoc | undefined) => {
    if (!prompt || isEmptyPrompt(prompt) || resolve.isPending) return;
    resolve.mutate(prompt);
  };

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
      <div className="flex-1 space-y-3 overflow-y-auto p-3 text-sm" data-testid="claude-messages">
        {messages.length === 0 ? (
          <p className="text-ink-muted">
            Claude voit ce que vous sélectionnez et propose ici des cartes à appliquer. Tapez @ pour
            mentionner une entité.
          </p>
        ) : (
          <>
            {messages.map((message) => (
              <div
                key={message.id}
                data-testid="claude-message"
                className="ml-6 rounded-card bg-raised px-3 py-2"
              >
                <p className="mb-1 text-xs text-ink-muted">Vous</p>
                <PromptView prompt={message.prompt} />
              </div>
            ))}
            <p className="text-xs text-ink-muted">
              Claude répondra ici quand la conversation sera branchée (jalon L1).
            </p>
          </>
        )}
      </div>
      <form
        className="space-y-2 border-t border-line p-3"
        onSubmit={(event) => {
          event.preventDefault();
          send(editor.current?.getPromptDoc());
        }}
      >
        <PromptEditor
          ref={editor}
          label="Message à Claude"
          placeholder="Message à Claude · @ pour mentionner"
          language="fr"
          onSubmit={send}
          pendingMention={pendingMention}
          onMentionInserted={clearPendingMention}
          className="max-h-48 overflow-y-auto"
        />
        {resolve.isError && (
          <p role="alert" className="text-xs text-danger">
            Message refusé : {resolve.error.message}
          </p>
        )}
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs text-ink-muted">Cmd/Ctrl + Entrée pour envoyer</span>
          <Button type="submit" size="sm" variant="claude" disabled={resolve.isPending}>
            <SendHorizontal aria-hidden="true" />
            Envoyer
          </Button>
        </div>
      </form>
    </aside>
  );
}
