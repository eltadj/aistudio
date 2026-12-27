"use client";

import { CirclePause, TriangleAlert } from "lucide-react";
import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { DistributionBar, DistributionTab } from "@/components/distribution/distribution-tab";
import { useFrame } from "@/components/frame/frame-provider";
import { NextSlotProvider } from "@/components/lab/journey/next-slot";
import { useScreenContext } from "@/components/selection-provider";
import { Button } from "@/components/ui/button";
import {
  type Episode,
  type EpisodeTab,
  type Story,
  draftOf,
  episodeNext,
  isClosed,
  readyTakes,
  tabOf,
  tabOpen,
  workTab,
} from "@/lib/episode";
import {
  useClips,
  useEpisode,
  useEpisodeAction,
  useEpisodeCosts,
  useUpdateEpisode,
} from "@/lib/episode-queries";
import { useUniverses } from "@/lib/queries";
import { replaceUrl } from "@/lib/url";
import { ClipsTab } from "./clips-tab";
import { EpisodeBar } from "./episode-bar";
import { EpisodeHeader } from "./episode-header";
import { ExportTab } from "./export-tab";
import { MontageTab } from "./montage-tab";
import { ScriptTab } from "./script-tab";
import { StoryboardTab } from "./storyboard-tab";

/** What stopped the episode, in the creator's words. */
export function EpisodeProblem({ problem }: { problem: NonNullable<Episode["problem"]> }) {
  return (
    <div
      role="alert"
      data-testid="episode-problem"
      data-code={problem.code}
      className="flex items-start gap-3 rounded-card bg-danger-soft px-4 py-3 text-sm"
    >
      <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-danger" />
      <div className="flex min-w-0 flex-col gap-0.5">
        <p className="font-semibold">{problem.title ?? problem.message}</p>
        {problem.hint && <p className="text-ink-muted">{problem.hint}</p>}
        {problem.title && problem.message !== problem.title && (
          <details className="text-xs text-ink-muted">
            <summary className="cursor-pointer">Détails techniques</summary>
            <p className="mt-1 break-words">{problem.message}</p>
          </details>
        )}
      </div>
    </div>
  );
}

/**
 * S14 Episode (docs/plan.md 17.5; M5-08, M8): script, storyboard, clips, montage, files. The tab lives in the URL
 * and starts where the work is; the bar at the foot says what is done and the one next action.
 */
export function EpisodeScreen({ episodeId }: { episodeId: string }) {
  const query = useEpisode(episodeId);
  const episode = query.data;
  if (query.isError && !episode) {
    return (
      <div className="flex flex-col items-start gap-3 p-8">
        <h1 className="text-xl font-semibold">Cet épisode ne s’ouvre pas</h1>
        <p role="alert" className="text-sm text-danger">
          {query.error.message}
        </p>
        <Button variant="outline" onClick={() => void query.refetch()}>
          Réessayer
        </Button>
      </div>
    );
  }
  if (!episode) {
    return (
      <div role="status" aria-label="Chargement de l’épisode" className="flex flex-col gap-4 p-8">
        <div className="h-8 w-80 animate-pulse rounded-chip bg-panel" />
        <div className="h-64 max-w-4xl animate-pulse rounded-card bg-panel" />
      </div>
    );
  }
  return <EpisodeWorkspace episode={episode} />;
}

function except(all: Readonly<Record<string, Story>>, key: string): Record<string, Story> {
  return Object.fromEntries(Object.entries(all).filter(([k]) => k !== key));
}

function EpisodeWorkspace({ episode }: { episode: Episode }) {
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const universes = useUniverses();
  const universe = universes.data?.find((u) => u.id === episode.universe_id) ?? null;
  const { universe: current, chooseUniverse, setModeContext } = useFrame();
  const slug = universe?.slug ?? null;
  // An episode says which universe is on screen: the rail and the mentions follow it.
  useEffect(() => {
    if (slug && slug !== current) chooseUniverse(slug);
  }, [slug, current, chooseUniverse]);

  const asked = tabOf(search, episode);
  const tab = tabOpen(asked, episode) ? asked : workTab(episode);
  useScreenContext(["storyboard", "montage"].includes(tab) ? null : []); // there, the shot shown
  const goTo = (next: EpisodeTab) => {
    const params = new URLSearchParams(search);
    params.set("tab", next);
    replaceUrl(`${pathname}?${params.toString()}`);
  };

  const update = useUpdateEpisode(episode.id);
  const act = useEpisodeAction(episode.id);
  const costs = useEpisodeCosts(episode.id, episode.drawn);
  const filming = tabOpen("clips", episode);
  const clips = useClips(episode.id, filming);

  const changeMode = update.mutate;
  const { id, title, mode } = episode;
  const closed = isClosed(episode);
  useEffect(() => {
    if (closed) return;
    setModeContext({
      kind: "episode",
      id,
      name: title,
      view: tab,
      mode,
      conducts: true,
      onChange: (next) => changeMode({ mode: next }),
    });
    return () => setModeContext(null);
  }, [id, title, mode, tab, closed, changeMode, setModeContext]);

  // Another script than the one being corrected (Claude's, taken from the panel) sets the
  // corrections aside instead of being overwritten by them.
  const saved = useMemo(() => JSON.stringify(episode.story), [episode.story]);
  const [edits, setEdits] = useState<Readonly<Record<string, Story>>>({}); // by script corrected
  const draft = edits[saved] ?? null;
  const aside = Object.entries(edits).find(([of]) => of !== saved)?.[1] ?? null;
  const keepOnly = (story: Story | null) => setEdits(story ? { [saved]: story } : {});
  const forget = () => setEdits((all) => except(all, saved));
  // Corrections given up: the editors start again from the script saved.
  const [given, setGiven] = useState(0);
  const [typed, setTyped] = useState<string | null>(null);
  const intent = typed ?? episode.intent;
  const ready = readyTakes(clips.data).map((t) => t.id);
  const next = episodeNext(episode, ready.length);
  const editable = tab === "script" ? draft : null;
  const anotherHref = slug ? `/u/${slug}/production?new=1` : "/";
  return (
    <NextSlotProvider>
      <div
        className="flex h-full min-h-0 flex-col"
        data-testid="episode"
        data-status={episode.status}
      >
        <EpisodeHeader
          episode={episode}
          universeSlug={slug}
          tab={tab}
          costs={costs.data}
          pending={update.isPending || act.isPending}
          error={update.error?.message ?? act.error?.message ?? null}
          onTab={goTo}
          onBudget={(budget_usd) => update.mutate({ budget_usd })}
          onAbandon={() => act.mutate("abandon")}
        />
        <div
          // Another tab starts at its top.
          key={tab}
          tabIndex={0}
          aria-label="Travail en cours"
          role="region"
          className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-6 pt-1 pb-6 outline-none"
        >
          {episode.problem && !episode.doing && <EpisodeProblem problem={episode.problem} />}
          {episode.paused && !closed && (
            <p
              className="flex items-center gap-2 text-sm text-candidate"
              data-testid="episode-paused"
            >
              <CirclePause aria-hidden="true" className="size-4" />
              En pause : rien de nouveau ne part tant que vous n’avez pas repris.
            </p>
          )}
          {tab === "script" && aside && (
            <div
              role="status"
              data-testid="edits-aside"
              className="flex max-w-4xl flex-wrap items-center gap-2 text-sm text-candidate"
            >
              <p className="min-w-0 flex-1">
                Le script a changé. Vos corrections non enregistrées portaient sur le précédent.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  keepOnly(aside);
                  setGiven((n) => n + 1);
                }}
              >
                Revenir à mes corrections
              </Button>
              <Button variant="ghost" size="sm" onClick={() => keepOnly(draft)}>
                Les oublier
              </Button>
            </div>
          )}
          {tab === "script" && (
            <ScriptTab
              episode={episode}
              universeId={episode.universe_id}
              story={draft ?? episode.story}
              version={`${given}-${saved}`}
              intent={intent}
              onIntent={setTyped}
              onEdit={(edit) => {
                const story = episode.story;
                if (!story) return;
                setEdits((all) => {
                  const next = draftOf(story, edit(all[saved] ?? story));
                  return next ? { ...all, [saved]: next } : except(all, saved);
                });
              }}
            />
          )}
          {tab === "storyboard" && <StoryboardTab episode={episode} universeSlug={slug} />}
          {tab === "clips" && <ClipsTab episode={episode} />}
          {tab === "montage" && <MontageTab episode={episode} />}
          {tab === "export" && <ExportTab episode={episode} />}
          {tab === "distribution" && (
            <DistributionTab episode={episode} anotherHref={anotherHref} />
          )}
        </div>
        {tab === "distribution" ? (
          <DistributionBar episodeId={episode.id} />
        ) : (
          <EpisodeBar
            episode={episode}
            next={next}
            tab={tab}
            draft={editable}
            intent={intent}
            ready={ready}
            anotherHref={anotherHref}
            onTab={goTo}
            onSaved={forget}
            onDiscard={() => {
              forget();
              setGiven((n) => n + 1);
            }}
          />
        )}
      </div>
    </NextSlotProvider>
  );
}
