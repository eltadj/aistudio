"use client";
/**
 * Claude's panel in /dev/ui (L1-12): a comparison of two selected outputs; a card of three
 * variants above the confirmation threshold, then launched; a card that cannot leave (no
 * exploration, a blocking problem) with a refused launch; Claude thinking; a refused turn.
 * Frozen data; the images are the fakes' colours, drawn here.
 */
import { useState } from "react";
import {
  type CardLaunch,
  ChatError,
  ChatMessageView,
  ThinkingMessage,
} from "@/components/claude/chat-message";
import type { ResultFor, VariantResult } from "@/components/claude/chat-cards";
import type { CardVariant, ChatMessage, GenerationCard } from "@/lib/chat";
import { AT, OUTPUT_COLOURS, asset, fingerprint } from "./lab-demo";

const ARTHUR = "00000000-0000-4000-8000-0000000000a7";
const UNIVERSE = "u";
const EXPLORATION = "x-arthur";
const SOURCES = new Map<string, string>();

function image(id: string, colour: string, width: number, height: number) {
  SOURCES.set(id, fingerprint(colour, width, height, [1, 3, 5, 7, 9, 11, 13, 15]));
  return asset(id, width, height);
}
const srcFor = (assetId: string) => SOURCES.get(assetId) ?? null;

const LEFT = image("chat-a1", OUTPUT_COLOURS[0]!, 832, 1216);
const RIGHT = image("chat-a2", OUTPUT_COLOURS[1]!, 1216, 832);
const ANCHOR = image("chat-anchor", "#c08a5a", 768, 1024);

function message(patch: Partial<ChatMessage>): ChatMessage {
  return {
    id: "m",
    universe_id: UNIVERSE,
    workspace: "lab",
    exploration_id: EXPLORATION,
    episode_id: null,
    role: "assistant",
    created_at: AT,
    text: "",
    prompt_doc: null,
    mode: "copilot",
    selection: [],
    cards: [],
    model: "claude",
    attempts: 1,
    cost_usd: 0.03,
    trace_id: null,
    ...patch,
  };
}

function words(text: string, mention = false): NonNullable<ChatMessage["prompt_doc"]> {
  return {
    ir_version: "1",
    language: "fr",
    segments: [
      ...(mention
        ? [
            {
              ir_version: "1" as const,
              kind: "mention" as const,
              entity: { ir_version: "1" as const, entity_id: ARTHUR, slug: "arthur" },
              label: "Arthur",
            },
          ]
        : []),
      { ir_version: "1" as const, kind: "text" as const, text },
    ],
  };
}

function variant(label: string, scene: string, patch: Partial<CardVariant> = {}): CardVariant {
  return {
    label,
    prompt_doc: { ...words(` ${scene}, cinematic light`, true), language: "en" },
    spec: {
      ir_version: "1",
      media: "image",
      operator: "generate",
      backend_id: "meta.muse-image-2",
      prompt: `Arthur ${scene}, cinematic light`,
      references: [
        {
          ir_version: "1",
          item: {
            ir_version: "1",
            asset_id: ANCHOR.id,
            sha256: ANCHOR.sha256,
            media: "image",
            role: "identity",
            label: "Arthur · officielle",
            reason: "identité",
            entity: null,
          },
          source: "capsule",
          scope: "identity",
        },
      ],
      n_outputs: 1,
      params: {},
    },
    estimated_usd: 0.4,
    problems: [],
    generation_id: null,
    ...patch,
  } as CardVariant;
}

const SCENES: [string, string][] = [
  ["Pluie", "under the rain at night"],
  ["Néon", "in a neon-lit laundromat"],
  ["Aube", "at dawn on an empty street"],
];

function card(patch: Partial<GenerationCard> = {}): GenerationCard {
  const variants = patch.variants ?? SCENES.map(([label, scene]) => variant(label, scene));
  const total = variants.reduce((sum, v) => sum + (v.spec ? v.estimated_usd : 0), 0);
  return {
    kind: "generation",
    rationale: "trois lumières pour la même silhouette",
    media: "image",
    backend_id: "meta.muse-image-2",
    model: "Muse Image 2",
    exploration_id: EXPLORATION,
    launched_at: null,
    launched_by: null,
    estimate: { estimated_usd: total, blocking: null, requires_confirmation: total > 1 },
    total_usd: total,
    ...patch,
    variants,
  } as GenerationCard;
}

const COMPARE_ASK = message({
  id: "m-ask",
  role: "user",
  text: "Compare ces deux images",
  prompt_doc: words("Compare ces deux images"),
  selection: [
    { kind: "output", id: "chat-o1" },
    { kind: "output", id: "chat-o2" },
  ],
  model: null,
  attempts: null,
  cost_usd: null,
});

const COMPARISON = message({
  id: "m-compare",
  text: "L’image 1 tient mieux la silhouette d’Arthur ; l’image 2 a la meilleure lumière.",
  cards: [
    {
      kind: "comparison",
      criteria: ["identité", "lumière", "lisibilité"],
      items: [
        {
          item_kind: "output",
          item_id: "chat-o1",
          asset_id: LEFT.id,
          label: "Image 1",
          strengths: "Silhouette et manteau fidèles à la référence officielle.",
          weaknesses: "Fond un peu vide.",
          asset: LEFT,
        },
        {
          item_kind: "output",
          item_id: "chat-o2",
          asset_id: RIGHT.id,
          label: "Image 2",
          strengths: "Lumière de néon réussie, cadrage large.",
          weaknesses: "Le visage s’éloigne de la référence officielle.",
          asset: RIGHT,
        },
      ],
      verdict: "Gardez l’image 1 et reprenez la lumière de l’image 2.",
      preferred_asset_id: LEFT.id,
    },
  ],
});

const PROPOSAL = message({
  id: "m-propose",
  text: "Voici trois variantes d’Arthur ; rien ne part avant « Lancer ».",
  cards: [card()],
});

const LAUNCHED = message({
  id: "m-launched",
  text: "Voici trois variantes d’Arthur ; rien ne part avant « Lancer ».",
  cards: [
    card({
      launched_at: AT,
      launched_by: "creator",
      variants: SCENES.map(([label, scene], n) =>
        variant(label, scene, { generation_id: `g-${n + 1}` }),
      ),
    }),
  ],
});

const BLOCKED = message({
  id: "m-blocked",
  exploration_id: null,
  text: "Deux idées pour la bibliothèque.",
  cards: [
    card({
      rationale: "la laverie vue d’en haut",
      exploration_id: null,
      variants: [
        variant("Vapeur", "in the steam of the dryers", {
          problems: [
            {
              code: "reference_missing",
              message: "Arthur n’a pas encore de référence officielle.",
              blocking: false,
            },
          ],
        }),
        variant("Nuit", "on the roof", {
          spec: null,
          problems: [
            {
              code: "backend_unavailable",
              message: "Aucun modèle d’image disponible.",
              blocking: true,
            },
          ],
        }),
      ],
    }),
  ],
});

const REFUSED = message({
  id: "m-refused",
  text: "Une variante prête, mais le budget du jour est presque épuisé.",
  cards: [card({ rationale: "", variants: [variant("Pluie", "under the rain at night")] })],
});

const EDIT = message({
  id: "m-edit",
  text: "Deux vestes à essayer, tout le reste ne bouge pas.",
  cards: [
    card({
      rationale: "",
      operator: "edit",
      source: { item_kind: "output", item_id: "chat-o1", asset_id: LEFT.id },
      launched_at: AT,
      launched_by: "creator",
      variants: [
        variant("Cuir noir", "with a black leather jacket", { generation_id: "g-done" }),
        variant("Ciré jaune", "with a yellow raincoat", { generation_id: "g-running" }),
      ],
    }),
  ],
});

/** What the launched variants of these demos gave. */
const resultFor: ResultFor = (id) => {
  const base = { media: "image" as const, n_outputs: 1 };
  if (id === "g-running") return { ...base, status: "running", outputs: [] };
  if (id === "g-3") {
    return {
      ...base,
      status: "failed",
      outputs: [],
      error: { code: "overloaded", message: "Le modèle est surchargé, réessayez." },
    } as unknown as VariantResult;
  }
  return {
    ...base,
    status: "completed",
    outputs: [{ id: `${id}-o`, index: 0, asset: id === "g-2" ? RIGHT : LEFT }],
  } as unknown as VariantResult;
};

function useDemoLaunch(): CardLaunch {
  const [pending, setPending] = useState<string | null>(null);
  return {
    pending,
    errors: { "m-refused:0": "Plafond Lab du jour atteint (30 $)." },
    onLaunch: (messageId, cardIndex) => setPending(`${messageId}:${cardIndex}`),
    onDecide: () => {},
    onSay: () => {},
  };
}

export function ChatConversationDemo() {
  const launch = useDemoLaunch();
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="space-y-3 rounded-card bg-panel p-3" data-testid="demo-chat-compare">
        <ChatMessageView message={COMPARE_ASK} launch={launch} srcFor={srcFor} />
        <ChatMessageView message={COMPARISON} launch={launch} srcFor={srcFor} />
      </div>
      <div className="space-y-3 rounded-card bg-panel p-3" data-testid="demo-chat-propose">
        <ChatMessageView message={PROPOSAL} launch={launch} srcFor={srcFor} />
      </div>
    </div>
  );
}

export function ChatCardStatesDemo() {
  const launch = useDemoLaunch();
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="space-y-3 rounded-card bg-panel p-3" data-testid="demo-chat-launched">
        <ChatMessageView message={LAUNCHED} launch={launch} srcFor={srcFor} resultFor={resultFor} />
        <ThinkingMessage />
      </div>
      <div className="space-y-3 rounded-card bg-panel p-3" data-testid="demo-chat-edit">
        <ChatMessageView message={EDIT} launch={launch} srcFor={srcFor} resultFor={resultFor} />
      </div>
      <div className="space-y-3 rounded-card bg-panel p-3" data-testid="demo-chat-blocked">
        <ChatMessageView message={BLOCKED} launch={launch} srcFor={srcFor} />
        <ChatMessageView message={REFUSED} launch={launch} srcFor={srcFor} />
        <ChatError message="Claude n’a pas rendu de réponse valable après 3 essais." />
      </div>
    </div>
  );
}
