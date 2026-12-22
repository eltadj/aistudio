"use client";

import { AudioLines, Check } from "lucide-react";
import { type ReactNode, useState } from "react";
import { AudioPlayer } from "@/components/media/audio-player";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import { Button } from "@/components/ui/button";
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
import type { PromptDoc } from "@studio/ts-types/ir";
import { toApiPromptDoc } from "@/lib/prompt-doc";
import { cn } from "@/lib/utils";
import {
  canDesignVoice,
  chosenVoice,
  defaultLine,
  designBlocked,
  designModels,
  designs as voiceDesigns,
  plainText,
  spokenLine,
  voiceIdOf,
  voiceSpec,
} from "@/lib/voice";
import { LaunchButton } from "../launch-button";
import { NextSlot } from "./next-slot";

const PLAYER_HEIGHT = 40;
/** Designs shown, latest first: older ones stay in the gallery. */
const SHOWN = 3;

function docOf(text: string): PromptDoc {
  return { segments: text ? [{ kind: "text", text }] : [], language: "en" };
}

/** One design: its line, then its previews (skeletons while it runs, the error if it failed). */
function DesignBlock({
  generation,
  chosen,
  choosing,
  disabled,
  srcOf,
  onChoose,
}: {
  generation: Generation;
  chosen: CapsuleItem | null;
  choosing: string | null;
  disabled: boolean;
  srcOf: (assetId: string) => string;
  onChoose: (outputId: string) => void;
}) {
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
          {waiting &&
            Array.from({ length: generation.n_outputs }, (_, i) => (
              <li key={`wait-${i}`} className="flex flex-col gap-1.5" data-testid="voice-waiting">
                <span className="text-xs font-medium">Voix {i + 1}</span>
                <span className="block h-[58px] w-full animate-pulse rounded-card bg-raised motion-reduce:animate-none" />
              </li>
            ))}
          {!waiting &&
            outputs.map((output) => {
              const isChosen = chosen?.source_output_id === output.id;
              const voiceId = voiceIdOf(output);
              return (
                <li
                  key={output.id}
                  data-testid="voice-preview"
                  data-output-id={output.id}
                  data-asset-id={output.asset.id}
                  data-chosen={String(isChosen)}
                  data-voice-id={voiceId ?? undefined}
                  className={cn(
                    "flex flex-col gap-1.5 rounded-card border p-2",
                    isChosen ? "border-approved" : "border-line",
                  )}
                >
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-xs font-medium">Voix {output.index + 1}</span>
                  </div>
                  <AudioPlayer
                    src={srcOf(output.asset.id)}
                    durationMs={output.asset.duration_ms}
                    label={`Voix ${output.index + 1}`}
                    height={PLAYER_HEIGHT}
                    className="p-2"
                  />
                  {isChosen ? (
                    <span
                      className="inline-flex items-center gap-1 self-start text-xs text-approved"
                      data-testid="voice-is-chosen"
                    >
                      <Check aria-hidden="true" className="size-3.5" />
                      Voix choisie
                    </span>
                  ) : (
                    <Button
                      size="sm"
                      variant="outline"
                      className="self-start"
                      data-testid="choose-voice"
                      disabled={disabled || choosing !== null || output.state === "rejected"}
                      onClick={() => onChoose(output.id)}
                    >
                      {choosing === output.id ? "Choix…" : "Choisir cette voix"}
                    </Button>
                  )}
                </li>
              );
            })}
        </ul>
      )}
    </li>
  );
}

/**
 * Step 11, Voix (docs/plan.md 17.7; L1-09, minimal version): the voice's description
 * (Claude's from the profile, or written here), a test line, « Concevoir 3 voix » priced
 * first, the previews to listen to and compare, one chosen: it enters the capsule. The
 * voice can also wait: the bar at the foot goes on without it.
 */
export function VoiceStepView({
  available = true,
  editorKey,
  description,
  onDescription,
  line,
  onLine,
  claude,
  design,
  designs,
  chosen,
  choosing,
  error,
  disabled,
  srcOf,
  onChoose,
}: {
  /** False when no model makes voices here: the step says so and asks for nothing (ST-24). */
  available?: boolean;
  /** Changes when Claude's proposal replaces the description (the editor starts again). */
  editorKey: string;
  description: PromptDoc;
  onDescription: (doc: PromptDoc) => void;
  line: string;
  onLine: (line: string) => void;
  /** « Proposer avec Claude », priced; null without an entity. */
  claude: ReactNode | null;
  /** « Concevoir 3 voix », priced. */
  design: ReactNode;
  designs: readonly Generation[];
  chosen: CapsuleItem | null;
  /** The output being chosen, while the call runs. */
  choosing: string | null;
  error: string | null;
  disabled: boolean;
  srcOf: (assetId: string) => string;
  onChoose: (outputId: string) => void;
}) {
  const shown = designs.slice(0, SHOWN);
  return (
    <section
      aria-label="Voix"
      data-testid="voice-step"
      data-chosen={chosen?.id ?? undefined}
      className="flex flex-col gap-4 rounded-card border border-line bg-panel p-4"
    >
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold">
          Voix{" "}
          {available && (
            <span className="font-normal text-ink-muted">
              · décrire, écouter trois propositions, en choisir une
            </span>
          )}
        </h2>
      </header>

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
            src={srcOf(chosen.asset.id)}
            durationMs={chosen.asset.duration_ms}
            label="Voix choisie"
            height={PLAYER_HEIGHT}
          />
        </div>
      )}

      {!available ? (
        <p
          data-testid="voice-unavailable"
          className="flex items-start gap-2 text-sm text-ink-muted"
        >
          <AudioLines aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span>
            Aucun service de voix n’est branché sur ce studio. Le parcours continue sans voix ; elle
            pourra être ajoutée ici quand la clé ElevenLabs sera enregistrée sur le serveur.
          </span>
        </p>
      ) : (
        <>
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
          <label className="flex flex-col gap-1 text-xs">
            <span className="flex items-baseline justify-between gap-2">
              <span className="font-medium text-ink">Réplique d’essai</span>
              <span className="text-ink-muted tabular-nums" data-testid="voice-line-count">
                {line.length} caractères
              </span>
            </span>
            <input
              data-testid="voice-line"
              value={line}
              maxLength={300}
              disabled={disabled}
              onChange={(event) => onLine(event.target.value)}
              className="h-9 rounded-chip border border-line bg-canvas px-3 text-sm text-ink placeholder:text-ink-muted disabled:opacity-50"
            />
          </label>
          <div className="flex flex-wrap items-center justify-end gap-2">
            {claude}
            <NextSlot when={!chosen && designs.length === 0}>{design}</NextSlot>
          </div>
        </>
      )}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}

      {shown.length === 0 ? (
        available && (
          <p
            data-testid="voice-empty"
            className="flex items-center gap-2 rounded-card border border-dashed border-line p-4 text-sm text-ink-muted"
          >
            <AudioLines aria-hidden="true" className="size-4" />
            Aucune voix encore : décrivez-la, puis lancez la conception.
          </p>
        )
      ) : (
        <ul className="flex flex-col gap-4" aria-label="Conceptions de voix">
          {shown.map((g) => (
            <DesignBlock
              key={g.id}
              generation={g}
              chosen={chosen}
              choosing={choosing}
              disabled={disabled}
              srcOf={srcOf}
              onChoose={onChoose}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

/** The step, connected: profile, estimates, launches and the capsule. */
export function VoiceStep({
  exploration,
  models,
  generations,
  disabled,
}: {
  exploration: Exploration;
  models: readonly Model[];
  generations: readonly Generation[];
  disabled: boolean;
}) {
  const entityId = exploration.entity_id;
  const profiles = useProfiles(entityId);
  const profile = profiles.data?.items[0]?.profile ?? null;
  const [proposal, setProposal] = useState<{ description: string; line: string } | null>(null);
  const [edited, setEdited] = useState<PromptDoc | null>(null);
  const [typedLine, setTypedLine] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<"claude" | "design" | null>(null);
  const [revision, setRevision] = useState(0);

  const initial = docOf(proposal?.description ?? profile?.voice_brief ?? "");
  const doc = edited ?? initial;
  const text = plainText(doc);
  const line = typedLine ?? proposal?.line ?? defaultLine(profile?.name ?? exploration.title);
  const model = designModels(models)[0] ?? null;
  const blocked = designBlocked(model, text, line, disabled);
  const spec = useDebounced(model && !blocked ? voiceSpec(model, text, line) : null);
  const estimate = useEstimate(spec);
  const launch = useLaunch();

  const briefBody = useDebounced(
    entityId
      ? {
          action: "voice_brief" as const,
          entity_id: entityId,
          notes: text,
          mode: exploration.mode,
        }
      : null,
  );
  const briefEstimate = useAssistEstimate(disabled ? null : briefBody);
  const brief = useVoiceBrief();

  const board = useCapsuleBoard(entityId);
  const chosen = chosenVoice(board.data ?? []);
  const choose = useChooseVoice(exploration.id);

  const designs = voiceDesigns(generations);

  const sendDesign = (usd: number | null) =>
    model &&
    !blocked &&
    launch.mutate(
      {
        exploration_id: exploration.id,
        spec_draft: voiceSpec(model, text, line),
        prompt_doc: toApiPromptDoc(doc),
        confirm_usd: usd,
      },
      { onSettled: () => setConfirming(null) },
    );
  const sendBrief = (usd: number | null) =>
    briefBody &&
    brief.mutate(
      { ...briefBody, confirm_usd: usd },
      {
        onSettled: () => setConfirming(null),
        onSuccess: (answer) => {
          setProposal({ description: answer.description, line: answer.sample_text });
          setEdited(null);
          setTypedLine(null);
          setRevision((r) => r + 1);
        },
      },
    );

  const error = launch.isError
    ? launch.error.message
    : brief.isError
      ? brief.error.message
      : choose.isError
        ? choose.error.message
        : null;

  return (
    <VoiceStepView
      available={canDesignVoice(models)}
      editorKey={`${profiles.isSuccess ? "profile" : "wait"}-${revision}`}
      description={initial}
      onDescription={setEdited}
      line={line}
      onLine={setTypedLine}
      claude={
        entityId ? (
          <LaunchButton
            label="Proposer avec Claude"
            quiet
            testId="voice-brief"
            estimate={briefEstimate.data}
            estimating={briefEstimate.isFetching}
            disabledReason={
              disabled
                ? "Exploration archivée."
                : briefEstimate.isError
                  ? briefEstimate.error.message
                  : null
            }
            launching={brief.isPending}
            confirming={confirming === "claude"}
            onRequest={() =>
              briefEstimate.data?.requires_confirmation ? setConfirming("claude") : sendBrief(null)
            }
            onConfirm={(usd) => sendBrief(usd)}
            onCancel={() => setConfirming(null)}
          />
        ) : null
      }
      design={
        <LaunchButton
          label="Concevoir 3 voix"
          quiet={chosen !== null || designs.length > 0}
          testId="design-voices"
          estimate={blocked ? undefined : estimate.data}
          estimating={estimate.isFetching}
          disabledReason={blocked ?? (estimate.isError ? estimate.error.message : null)}
          launching={launch.isPending}
          confirming={confirming === "design"}
          onRequest={() =>
            estimate.data?.requires_confirmation ? setConfirming("design") : sendDesign(null)
          }
          onConfirm={(usd) => sendDesign(usd)}
          onCancel={() => setConfirming(null)}
        />
      }
      designs={designs}
      chosen={chosen}
      choosing={choose.isPending ? (choose.variables ?? null) : null}
      error={error}
      disabled={disabled}
      srcOf={assetContentUrl}
      onChoose={(outputId) => choose.mutate(outputId)}
    />
  );
}
