"use client";
/**
 * The voice studio in /dev/ui (S10, L2-07): ready voices compared on one line, one designed
 * voice among them; designs, one running, one chosen; a dialogue written and one said; a voice
 * given to a character; no voice service. Frozen data; the sounds are sine tones made here
 * (the fake voice back end's fingerprint is a frequency), so they play.
 */
import { useState } from "react";
import { LaunchButton } from "@/components/lab/launch-button";
import { DesignVoicesView } from "@/components/lab/voice/design-voices";
import { DialogueView } from "@/components/lab/voice/dialogue";
import { GiveVoice } from "@/components/lab/voice/give-voice";
import { ReadyVoicesView } from "@/components/lab/voice/ready-voices";
import { TestLine } from "@/components/lab/voice/voice-card";
import { type StudioTab, VoiceStudioView } from "@/components/lab/voice/voice-studio";
import type { Entity } from "@/lib/canon";
import type { CapsuleItem } from "@/lib/capsule";
import type { Generation, GenerationOutput } from "@/lib/lab";
import { defaultLine } from "@/lib/voice";
import {
  type LinesKind,
  type ReadyVoice,
  type VoiceFilters,
  filterVoices,
  openingPair,
  speakers,
  spokenGroups,
} from "@/lib/voices";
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
  from_take: null,
  approved_at: AT,
  created_at: AT,
  asset: DONE.outputs[1]!.asset,
};

const READY: ReadyVoice[] = [
  ["George", "man", "adult", ["chaleureuse", "conteur"]],
  ["Brian", "man", "adult", ["grave", "posée"]],
  ["Bill", "man", "senior", ["sage", "rauque"]],
  ["Callum", "man", "adult", ["rauque", "intense"]],
  ["Aria", "woman", "adult", ["expressive", "voilée"]],
  ["Lily", "woman", "adult", ["chaleureuse", "théâtrale"]],
].map(([voice_id, gender, age, tones]) => ({
  backend_id: "fake.audio",
  library: "ElevenLabs",
  voice_id,
  gender,
  age,
  tones,
})) as ReadyVoice[];

/** One spoken line: its generation, and its sound when it is done. */
function spoken(
  kind: LinesKind,
  rank: number,
  speaker: string,
  text: string,
  status: Generation["status"] = "completed",
): Generation {
  const id = `${kind}-${rank}`;
  const sound = preview(id, 0);
  SOURCES.set(sound.asset.id, toneUrl(320 + rank * 90, 1.5));
  return {
    ...generation(id, status, status === "completed" ? [sound] : [], {
      media: "audio",
      operator: "tts",
      backend_id: "fake.audio",
      model: "fake.audio",
      prompt: text,
      prompt_doc: null,
      n_outputs: 1,
    }),
    sheet: {
      sheet_id: kind,
      group_id: kind,
      set: kind,
      label: "",
      rank,
      concept_asset_id: null,
      cells: [{ key: `00${rank}`, label: speaker, attrs: { ir_version: "1" } }],
      voice: { backend_id: "fake.audio", voice_id: speaker },
    },
    ...(status === "failed"
      ? { error: { code: "x", message: "Le fournisseur ne répond pas.", retryable: true } }
      : {}),
  } as Generation;
}

const AUDITION = spokenGroups(
  [
    spoken("audition", 0, "George", LINE),
    spoken("audition", 1, "Bill", LINE, "running"),
    spoken("audition", 2, "Brian", LINE, "failed"),
  ],
  "audition",
);
const DIALOGUE = spokenGroups(
  [
    spoken("dialogue", 0, "Aria", "Vous fermez à quelle heure ?"),
    spoken("dialogue", 1, "George", "Jamais. C’est écrit sur la porte."),
    spoken("dialogue", 2, "Aria", "Et ce soir ?"),
  ],
  "dialogue",
);

const person = (slug: string, name: string) =>
  ({
    id: slug,
    slug,
    name,
    kind: "character",
    lifecycle: "draft",
    thumbnail_asset_id: null,
  }) as Entity;

const srcOf = (id: string) => SOURCES.get(id) ?? toneUrl(440, SECONDS);

function Launch({
  label,
  testId,
  usd = 0.01,
  quiet = false,
}: {
  label: string;
  testId: string;
  usd?: number;
  quiet?: boolean;
}) {
  return (
    <LaunchButton
      label={label}
      testId={testId}
      quiet={quiet}
      estimate={estimate(usd)}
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
  opening,
  designs = [],
  chosen: initial = null,
  comparisons = [],
  dialogues = [],
  error = null,
  available = true,
  giving = false,
}: {
  opening: StudioTab;
  designs?: Generation[];
  chosen?: CapsuleItem | null;
  comparisons?: typeof AUDITION;
  dialogues?: typeof DIALOGUE;
  error?: string | null;
  available?: boolean;
  giving?: boolean;
}) {
  const [tab, setTab] = useState(opening);
  const [chosen, setChosen] = useState(initial);
  const [line, setLine] = useState(LINE);
  const [filters, setFilters] = useState<VoiceFilters>({ gender: "man", age: null });
  const [picked, setPicked] = useState(["fake.audio/George", "fake.audio/Bill"]);
  const everyone = speakers([], designs, READY);
  const [pair, setPair] = useState(openingPair(everyone, null, READY));
  const [lines, setLines] = useState([
    { id: 1, speaker: 0 as const, text: "Vous fermez à quelle heure ?" },
    { id: 2, speaker: 1 as const, text: "Jamais. C’est écrit sur la porte." },
  ] as Parameters<typeof DialogueView>[0]["lines"]);
  const testLine = <TestLine line={line} max={600} disabled={false} onLine={setLine} />;
  return (
    <VoiceStudioView
      available={available}
      chosen={chosen}
      tab={tab}
      onTab={setTab}
      error={error}
      giving={
        giving && (
          <GiveVoice
            characters={[person("arthur-penn", "Arthur Penn"), person("mira", "Mira")]}
            voiced={new Set(["mira"])}
            busy={false}
            onGive={noop}
            onCancel={noop}
          />
        )
      }
      choice={{
        chosenOutputId: chosen?.source_output_id ?? null,
        choosing: null,
        disabled: false,
        srcOf,
        onChoose: (outputId) => {
          const all = [
            ...designs.flatMap((g) => g.outputs),
            ...comparisons.flatMap((g) => g.lines.flatMap((l) => l.output ?? [])),
          ];
          const o = all.find((x) => x.id === outputId);
          if (o)
            setChosen({ ...CHOSEN, id: `item-${o.id}`, source_output_id: o.id, asset: o.asset });
        },
      }}
      ready={
        <ReadyVoicesView
          voices={filterVoices(READY, filters)}
          others={everyone.filter((s) => s.group !== "ready").slice(0, 2)}
          filters={filters}
          onFilters={setFilters}
          picked={picked}
          onToggle={(key) =>
            setPicked((held) =>
              held.includes(key) ? held.filter((k) => k !== key) : [...held, key],
            )
          }
          line={testLine}
          launch={
            <>
              <Launch label="Une réplique de Claude" testId="voice-brief" quiet />
              <Launch label="Comparer ces voix" testId="speak-line" usd={0.03} />
            </>
          }
          comparisons={comparisons}
          disabled={false}
        />
      }
      design={
        <DesignVoicesView
          editorKey="demo"
          description={DESCRIPTION}
          onDescription={noop}
          line={testLine}
          launch={
            <>
              <Launch label="Proposer avec Claude" testId="voice-brief" quiet />
              <Launch label="Concevoir 3 voix" testId="design-voices" usd={0.04} />
            </>
          }
          designs={designs}
          disabled={false}
        />
      }
      dialogue={
        <DialogueView
          speakers={everyone}
          pair={pair}
          onPair={setPair}
          lines={lines}
          onLines={setLines}
          subject=""
          onSubject={noop}
          claude={<Launch label="Écrire avec Claude" testId="write-dialogue" quiet />}
          launch={<Launch label="Dire le dialogue" testId="speak-dialogue" usd={0.02} />}
          dialogues={dialogues}
          redo={() => null}
          disabled={false}
        />
      }
    />
  );
}

export function VoiceStudioDemo() {
  return (
    <div className="flex flex-col gap-4">
      <Demo opening="ready" designs={[DONE]} comparisons={AUDITION} giving />
      <Demo opening="design" designs={[RUNNING, DONE]} chosen={CHOSEN} />
      <Demo opening="design" designs={[FAILED]} error="Plafond du Lab atteint." />
      <Demo opening="dialogue" dialogues={DIALOGUE} />
      <Demo opening="ready" available={false} />
    </div>
  );
}
