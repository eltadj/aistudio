"use client";

import { Pause, PencilLine, Square } from "lucide-react";
import Link from "next/link";
import { NextBar } from "@/components/lab/journey/journey-rail";
import { NextButton, NextSlot } from "@/components/lab/journey/next-slot";
import { PaidButton } from "@/components/lab/paid-button";
import { Button } from "@/components/ui/button";
import {
  type Episode,
  type EpisodeNext,
  type EpisodeTab,
  type Story,
  isClosed,
  checks,
  makes,
  storyProblem,
} from "@/lib/episode";
import {
  useDecideGate,
  useEpisodeAction,
  useLaunchStep,
  useReviewTakes,
  useSaveScript,
  useStepEstimate,
  useUpdateEpisode,
} from "@/lib/episode-queries";
import { ChangeRequest } from "./change-request";

const VIEW: Record<EpisodeTab, string> = {
  script: "Voir le script",
  storyboard: "Voir le storyboard",
  clips: "Voir les clips",
  montage: "Voir le montage",
  export: "Voir les fichiers",
  distribution: "Voir la diffusion",
};

/**
 * The bar at the foot of an episode: where it is, and the one thing to do next, priced when it
 * is paid. A gate is a decision taken here; what is under way can be paused or stopped.
 */
export function EpisodeBar({
  episode,
  next,
  tab,
  draft,
  intent,
  ready,
  anotherHref,
  onTab,
  onSaved,
  onDiscard,
}: {
  episode: Episode;
  next: EpisodeNext;
  tab: EpisodeTab;
  /** The script being edited and not saved, or null. */
  draft: Story | null;
  /** The idea as it is on screen. */
  intent: string;
  /** Takes to keep in one gesture. */
  ready: readonly string[];
  /** Where the next episode starts. */
  anotherHref: string;
  onTab: (tab: EpisodeTab) => void;
  onSaved: () => void;
  onDiscard: () => void;
}) {
  const update = useUpdateEpisode(episode.id);
  const launch = useLaunchStep(episode.id);
  const decide = useDecideGate(episode.id);
  const act = useEpisodeAction(episode.id);
  const save = useSaveScript(episode.id);
  const review = useReviewTakes();

  const here = tab === next.tab;
  const editing = draft !== null;
  const { action } = next;
  // Approving the script has Claude cut it into shots at once: the price of that is said.
  const priced =
    here && !editing && action
      ? action.kind === "launch"
        ? { step: action.step }
        : action.kind === "approve" && action.gate === "script"
          ? { step: "shots" as const }
          : null
      : null;
  const estimate = useStepEstimate(episode.id, priced);
  const problem = draft ? storyProblem(draft) : null;
  const busy =
    update.isPending || launch.isPending || decide.isPending || act.isPending || review.isPending;
  const error =
    save.error ?? launch.error ?? decide.error ?? act.error ?? update.error ?? review.error;
  const idea = intent.trim();

  const start = async (usd: number | null) => {
    if (action?.kind === "approve") {
      decide.mutate({ gate: action.gate, usd });
      return;
    }
    if (action?.kind !== "launch") return;
    if (action.step === "script" && idea !== episode.intent) {
      await update.mutateAsync({ intent: idea });
    }
    launch.mutate({ step: action.step, usd });
  };

  const said =
    priced && estimate.data && action?.kind === "launch" && makes(estimate.data)
      ? [
          `${makes(estimate.data)[0]!.toUpperCase()}${makes(estimate.data).slice(1)}.`,
          checks(estimate.data, action.step),
          next.left,
        ]
          .filter(Boolean)
          .join(" ")
      : next.left;
  const rewritable = tab === "script" && episode.story !== null && !isClosed(episode);
  return (
    <>
      {error && (
        <p role="alert" className="shrink-0 px-6 pb-2 text-sm text-danger">
          {error.message}
        </p>
      )}
      <NextBar
        next={
          editing
            ? {
                done: "Vos corrections ne sont pas encore enregistrées",
                left: problem ?? "Le script repasse en relecture, avec ce qu’il change au canon.",
              }
            : {
                done: next.done,
                left: said,
                action:
                  !here && (action || next.working)
                    ? {
                        label: VIEW[next.tab],
                        onClick: () => onTab(next.tab),
                        testId: "episode-go",
                      }
                    : undefined,
              }
        }
      >
        {!editing && next.working && (
          <>
            <Button
              variant="ghost"
              disabled={busy}
              data-testid="pause-episode"
              title="Ce qui est parti se termine, rien d’autre ne commence"
              onClick={() => update.mutate({ paused: true })}
            >
              <Pause aria-hidden="true" />
              Pause
            </Button>
            <Button
              variant="ghost"
              disabled={busy}
              data-testid="stop-episode"
              title="Arrêter aussi ce qui est parti"
              onClick={() => act.mutate("cancel")}
            >
              <Square aria-hidden="true" />
              Arrêter
            </Button>
          </>
        )}
        {!editing && !next.working && rewritable && (
          <ChangeRequest
            episodeId={episode.id}
            step="script"
            title="Que changer dans le script ?"
            placeholder="Une fin plus drôle, moins de dialogue dans la scène 2…"
            label="Réécrire"
            testId="rewrite-script"
            pending={decide.isPending || launch.isPending}
            error={null}
            onLaunch={(note, usd, done) =>
              episode.status === "script_review"
                ? decide.mutate({ gate: "script", note, usd }, { onSuccess: done })
                : launch.mutate({ step: "script", note, usd }, { onSuccess: done })
            }
            trigger={
              <>
                <PencilLine aria-hidden="true" />
                Demander une réécriture
              </>
            }
          />
        )}
      </NextBar>
      {editing ? (
        <NextSlot>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={onDiscard} disabled={save.isPending}>
              Annuler
            </Button>
            <NextButton
              data-testid="save-script"
              disabled={problem !== null || save.isPending}
              onClick={() => save.mutate(draft, { onSuccess: onSaved })}
            >
              {save.isPending ? "Enregistrement…" : "Enregistrer le script"}
            </NextButton>
          </div>
        </NextSlot>
      ) : (
        here &&
        action && (
          <NextSlot>
            {priced ? (
              <PaidButton
                label={action.label}
                testId="episode-action"
                estimate={estimate}
                blocked={
                  action.kind === "launch" && action.step === "script" && !idea
                    ? "Dites d’abord ce qui se passe"
                    : null
                }
                pending={busy}
                onLaunch={(usd) => void start(usd).catch(() => undefined)}
              />
            ) : action.kind === "distribute" ? (
              <div className="flex items-center gap-2">
                <Button asChild variant="ghost">
                  <Link href={anotherHref} data-testid="episode-another">
                    Créer l’épisode suivant
                  </Link>
                </Button>
                <NextButton data-testid="episode-distribute" onClick={() => onTab("distribution")}>
                  {action.label}
                </NextButton>
              </div>
            ) : (
              <div className="flex items-center gap-3">
                <span className="text-xs text-ink-muted">Gratuit</span>
                <NextButton
                  data-testid="episode-action"
                  disabled={busy}
                  onClick={() => {
                    if (action.kind === "approve") decide.mutate({ gate: action.gate });
                    else if (action.kind === "keep")
                      review.mutate({ takeIds: [...ready], verdict: "accept" });
                    else if (action.kind === "resume") update.mutate({ paused: false });
                    else act.mutate("retry");
                  }}
                >
                  {action.label}
                </NextButton>
              </div>
            )}
          </NextSlot>
        )
      )}
    </>
  );
}
