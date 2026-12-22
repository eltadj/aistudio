"use client";

import { AudioLines, Check } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { AudioPlayer } from "@/components/media/audio-player";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { assetContentUrl } from "@/lib/browser-api";
import type { CapsuleItem } from "@/lib/capsule";
import { useCapsuleBoard } from "@/lib/capsule-queries";
import {
  useAssistEstimate,
  useChooseVoice,
  useProfiles,
  useVoiceBrief,
} from "@/lib/journey-queries";
import type { Exploration, Generation, Model } from "@/lib/lab";
import { useDebounced, useEstimate, useLaunch } from "@/lib/lab-queries";
import { toApiPromptDoc } from "@/lib/prompt-doc";
import { DEFAULT_FILTERS } from "@/lib/library";
import { useLibrary } from "@/lib/queries";
import { toast } from "@/lib/toast";
import {
  canDesignVoice,
  chosenVoice,
  defaultLine,
  designBlocked,
  designModels,
  designs as voiceDesigns,
  hasVoices,
  plainText,
  voiceSpec,
} from "@/lib/voice";
import {
  useLinesEstimate,
  useReadyVoices,
  useSpeakLines,
  useUniverseVoices,
  useVoiceDialogue,
} from "@/lib/voice-queries";
import {
  type DraftLine,
  MAX_LINE_CHARS,
  type Speaker,
  type SpokenGroup,
  type SpokenLine,
  type VoiceFilters,
  dialogueBlocked,
  dialogueLines,
  filterVoices,
  heard,
  openingLines,
  openingPair,
  readySpeaker,
  speakers as allSpeakers,
  spokenGroups,
} from "@/lib/voices";
import type { PromptDoc } from "@studio/ts-types/ir";
import { NextSlot } from "../journey/next-slot";
import { PaidButton } from "../paid-button";
import { DesignVoicesView } from "./design-voices";
import { DialogueView } from "./dialogue";
import { GiveVoice } from "./give-voice";
import { ReadyVoicesView } from "./ready-voices";
import { PLAYER_HEIGHT, TestLine, type VoiceChoice, VoiceChoiceProvider } from "./voice-card";

export type StudioTab = "ready" | "design" | "dialogue";
/** A voice design's line has at most 300 characters at the providers. */
const DESIGN_LINE_CHARS = 300;

/** Voices a journey offers to hear first. */
const FIRST_VOICES = 3;
/** Who a voice can be given to: drafts and canon alike. */
const CHARACTERS = { ...DEFAULT_FILTERS, kind: "character" };

function docOf(text: string): PromptDoc {
  return { segments: text ? [{ kind: "text", text }] : [], language: "en" };
}

/**
 * The voice studio (docs/plan.md, S10; L2-07): the voice in use, then the three ways to find
 * one: ready voices compared on the same line, a voice designed from words, two voices in
 * a dialogue. Listening decides, and only a person chooses.
 */
export function VoiceStudioView({
  available = true,
  chosen,
  tab,
  onTab,
  ready,
  design,
  dialogue,
  giving = null,
  choice,
  error,
}: {
  /** False when no model makes voices here: the studio says so and asks for nothing (ST-24). */
  available?: boolean;
  chosen: CapsuleItem | null;
  tab: StudioTab;
  onTab: (tab: StudioTab) => void;
  /** The content of each tab; null when no model here does it. */
  ready: ReactNode | null;
  design: ReactNode | null;
  dialogue: ReactNode | null;
  /** « À qui donner cette voix ? », once a voice is chosen for nobody. */
  giving?: ReactNode;
  choice: VoiceChoice;
  error: string | null;
}) {
  const tabs = [
    { value: "ready" as const, label: "Voix prêtes", content: ready },
    { value: "design" as const, label: "Concevoir une voix", content: design },
    { value: "dialogue" as const, label: "Dialogue", content: dialogue },
  ].filter((t) => t.content !== null);
  return (
    <VoiceChoiceProvider value={choice}>
      <section
        aria-label="Voix"
        data-testid="voice-step"
        data-chosen={chosen?.id ?? undefined}
        className="flex flex-col gap-4 rounded-card border border-line bg-panel p-4"
      >
        <h2 className="text-sm font-semibold">
          Voix{" "}
          {available && (
            <span className="font-normal text-ink-muted">
              · écouter, comparer sur la même réplique, en choisir une
            </span>
          )}
        </h2>
        {chosen && (
          <div
            data-testid="voice-chosen"
            className="flex flex-col gap-2 rounded-card border border-approved/40 bg-approved/5 p-3"
          >
            <p className="flex items-center gap-1.5 text-xs font-medium text-approved">
              <Check aria-hidden="true" className="size-3.5" />
              Voix choisie : elle fait partie de son identité.
            </p>
            <AudioPlayer
              src={choice.srcOf(chosen.asset.id)}
              durationMs={chosen.asset.duration_ms}
              label="Voix choisie"
              height={PLAYER_HEIGHT}
            />
          </div>
        )}
        {giving}
        {error && (
          <p role="alert" className="text-xs text-danger">
            {error}
          </p>
        )}
        {!available ? (
          <p
            data-testid="voice-unavailable"
            className="flex items-start gap-2 text-sm text-ink-muted"
          >
            <AudioLines aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            <span>
              Aucun service de voix n’est branché sur ce studio. Tout le reste avance sans voix ;
              elle pourra être ajoutée ici dès que la clé fal, celle des images et des vidéos, sera
              enregistrée sur le serveur.
            </span>
          </p>
        ) : (
          <Tabs value={tab} onValueChange={(next) => onTab(next as StudioTab)}>
            <TabsList aria-label="Trouver une voix">
              {tabs.map((t) => (
                <TabsTrigger key={t.value} value={t.value} data-testid={`voice-tab-${t.value}`}>
                  {t.label}
                </TabsTrigger>
              ))}
            </TabsList>
            {tabs.map((t) => (
              <TabsContent key={t.value} value={t.value} className="pt-4">
                {t.content}
              </TabsContent>
            ))}
          </Tabs>
        )}
      </section>
    </VoiceChoiceProvider>
  );
}

/** « Refaire » on one line of a dialogue: its words, the price, and the same voice. */
function RedoLine({
  explorationId,
  group,
  line,
  onClose,
}: {
  explorationId: string;
  group: SpokenGroup;
  line: SpokenLine;
  onClose: () => void;
}) {
  const [text, setText] = useState(line.text);
  const said = text.trim();
  const lines = said
    ? [{ voice: line.voice!, speaker: line.speaker, text: said, index: line.index }]
    : null;
  const body = lines && { set: "dialogue" as const, lines };
  const estimate = useLinesEstimate(explorationId, useDebounced(body));
  const speak = useSpeakLines(explorationId);
  return (
    <div className="flex flex-col gap-2" data-testid="redo-form">
      <input
        aria-label={`Nouvelle réplique ${line.index + 1}`}
        value={text}
        maxLength={MAX_LINE_CHARS}
        onChange={(e) => setText(e.target.value)}
        className="h-9 rounded-chip border border-line bg-canvas px-3 text-sm text-ink"
      />
      <div className="flex items-start justify-end gap-2">
        <button
          type="button"
          onClick={onClose}
          className="h-8 px-2 text-xs text-ink-muted hover:text-ink"
        >
          Annuler
        </button>
        <PaidButton
          label="Redire la réplique"
          testId="redo-launch"
          quiet
          estimate={estimate}
          blocked={said ? null : "Écrivez la réplique."}
          pending={speak.isPending}
          onLaunch={(usd) =>
            body &&
            speak.mutate({ ...body, group_id: group.id, confirm_usd: usd }, { onSuccess: onClose })
          }
        />
      </div>
      {speak.isError && (
        <p role="alert" className="text-xs text-danger">
          {speak.error.message}
        </p>
      )}
    </div>
  );
}

/** The studio, connected: voices, estimates, launches and the capsule. */
export function VoiceStudio({
  exploration,
  models,
  generations,
  disabled,
  guided = false,
}: {
  exploration: Exploration;
  models: readonly Model[];
  generations: readonly Generation[];
  disabled: boolean;
  /** In a journey: the action waited for goes in the bar at the foot. */
  guided?: boolean;
}) {
  const entityId = exploration.entity_id;
  const universeId = exploration.universe_id;
  const profiles = useProfiles(entityId);
  const profile = profiles.data?.items[0]?.profile ?? null;
  const library = useReadyVoices();
  const universeVoices = useUniverseVoices(universeId);
  const board = useCapsuleBoard(entityId);
  const chosen = chosenVoice(board.data ?? []);

  // ---------------------------------------------------------------- the line and the description
  const [proposal, setProposal] = useState<{ description: string; line: string } | null>(null);
  const [edited, setEdited] = useState<PromptDoc | null>(null);
  const [typedLine, setTypedLine] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const initial = docOf(proposal?.description ?? profile?.voice_brief ?? "");
  const doc = edited ?? initial;
  const text = plainText(doc);
  const line =
    typedLine ??
    proposal?.line ??
    defaultLine(profile?.name ?? (entityId ? exploration.title : "personne"));

  const briefBody = useDebounced(
    entityId
      ? { action: "voice_brief" as const, entity_id: entityId, notes: text, mode: exploration.mode }
      : null,
  );
  const briefEstimate = useAssistEstimate(disabled ? null : briefBody);
  const brief = useVoiceBrief();
  const askBrief = (usd: number | null) =>
    briefBody &&
    brief.mutate(
      { ...briefBody, confirm_usd: usd },
      {
        onSuccess: (answer) => {
          setProposal({ description: answer.description, line: answer.sample_text });
          setEdited(null);
          setTypedLine(null);
          setRevision((r) => r + 1);
        },
      },
    );
  const archived = disabled ? "Exploration archivée." : null;
  const claude = (label: string) =>
    entityId && (
      <PaidButton
        label={label}
        quiet
        testId="voice-brief"
        estimate={briefEstimate}
        blocked={archived}
        pending={brief.isPending}
        onLaunch={askBrief}
      />
    );

  // ---------------------------------------------------------------- a designed voice
  const model = designModels(models)[0] ?? null;
  const designed = voiceDesigns(generations);
  const designWhy = designBlocked(model, text, line, disabled);
  const designSpec = useDebounced(model && !designWhy ? voiceSpec(model, text, line) : null);
  const designEstimate = useEstimate(designSpec);
  const launch = useLaunch();

  // ---------------------------------------------------------------- ready voices, compared
  const comparisons = spokenGroups(generations, "audition");
  const wanted = heard(profile?.voice_brief ?? proposal?.description ?? "");
  const [ownFilters, setOwnFilters] = useState<VoiceFilters | null>(null);
  const filters = ownFilters ?? { gender: wanted.gender, age: null };
  const readyVoices = useMemo(() => library.data ?? [], [library.data]);
  const everyone = allSpeakers(universeVoices.data ?? [], designed, readyVoices);
  const others = everyone.filter((s) => s.group !== "ready");
  const shown = filterVoices(readyVoices, filters, wanted.age);
  // A journey opens on the first voices that fit the description, ready to be heard.
  const [ownPicked, setOwnPicked] = useState<string[] | null>(null);
  const picked =
    ownPicked ?? (guided ? shown.slice(0, FIRST_VOICES).map((v) => readySpeaker(v).key) : []);
  const byKey = new Map(everyone.map((s) => [s.key, s]));
  const pickedSpeakers = picked.flatMap((key) => byKey.get(key) ?? []);
  const said = line.trim();
  const auditionWhy =
    archived ??
    (pickedSpeakers.length === 0
      ? "Choisissez au moins une voix."
      : said
        ? null
        : "Écrivez une réplique d’essai.");
  const audition = auditionWhy
    ? null
    : {
        set: "audition" as const,
        lines: pickedSpeakers.map((s) => ({ voice: s.voice, speaker: s.name, text: said })),
      };
  const auditionEstimate = useLinesEstimate(exploration.id, useDebounced(audition));
  const speak = useSpeakLines(exploration.id);

  // ---------------------------------------------------------------- a dialogue
  const dialogues = spokenGroups(generations, "dialogue");
  const [ownPair, setOwnPair] = useState<[string, string] | null>(null);
  const pairKeys = ownPair ?? openingPair(everyone, entityId ?? null, readyVoices);
  const pair = pairKeys && [byKey.get(pairKeys[0]), byKey.get(pairKeys[1])];
  const voices = pair?.[0] && pair[1] ? ([pair[0], pair[1]] as [Speaker, Speaker]) : null;
  const [lines, setLines] = useState<DraftLine[]>(openingLines);
  const [subject, setSubject] = useState("");
  const dialogueWhy = dialogueBlocked(lines, voices, disabled);
  const dialogue =
    voices && !dialogueWhy
      ? { set: "dialogue" as const, lines: dialogueLines(lines, voices) }
      : null;
  const dialogueEstimate = useLinesEstimate(exploration.id, useDebounced(dialogue));
  const speakDialogue = useSpeakLines(exploration.id);
  const writer = useVoiceDialogue();
  const writeBody =
    voices && voices[0].key !== voices[1].key
      ? {
          action: "voice_dialogue" as const,
          universe_id: universeId,
          speakers: voices.map((v) => ({ name: v.name, entity_id: v.entityId })),
          count: Math.max(4, lines.filter((l) => l.text.trim()).length),
          notes: subject,
          mode: exploration.mode,
        }
      : null;
  const writeEstimate = useAssistEstimate(useDebounced(disabled ? null : writeBody));

  // ---------------------------------------------------------------- the choice
  const choose = useChooseVoice(exploration.id);
  const [toGive, setToGive] = useState<string | null>(null);
  const characters = useLibrary(toGive ? universeId : undefined, CHARACTERS);
  const outputs = generations.flatMap((g) => g.outputs);
  const chosenHere =
    chosen?.source_output_id ?? (choose.isSuccess ? (choose.variables?.outputId ?? null) : null);

  const [ownTab, setOwnTab] = useState<StudioTab | null>(null);
  const available = hasVoices(models);
  const canDesign = canDesignVoice(models);
  const hasLibrary = library.isPending || readyVoices.length > 0;
  // Voices were proposed and nothing was compared yet: they are what there is to hear.
  const proposed = designed.length > 0 && comparisons.length === 0;
  const tab = ownTab ?? (hasLibrary && !proposed ? "ready" : "design");
  // The bar asks for the first voices; once there are some, it asks for the choice.
  const asks = guided && !chosen && designed.length === 0 && comparisons.length === 0;
  const calm = guided && !asks;

  const error =
    launch.error ??
    speak.error ??
    speakDialogue.error ??
    brief.error ??
    writer.error ??
    choose.error;

  return (
    <VoiceStudioView
      available={available}
      chosen={chosen}
      tab={tab}
      onTab={setOwnTab}
      error={error?.message ?? null}
      choice={{
        chosenOutputId: chosenHere,
        choosing: choose.isPending ? (choose.variables?.outputId ?? null) : null,
        disabled,
        srcOf: assetContentUrl,
        onChoose: (outputId) => (entityId ? choose.mutate({ outputId }) : setToGive(outputId)),
      }}
      giving={
        toGive && outputs.some((o) => o.id === toGive) ? (
          <GiveVoice
            characters={characters.data?.pages.flatMap((p) => p.items) ?? null}
            voiced={new Set((universeVoices.data ?? []).map((v) => v.entity_id))}
            busy={choose.isPending}
            onGive={(entity) =>
              choose.mutate(
                { outputId: toGive, entityId: entity.id },
                {
                  onSuccess: () => {
                    setToGive(null);
                    toast(`${entity.name} a cette voix.`, "success");
                  },
                },
              )
            }
            onCancel={() => setToGive(null)}
          />
        ) : null
      }
      ready={
        hasLibrary ? (
          <ReadyVoicesView
            voices={shown}
            others={others}
            filters={filters}
            onFilters={setOwnFilters}
            picked={picked}
            onToggle={(key) =>
              setOwnPicked(
                picked.includes(key) ? picked.filter((k) => k !== key) : [...picked, key],
              )
            }
            line={
              <TestLine
                line={line}
                max={MAX_LINE_CHARS}
                disabled={disabled}
                onLine={setTypedLine}
              />
            }
            launch={
              <>
                {claude("Une réplique de Claude")}
                <NextSlot when={asks}>
                  <PaidButton
                    label={pickedSpeakers.length > 1 ? "Comparer ces voix" : "Écouter cette voix"}
                    testId="speak-line"
                    quiet={calm}
                    estimate={auditionEstimate}
                    blocked={auditionWhy}
                    pending={speak.isPending}
                    onLaunch={(usd) => audition && speak.mutate({ ...audition, confirm_usd: usd })}
                  />
                </NextSlot>
              </>
            }
            comparisons={comparisons}
            disabled={disabled}
          />
        ) : null
      }
      design={
        canDesign ? (
          <DesignVoicesView
            editorKey={`${profiles.isSuccess ? "profile" : "wait"}-${revision}`}
            description={doc}
            onDescription={setEdited}
            line={
              <TestLine
                line={line}
                max={DESIGN_LINE_CHARS}
                disabled={disabled}
                onLine={setTypedLine}
              />
            }
            launch={
              <>
                {claude("Proposer avec Claude")}
                <NextSlot when={asks}>
                  <PaidButton
                    label="Concevoir 3 voix"
                    testId="design-voices"
                    quiet={calm}
                    estimate={designEstimate}
                    blocked={designWhy}
                    pending={launch.isPending}
                    onLaunch={(usd) =>
                      model &&
                      !designWhy &&
                      launch.mutate({
                        exploration_id: exploration.id,
                        spec_draft: voiceSpec(model, text, line),
                        prompt_doc: toApiPromptDoc(doc),
                        confirm_usd: usd,
                      })
                    }
                  />
                </NextSlot>
              </>
            }
            designs={designed}
            disabled={disabled}
          />
        ) : null
      }
      dialogue={
        <DialogueView
          speakers={everyone}
          pair={pairKeys}
          onPair={setOwnPair}
          lines={lines}
          onLines={setLines}
          subject={subject}
          onSubject={setSubject}
          disabled={disabled}
          claude={
            <PaidButton
              label="Écrire avec Claude"
              quiet
              testId="write-dialogue"
              estimate={writeEstimate}
              blocked={archived ?? (writeBody ? null : "Choisissez deux voix différentes.")}
              pending={writer.isPending}
              onLaunch={(usd) =>
                writeBody &&
                writer.mutate(
                  { ...writeBody, confirm_usd: usd },
                  {
                    onSuccess: (answer) =>
                      setLines(
                        answer.lines.map((l, i) => ({
                          id: i + 1,
                          speaker: l.speaker === 1 ? 1 : 0,
                          text: l.text,
                        })),
                      ),
                  },
                )
              }
            />
          }
          launch={
            <PaidButton
              label="Dire le dialogue"
              testId="speak-dialogue"
              quiet={guided}
              estimate={dialogueEstimate}
              blocked={dialogueWhy}
              pending={speakDialogue.isPending}
              onLaunch={(usd) =>
                dialogue && speakDialogue.mutate({ ...dialogue, confirm_usd: usd })
              }
            />
          }
          dialogues={dialogues}
          redo={
            disabled
              ? null
              : (spoken, close, group) => (
                  <RedoLine
                    explorationId={exploration.id}
                    group={group}
                    line={spoken}
                    onClose={close}
                  />
                )
          }
        />
      }
    />
  );
}
