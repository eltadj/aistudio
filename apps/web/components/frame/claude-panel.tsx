"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import { PanelRightClose, SendHorizontal, Sparkles } from "lucide-react";
import { usePathname } from "next/navigation";
import {
  type KeyboardEvent,
  type PointerEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  type CardLaunch,
  ChatError,
  ChatMessageView,
  ThinkingMessage,
} from "@/components/claude/chat-message";
import { PromptEditor, type PromptEditorHandle } from "@/components/prompt/prompt-editor";
import { useSelection } from "@/components/selection-provider";
import { ContextChip } from "@/components/studio/context-chip";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import {
  type ChatScope,
  chatAvailable,
  scopeBody,
  selectionRefs,
  useChatEstimate,
  useChatHistory,
  useCardModel,
  useDecideCard,
  useLaunchCard,
  useSendChat,
} from "@/lib/chat";
import { formatUsd } from "@/lib/format";
import { CLAUDE_WIDTH } from "@/lib/frame";
import { useCapabilities, useDebounced } from "@/lib/lab-queries";
import { isEmptyPrompt, toApiPromptDoc } from "@/lib/prompt-doc";
import { suggestions } from "@/lib/copilot";
import { contextItems, workspaceOf } from "@/lib/selection";
import { activeSpace, spaceById } from "@/lib/spaces";
import { useFrame } from "./frame-provider";
import { ModeSwitcher } from "./mode-switcher";

/** Whether the panel takes its width: opened by the person, and Claude answers here (ST-21). */
export function useClaudeOpen(): boolean {
  const { frame, modeContext } = useFrame();
  const pathname = usePathname();
  const episodeId = modeContext?.kind === "episode" ? modeContext.id : null;
  return frame.claudeOpen && chatAvailable(workspaceOf(activeSpace(pathname)), episodeId);
}

/**
 * Claude panel (docs/plan.md 14 and 17.3, revision 2): permanent, resizable, collapsible
 * (⌘J). The selection is its context; the message box is the prompt editor (`@` mentions
 * bound to entity ids). A message goes to `POST /chat` with the workspace, the exploration
 * or the episode on screen and its mode; the answer arrives on the stream with its cards. The
 * conversation is the exploration's, the episode's or the library's, kept by the API.
 */
export function ClaudePanel() {
  const {
    frame,
    toggleClaude,
    setClaudeWidth,
    universe,
    universeId,
    pendingMention,
    clearPendingMention,
    modeContext,
  } = useFrame();
  const selection = useSelection(contextItems);
  const clearSelection = useSelection((s) => s.clear);
  const pathname = usePathname();
  const space = activeSpace(pathname);
  const where = space ? spaceById(space).label : "Studio";
  const workspace = workspaceOf(space);
  const drag = useRef<{ x: number; width: number } | null>(null);
  const editor = useRef<PromptEditorHandle>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const explorationId = modeContext?.kind === "exploration" ? modeContext.id : null;
  const episodeId = modeContext?.kind === "episode" ? modeContext.id : null;
  const mode = modeContext?.mode ?? "copilot";
  // What it is about: the exploration's entity, or the one whose sheet is open.
  const shownEntity = useSelection((s) => s.focus.find((i) => i.kind === "entity"));
  const subject =
    modeContext?.subject ??
    (shownEntity ? { name: shownEntity.label, kind: shownEntity.subject ?? "other" } : null);
  const scope = useMemo<ChatScope | null>(
    () => (universeId && workspace ? { universeId, workspace, explorationId, episodeId } : null),
    [universeId, workspace, explorationId, episodeId],
  );
  const available = chatAvailable(workspace, episodeId);
  const history = useChatHistory(scope);
  const chat = useSendChat(scope);
  const refs = useMemo(() => selectionRefs(selection), [selection]);
  const estimateBody =
    scope && available && frame.claudeOpen ? { ...scopeBody(scope), mode, selection: refs } : null;
  const estimate = useChatEstimate(useDebounced(estimateBody));
  const [confirming, setConfirming] = useState<PromptDoc | null>(null);

  const launchCard = useLaunchCard(scope);
  const decideCard = useDecideCard(scope);
  const changeModel = useCardModel(scope);
  const capabilities = useCapabilities();
  const [launchErrors, setLaunchErrors] = useState<Record<string, string>>({});
  const acting = [launchCard, decideCard].find((m) => m.isPending)?.variables;
  /** What the card says when its action is refused; the last refusal is forgotten meanwhile. */
  const refusalOf = (messageId: string, cardIndex: number, what = "") => {
    const id = `${messageId}:${cardIndex}`;
    setLaunchErrors((all) => {
      const rest = { ...all };
      delete rest[id];
      return rest;
    });
    return {
      onError: (error: Error) =>
        setLaunchErrors((all) => ({ ...all, [id]: `${what}${error.message}` })),
    };
  };
  const launch: CardLaunch = {
    pending: acting ? `${acting.messageId}:${acting.cardIndex}` : null,
    errors: launchErrors,
    onLaunch: (messageId, cardIndex, confirmUsd) =>
      launchCard.mutate(
        { messageId, cardIndex, confirmUsd },
        refusalOf(messageId, cardIndex, "Lancement refusé : "),
      ),
    models: capabilities.data,
    changing: changeModel.isPending
      ? `${changeModel.variables.messageId}:${changeModel.variables.cardIndex}`
      : null,
    onModel: (messageId, cardIndex, backendId, manner) =>
      changeModel.mutate(
        { messageId, cardIndex, backendId, manner },
        refusalOf(messageId, cardIndex, "Le modèle n’a pas changé : "),
      ),
    onDecide: (messageId, cardIndex, decision, confirmUsd) =>
      decideCard.mutate(
        { messageId, cardIndex, decision, confirmUsd },
        refusalOf(messageId, cardIndex),
      ),
    onSay: (text) => editor.current?.insertText(text),
  };

  const messages = history.data ?? [];
  const count = messages.length;
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ block: "end" });
  }, [count, chat.thinking]);

  const deliver = useCallback(
    async (prompt: PromptDoc, confirmUsd: number | null) => {
      if (!scope || !chatAvailable(scope.workspace, scope.episodeId)) return;
      setConfirming(null);
      await chat.send(
        {
          ...scopeBody(scope),
          mode,
          message: toApiPromptDoc(prompt),
          selection: refs,
          confirm_usd: confirmUsd,
        },
        // A refused message stays in the box, to be corrected; once stored, the box empties
        // unless the person has started the next message meanwhile.
        {
          onAccepted: () => {
            const now = editor.current?.getPromptDoc();
            if (now && JSON.stringify(now) === JSON.stringify(prompt)) editor.current?.clear();
          },
        },
      );
    },
    [chat, mode, refs, scope],
  );
  const send = (prompt: PromptDoc | undefined) => {
    if (!prompt || isEmptyPrompt(prompt) || chat.sending || !available) return;
    if (estimate.data?.requires_confirmation) setConfirming(prompt);
    else void deliver(prompt, null);
  };

  if (!frame.claudeOpen || !available) {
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
          disabled={!available}
          title={
            available
              ? undefined
              : workspace === "production"
                ? "Ouvrez un épisode : Claude vous aide à l’écrire et à le reprendre"
                : "Claude vous aide dans le Creative Lab, la bibliothèque et les épisodes"
          }
          aria-expanded="false"
          aria-keyshortcuts="Control+J Meta+J"
          aria-label={
            selection.length > 0
              ? `Ouvrir le panneau Claude (${selection.length} en contexte)`
              : "Ouvrir le panneau Claude"
          }
          className="relative flex size-8 items-center justify-center rounded-chip text-claude-ink hover:bg-claude-soft disabled:opacity-50 disabled:hover:bg-transparent"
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
      {modeContext && (
        <div className="px-3 pt-2">
          <ModeSwitcher />
        </div>
      )}
      <div className="border-b border-line px-3 py-2">
        <ContextChip items={selection} subject={subject?.name} onClear={clearSelection} />
      </div>
      <div
        className="flex-1 space-y-3 overflow-y-auto p-3 text-sm"
        data-testid="claude-messages"
        aria-live="polite"
      >
        {messages.length === 0 && !chat.sending ? (
          <p className="text-ink-muted">
            {episodeId
              ? "Claude connaît le script, les plans et le canon. Demandez-lui un avis, une autre fin, un plan à refaire. Rien ne change dans l’épisode tant que vous n’avez pas approuvé."
              : "Claude voit l’image affichée ou celles que vous sélectionnez. Demandez-lui un avis, un changement, une autre version : il prépare la génération, vous la lancez."}
          </p>
        ) : (
          messages.map((message) => (
            <ChatMessageView
              key={message.id}
              message={message}
              launch={launch}
              labHref={(id) => (universe ? `/u/${universe}/lab/${id}` : null)}
            />
          ))
        )}
        {history.isError && (
          <p role="alert" className="text-xs text-danger">
            Impossible de charger la conversation : {history.error.message}
          </p>
        )}
        {chat.thinking && <ThinkingMessage />}
        <div ref={bottom} />
      </div>
      <form
        className="space-y-2 border-t border-line p-3"
        onSubmit={(event) => {
          event.preventDefault();
          send(editor.current?.getPromptDoc());
        }}
      >
        <ul
          aria-label="Suggestions"
          data-testid="claude-suggestions"
          className="flex flex-wrap gap-1"
        >
          {suggestions({
            items: selection,
            subject: subject?.kind ?? null,
            view: modeContext?.view,
          }).map((text) => (
            <li key={text}>
              <button
                type="button"
                onClick={() => editor.current?.insertText(text)}
                className="rounded-full border border-claude/40 px-2.5 py-1 text-xs text-claude-ink hover:bg-claude-soft"
              >
                {text}
              </button>
            </li>
          ))}
        </ul>
        <PromptEditor
          ref={editor}
          label="Message à Claude"
          placeholder="Message à Claude · @ pour mentionner"
          language="fr"
          onSubmit={send}
          disabled={!available}
          pendingMention={pendingMention}
          onMentionInserted={clearPendingMention}
          className="max-h-48 overflow-y-auto"
        />
        {chat.error && <ChatError message={chat.error.message} />}
        {confirming && estimate.data ? (
          <div
            role="alertdialog"
            aria-label="Confirmer la dépense"
            className="flex items-center gap-2 rounded-chip border border-cost/50 bg-cost-soft px-2 py-1"
          >
            <span className="flex-1 text-xs text-cost">
              Dépenser jusqu’à {formatUsd(estimate.data.estimated_usd)} ?
            </span>
            <Button size="sm" onClick={() => void deliver(confirming, estimate.data.estimated_usd)}>
              Confirmer
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(null)}>
              Annuler
            </Button>
          </div>
        ) : (
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-ink-muted">Cmd/Ctrl + Entrée pour envoyer</span>
            <div className="flex items-center gap-2">
              {available && (
                <span data-testid="claude-cost">
                  <CostChip
                    usd={estimate.data?.estimated_usd}
                    state={estimate.data && !estimate.isFetching ? "estimate" : "pending"}
                  />
                </span>
              )}
              <Button
                type="submit"
                size="sm"
                variant="claude"
                disabled={chat.sending || !available || Boolean(estimate.data?.blocking)}
                title={
                  estimate.data?.blocking
                    ? "Plafond atteint : Claude ne peut pas répondre."
                    : undefined
                }
              >
                <SendHorizontal aria-hidden="true" />
                {chat.sending ? "Envoi…" : "Envoyer"}
              </Button>
            </div>
          </div>
        )}
      </form>
    </aside>
  );
}
