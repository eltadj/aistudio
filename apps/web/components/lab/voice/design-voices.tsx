"use client";

import type { ReactNode } from "react";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import type { Generation } from "@/lib/lab";
import { spokenLine, voiceIdOf } from "@/lib/voice";
import type { PromptDoc } from "@studio/ts-types/ir";
import { EmptyVoices, VoiceCard, VoiceWaiting } from "./voice-card";

/** Designs shown, latest first. */
const SHOWN = 3;

/** One design: its line, then its previews (skeletons while it runs, the error if it failed). */
function DesignBlock({ generation }: { generation: Generation }) {
  const outputs = [...generation.outputs].sort((a, b) => a.index - b.index);
  const waiting = ["queued", "submitted", "running"].includes(generation.status);
  const line = outputs.map(spokenLine).find(Boolean) ?? null;
  return (
    <li
      data-testid="voice-design"
      data-generation-id={generation.id}
      data-status={generation.status}
      className="flex flex-col gap-2"
    >
      <p className="text-xs text-ink-muted">
        {line ? <>« {line} »</> : "Conception de voix"}
        {waiting && " · en cours…"}
      </p>
      {generation.status === "failed" || generation.status === "budget_blocked" ? (
        <p role="alert" className="text-xs text-danger">
          La conception a échoué : {generation.error?.message ?? generation.status}
        </p>
      ) : (
        <ul className="grid gap-2 sm:grid-cols-3" aria-label="Aperçus">
          {waiting
            ? Array.from({ length: generation.n_outputs }, (_, i) => (
                <VoiceWaiting key={i} name={`Voix ${i + 1}`} />
              ))
            : outputs.map((output) => (
                <VoiceCard
                  key={output.id}
                  output={output}
                  name={`Voix ${output.index + 1}`}
                  voiceId={voiceIdOf(output)}
                />
              ))}
        </ul>
      )}
    </li>
  );
}

/**
 * « Concevoir une voix » (L1-09): its description (Claude's from the profile, or written
 * here), three previews that say the test line, one chosen.
 */
export function DesignVoicesView({
  editorKey,
  description,
  onDescription,
  line,
  launch,
  designs,
  disabled,
}: {
  /** Changes when Claude's proposal replaces the description (the editor starts again). */
  editorKey: string;
  description: PromptDoc;
  onDescription: (doc: PromptDoc) => void;
  line: ReactNode;
  launch: ReactNode;
  designs: readonly Generation[];
  disabled: boolean;
}) {
  return (
    <div className="flex flex-col gap-4">
      <PromptEditor
        key={editorKey}
        label="Description de la voix"
        placeholder="Timbre, âge, débit, accent, caractère… (en anglais pour le fournisseur)"
        language="en"
        initial={description}
        onChange={onDescription}
        disabled={disabled}
        className="min-h-16"
      />
      {line}
      <div className="flex flex-wrap items-center justify-end gap-2">{launch}</div>
      {designs.length === 0 ? (
        <EmptyVoices>
          Aucune voix conçue encore : décrivez-la, puis lancez la conception.
        </EmptyVoices>
      ) : (
        <ul className="flex flex-col gap-4" aria-label="Conceptions de voix">
          {designs.slice(0, SHOWN).map((g) => (
            <DesignBlock key={g.id} generation={g} />
          ))}
        </ul>
      )}
    </div>
  );
}
