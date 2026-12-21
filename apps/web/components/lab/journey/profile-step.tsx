"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import { ArrowRight, Pencil } from "lucide-react";
import { useState } from "react";
import { PromptView } from "@/components/prompt/prompt-view";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { journeySubject, type Profile } from "@/lib/journey";
import {
  type StructureBody,
  useApplyProfile,
  useAssistEstimate,
  useProfiles,
  useStructureProfile,
} from "@/lib/journey-queries";
import type { Exploration } from "@/lib/lab";
import { emptyPromptDoc, isEmptyPrompt, toApiPromptDoc } from "@/lib/prompt-doc";
import { LaunchButton } from "../launch-button";
import { ProfileCard } from "./profile-card";

interface Proposal {
  profile: Profile;
  names: string[];
  costUsd: number;
  /** Remounts the card on each new proposal. */
  key: string;
}

/**
 * Step 3, Structurer (docs/plan.md 17.7): the description on the left, Claude's proposal on
 * the right. « Structurer avec Claude » shows its estimate first; nothing is saved until
 * « Appliquer », which writes a profile revision, renames the draft and opens Concepts.
 */
export function ProfileStep({
  exploration,
  disabled,
  onEditDescription,
  onApplied,
}: {
  exploration: Exploration;
  disabled: boolean;
  onEditDescription: () => void;
  onApplied: () => void;
}) {
  const entityId = exploration.entity_id;
  const profiles = useProfiles(entityId);
  const latest = profiles.data?.items[0];
  const applied = latest && latest.revision > 1 ? latest : null;
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [slugKept, setSlugKept] = useState(false);

  const description = (exploration.brief.prompt as PromptDoc | undefined) ?? emptyPromptDoc("fr");
  const images = exploration.brief.asset_ids ?? [];
  const body: StructureBody | null = entityId
    ? {
        action: "structure_profile",
        entity_id: entityId,
        description: toApiPromptDoc(description),
        asset_ids: images,
        mode: exploration.mode,
      }
    : null;
  const estimate = useAssistEstimate(disabled ? null : body);
  const structure = useStructureProfile();
  const apply = useApplyProfile(entityId, exploration.id);

  const run = (confirmUsd: number | null) =>
    body &&
    structure.mutate(
      { ...body, confirm_usd: confirmUsd },
      {
        onSettled: () => setConfirming(false),
        onSuccess: (out) =>
          setProposal({
            profile: out.profile,
            names: out.names,
            costUsd: out.cost_usd,
            key: out.trace_id,
          }),
      },
    );
  const empty = isEmptyPrompt(description) && images.length === 0;
  const reason = !entityId
    ? `Cette exploration n’a pas de brouillon (${journeySubject(exploration.kind)}).`
    : disabled
      ? "Exploration archivée : restaurez-la pour continuer."
      : empty
        ? `Décrivez ${journeySubject(exploration.kind)} ou importez une image d’abord.`
        : estimate.isError
          ? estimate.error.message
          : null;
  const structureButton = (label: string) => (
    <LaunchButton
      label={label}
      testId="structure"
      estimate={estimate.data}
      estimating={estimate.isFetching}
      disabledReason={reason}
      launching={structure.isPending}
      confirming={confirming}
      onRequest={() => (estimate.data?.requires_confirmation ? setConfirming(true) : run(null))}
      onConfirm={(usd) => run(usd)}
      onCancel={() => setConfirming(false)}
    />
  );
  const onApply = (profile: Profile) =>
    apply.mutate(profile, {
      onSuccess: (result) => {
        setProposal(null);
        setSlugKept(result.slugKept);
        onApplied();
      },
    });

  return (
    <div
      className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]"
      data-testid="profile-step"
    >
      <section
        aria-label="Votre description"
        className="flex flex-col gap-3 self-start rounded-card border border-line bg-panel p-4"
      >
        <header className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">3 · Votre description</h2>
          <Button variant="ghost" size="sm" onClick={onEditDescription}>
            <Pencil aria-hidden="true" />
            Modifier
          </Button>
        </header>
        {isEmptyPrompt(description) ? (
          <p className="text-sm text-ink-muted">Pas encore de description.</p>
        ) : (
          <PromptView prompt={description} />
        )}
        {images.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label="Images importées">
            {images.map((id) => (
              <li key={id}>
                <Thumb
                  src={assetContentUrl(id)}
                  alt="Image importée"
                  seed={id}
                  className="size-14"
                />
              </li>
            ))}
          </ul>
        )}
      </section>
      <div className="flex flex-col gap-3">
        {proposal ? (
          <ProfileCard
            key={proposal.key}
            profile={proposal.profile}
            names={proposal.names}
            origin="claude"
            costUsd={proposal.costUsd}
            applying={apply.isPending}
            disabled={disabled}
            onApply={onApply}
            onIgnore={() => setProposal(null)}
            regenerate={structureButton("Régénérer")}
          />
        ) : applied ? (
          <>
            <ProfileCard
              key={applied.id}
              profile={applied.profile}
              names={[]}
              origin="saved"
              costUsd={null}
              applying={apply.isPending}
              disabled={disabled}
              onApply={onApply}
              regenerate={structureButton("Restructurer avec Claude")}
            />
            <Button variant="outline" className="self-end" onClick={onApplied}>
              Continuer vers les concepts
              <ArrowRight aria-hidden="true" />
            </Button>
          </>
        ) : (
          <section
            aria-label="Proposition de Claude"
            className="flex flex-col items-start gap-3 rounded-card border border-dashed border-claude/60 bg-claude-soft/20 p-4"
          >
            <h3 className="text-sm font-semibold text-claude-ink">Proposition de Claude</h3>
            <p className="text-sm text-ink-muted">
              Claude lit la description et les images, puis propose un nom, une logline, le noyau
              d’identité (silhouette, visage, palette), la surface, les interdits, des tags et le
              prompt de génération en anglais. Rien n’est enregistré avant « Appliquer ».
            </p>
            {structureButton("Structurer avec Claude")}
          </section>
        )}
        {slugKept && !proposal && (
          <p role="status" className="text-xs text-ink-muted">
            Ce nom est déjà pris dans l’univers : l’identifiant provisoire est gardé.
          </p>
        )}
        {(structure.isError || apply.isError || profiles.isError) && (
          <p role="alert" className="text-xs text-danger">
            {structure.error?.message ?? apply.error?.message ?? profiles.error?.message}
          </p>
        )}
      </div>
    </div>
  );
}
