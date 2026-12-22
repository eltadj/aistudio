"use client";
/**
 * Step 11, Voix, in /dev/ui (L1-09): nothing designed yet; a design running above three
 * previews, the second chosen; a design that failed. Frozen data; the previews are sine tones
 * made here (the fake voice back end's fingerprint is a frequency), so they play.
 */
import { useState } from "react";
import { LaunchButton } from "@/components/lab/launch-button";
import { VoiceStepView } from "@/components/lab/journey/voice-step";
import type { CapsuleItem } from "@/lib/capsule";
import type { Generation, GenerationOutput } from "@/lib/lab";
import { defaultLine } from "@/lib/voice";
import type { PromptDoc } from "@studio/ts-types/ir";
import { AT, estimate, generation, output } from "./lab-demo";

const noop = () => {};
const RATE = 8000;
const LINE = defaultLine("Arthur");
const DESCRIPTION: PromptDoc = {
  language: "en",
  segments: [{ kind: "text", text: "A warm, slightly husky baritone, calm and amused." }],
};
/** The three previews' frequencies (Hz), as the fake would pick them. */
const TONES = [450, 700, 1050];
const SECONDS = 2;

/** A mono 16-bit WAV of a sine tone, as a data URL. */
export function toneUrl(frequency: number, seconds: number, rate = RATE): string {
  const samples = Math.round(seconds * rate);
  const buffer = new DataView(new ArrayBuffer(44 + samples * 2));
  const text = (offset: number, s: string) =>
    [...s].forEach((c, i) => buffer.setUint8(offset + i, c.charCodeAt(0)));
  text(0, "RIFF");
  buffer.setUint32(4, 36 + samples * 2, true);
  text(8, "WAVE");
  text(12, "fmt ");
  buffer.setUint32(16, 16, true);
  buffer.setUint16(20, 1, true);
  buffer.setUint16(22, 1, true);
  buffer.setUint32(24, rate, true);
  buffer.setUint32(28, rate * 2, true);
  buffer.setUint16(32, 2, true);
  buffer.setUint16(34, 16, true);
  text(36, "data");
  buffer.setUint32(40, samples * 2, true);
  for (let i = 0; i < samples; i++) {
    const value = Math.sin((2 * Math.PI * frequency * i) / rate) * 0.6;
    buffer.setInt16(44 + i * 2, Math.round(value * 32767), true);
  }
  let binary = "";
  new Uint8Array(buffer.buffer).forEach((b) => (binary += String.fromCharCode(b)));
  return `data:audio/wav;base64,${btoa(binary)}`;
}

const SOURCES = new Map<string, string>();

function preview(gen: string, index: number): GenerationOutput {
  const o = output(gen, index, "new");
  const id = `${gen}-a${index}`;
  SOURCES.set(id, toneUrl(TONES[index] ?? 440, SECONDS));
  return {
    ...o,
    asset: {
      ...o.asset,
      kind: "audio",
      mime: "audio/wav",
      width: null,
      height: null,
      duration_ms: SECONDS * 1000,
      meta: {
        voice: { provider: "fake", generated_voice_id: `fake3f2a7c19e0d8${index + 1}`, text: LINE },
      },
    },
  };
}

function design(id: string, status: Generation["status"], outputs: GenerationOutput[]) {
  return generation(id, status, outputs, {
    media: "audio",
    operator: "voice_design",
    backend_id: "fake.audio",
    model: "fake.audio",
    prompt: "A warm, slightly husky baritone, calm and amused.",
    prompt_doc: null,
    n_outputs: 3,
    estimated_usd: 0,
    cost_usd: 0,
  });
}

const DONE = design(
  "voice-1",
  "completed",
  [0, 1, 2].map((i) => preview("voice-1", i)),
);
const RUNNING = design("voice-2", "running", []);
const FAILED = {
  ...design("voice-3", "failed", []),
  error: {
    code: "provider_unavailable",
    message: "Le fournisseur ne répond pas.",
    retryable: true,
  },
} as Generation;

const CHOSEN: CapsuleItem = {
  id: "voice-item",
  entity_id: "arthur",
  role: "voice",
  status: "approved",
  is_anchor: false,
  tags: [],
  view_yaw: null,
  view_pitch: null,
  outfit_slug: null,
  embedding_model: null,
  attrs: { ir_version: "1" },
  source_output_id: DONE.outputs[1]!.id,
  approved_at: AT,
  created_at: AT,
  asset: DONE.outputs[1]!.asset,
};

const srcOf = (id: string) => SOURCES.get(id) ?? toneUrl(440, SECONDS);

function Launch({ label, testId }: { label: string; testId: string }) {
  return (
    <LaunchButton
      label={label}
      testId={testId}
      estimate={estimate(testId === "voice-brief" ? 0.01 : 0.01)}
      estimating={false}
      disabledReason={null}
      launching={false}
      confirming={false}
      onRequest={noop}
      onConfirm={noop}
      onCancel={noop}
    />
  );
}

function Demo({
  designs,
  chosen: initial,
  error = null,
  available = true,
}: {
  designs: Generation[];
  chosen: CapsuleItem | null;
  error?: string | null;
  available?: boolean;
}) {
  const [chosen, setChosen] = useState(initial);
  const [line, setLine] = useState(LINE);
  return (
    <VoiceStepView
      available={available}
      editorKey="demo"
      description={DESCRIPTION}
      onDescription={noop}
      line={line}
      onLine={setLine}
      claude={<Launch label="Proposer avec Claude" testId="voice-brief" />}
      design={<Launch label="Concevoir 3 voix" testId="design-voices" />}
      designs={designs}
      chosen={chosen}
      choosing={null}
      error={error}
      disabled={false}
      srcOf={srcOf}
      onChoose={(outputId) => {
        const o = designs.flatMap((g) => g.outputs).find((x) => x.id === outputId);
        if (o) setChosen({ ...CHOSEN, id: `item-${o.id}`, source_output_id: o.id, asset: o.asset });
      }}
    />
  );
}

export function VoiceStepDemo() {
  return (
    <div className="flex flex-col gap-4">
      <Demo designs={[]} chosen={null} />
      <Demo designs={[RUNNING, DONE]} chosen={CHOSEN} />
      <Demo designs={[FAILED]} chosen={null} error="Plafond du Lab atteint." />
      <Demo designs={[]} chosen={null} available={false} />
    </div>
  );
}
