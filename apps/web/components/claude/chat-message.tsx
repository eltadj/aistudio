"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import { Sparkles } from "lucide-react";
import { PromptView } from "@/components/prompt/prompt-view";
import { CostChip } from "@/components/studio/cost-chip";
import type { CardDecision, ChatMessage } from "@/lib/chat";
import type { Manner } from "@/lib/studio-model";
import type { Model } from "@/lib/lab";
import { AutopilotCardView } from "./autopilot-card";
import { ComparisonCardView, GenerationCardView, type ResultFor, type SrcFor } from "./chat-cards";
import { ConflictCardView, RedoCardView, ScriptCardView } from "./episode-cards";

export interface CardLaunch {
  /** The card being launched, as "messageId:index"; null when none. */
  pending: string | null;
  /** Why the last launch of a card was refused, by "messageId:index". */
  errors: Record<string, string>;
  onLaunch: (messageId: string, cardIndex: number, confirmUsd: number | null) => void;
  /** The models a card of images can be made with, and the card changing of model. */
  models?: readonly Model[];
  changing?: string | null;
  onModel?: (messageId: string, cardIndex: number, backendId: string, manner: Manner) => void;
  /** The person's word on a card of the showrunner. */
  onDecide: (
    messageId: string,
    cardIndex: number,
    decision: CardDecision,
    confirmUsd: number | null,
  ) => void;
  /** A way out of a contradiction goes into the message box. */
  onSay: (text: string) => void;
}

/** One message of the conversation: the person's (as written) or Claude's with its cards. */
export function ChatMessageView({
  message,
  launch,
  srcFor,
  resultFor,
  labHref,
}: {
  message: ChatMessage;
  launch: CardLaunch;
  srcFor?: SrcFor;
  resultFor?: ResultFor;
  /** The Lab screen of an exploration other than the one on screen (a card asked in the
   * library opens its own). */
  labHref?: (explorationId: string) => string | null;
}) {
  if (message.role === "user") {
    const count = message.selection.length;
    return (
      <div
        data-testid="claude-message"
        data-role="user"
        className="ml-6 rounded-card bg-raised px-3 py-2"
      >
        <p className="mb-1 text-xs text-ink-muted">
          Vous{count > 0 ? ` · ${count} en contexte` : ""}
        </p>
        {message.prompt_doc ? (
          <PromptView prompt={message.prompt_doc as PromptDoc} />
        ) : (
          <p className="text-sm text-ink">{message.text}</p>
        )}
      </div>
    );
  }
  return (
    <div data-testid="claude-message" data-role="assistant" className="mr-2 space-y-2">
      <p className="flex items-center gap-1 text-xs text-claude-ink">
        <Sparkles aria-hidden="true" className="size-3" />
        Claude
        {message.model && message.cost_usd != null && (
          <span className="ml-auto">
            <CostChip usd={message.cost_usd} state="settled" />
          </span>
        )}
      </p>
      <p className="text-sm whitespace-pre-wrap text-ink" data-testid="claude-answer">
        {message.text}
      </p>
      {message.cards.map((card, n) => {
        const id = `${message.id}:${n}`;
        if (card.kind === "comparison")
          return <ComparisonCardView key={id} card={card} srcFor={srcFor} />;
        if (card.kind === "autopilot") return <AutopilotCardView key={id} card={card} />;
        if (card.kind === "conflict")
          return <ConflictCardView key={id} card={card} onTake={launch.onSay} />;
        const deciding = {
          deciding: launch.pending === id,
          error: launch.errors[id] ?? null,
          onDecide: (decision: CardDecision, usd: number | null) =>
            launch.onDecide(message.id, n, decision, usd),
        };
        if (card.kind === "script")
          return (
            <ScriptCardView key={id} card={card} universeId={message.universe_id} {...deciding} />
          );
        if (card.kind === "redo")
          return message.episode_id ? (
            <RedoCardView key={id} card={card} episodeId={message.episode_id} {...deciding} />
          ) : null;
        return (
          <GenerationCardView
            key={id}
            card={card}
            launching={launch.pending === id}
            error={launch.errors[id] ?? null}
            onLaunch={(usd) => launch.onLaunch(message.id, n, usd)}
            models={launch.models}
            changing={launch.changing === id}
            onModel={
              launch.onModel &&
              ((backendId, manner) => launch.onModel!(message.id, n, backendId, manner))
            }
            srcFor={srcFor}
            resultFor={resultFor}
            labHref={
              card.exploration_id && card.exploration_id !== message.exploration_id
                ? labHref?.(card.exploration_id)
                : null
            }
          />
        );
      })}
    </div>
  );
}

/** Claude is working on the answer (between the `status` and the answer events). */
export function ThinkingMessage() {
  return (
    <p
      role="status"
      data-testid="claude-thinking"
      className="flex items-center gap-1 text-xs text-claude-ink"
    >
      <Sparkles aria-hidden="true" className="size-3 animate-pulse" />
      Claude réfléchit…
    </p>
  );
}

/** A turn refused before or while Claude answered (estimate, cap, invalid answer). */
export function ChatError({ message }: { message: string }) {
  return (
    <p role="alert" className="text-xs text-danger" data-testid="claude-error">
      Message refusé : {message}
    </p>
  );
}
