"use client";

import { Clapperboard, ListRestart, RefreshCw } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useCallback, useMemo, useState } from "react";
import { useScreenContext } from "@/components/selection-provider";
import { ImageModelButton } from "@/components/lab/studio-model";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type Episode,
  type Storyboard,
  type StoryboardShot,
  isClosed,
  shotNumber,
} from "@/lib/episode";
import {
  useContinuity,
  useContinuityEdit,
  useLaunchStep,
  useStoryboard,
} from "@/lib/episode-queries";
import { assetMedia, isActive } from "@/lib/lab";
import { formatDuration } from "@/lib/media";
import type { SelectedItem } from "@/lib/selection";
import { useViewer } from "@/lib/viewer";
import { ChangeRequest } from "./change-request";
import { BoardCheck } from "./board-check";
import { ContinuityPanel, ShotContinuity } from "./continuity-sheet";
import { Findings } from "./findings";
import { ShotCard } from "./shot-card";
import { ShotInspector } from "./shot-inspector";

/** The images and voices put end to end: what the person judges at gate 2. */
export function Animatic({
  film,
  current,
  aspect,
  src,
}: {
  film: NonNullable<Storyboard["animatic"]>;
  /** It is the one of the storyboard as it is now. */
  current: boolean;
  aspect: string;
  src?: string;
}) {
  return (
    <section
      aria-label="Animatique"
      data-testid="animatic"
      data-asset-id={film.id}
      data-current={current}
      className="flex flex-wrap items-center gap-6 rounded-card bg-panel p-4"
    >
      <video
        controls
        playsInline
        preload="metadata"
        src={src ?? assetContentUrl(film.id)}
        style={{ aspectRatio: aspect }}
        className="h-96 max-w-full rounded-chip bg-canvas"
      />
      <div className="flex min-w-52 flex-1 flex-col gap-1">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Clapperboard aria-hidden="true" className="size-5" />
          Animatique
        </h2>
        <p className="text-sm text-ink-muted tabular-nums">{formatDuration(film.duration_ms)}</p>
        <p className="max-w-prose text-sm text-ink-muted">
          {current
            ? "Les images et les voix, au rythme de l’épisode. C’est le moment de changer un plan : ici, une image coûte quelques centimes."
            : "Le storyboard a changé depuis : une nouvelle version se prépare dès que ses images sont là."}
        </p>
      </div>
    </section>
  );
}

/** A shot as Claude's context: its number and its image. */
export function shotSelection(shot: StoryboardShot): SelectedItem {
  const image = shot.image;
  return {
    kind: "shot",
    id: shot.id,
    label: `Plan ${shotNumber(shot.key)}`,
    thumbUrl: image ? assetContentUrl(image.thumbnail_asset_id ?? image.id) : null,
    ratio: image?.width && image.height ? image.width / image.height : null,
  };
}

/** Tab « Storyboard » (gate 2): the shots, the one picked in full, and the animatic. */
export function StoryboardTab({
  episode,
  universeSlug,
}: {
  episode: Episode;
  universeSlug: string | null;
}) {
  const query = useStoryboard(episode.id, true);
  const continuity = useContinuity(episode.id);
  const editSheet = useContinuityEdit(episode.id);
  const redraw = useLaunchStep(episode.id);
  // A link may name the shot to show (`?shot=`); a click then says another.
  const asked = useSearchParams().get("shot");
  const [picked, setPicked] = useState<string | null>(asked);
  const board = query.data;
  const shots = useMemo(() => board?.shots ?? [], [board]);
  const selected = shots.find((s) => s.id === picked) ?? shots[0] ?? null;
  const drawn = useMemo(
    () =>
      shots.flatMap((s) =>
        s.image ? [{ ...assetMedia(s.image, `Plan ${shotNumber(s.key)}`), id: s.id }] : [],
      ),
    [shots],
  );
  const open = useViewer(drawn);
  const openShot = useCallback(
    (id: string) =>
      open(
        Math.max(
          0,
          drawn.findIndex((d) => d.id === id),
        ),
      ),
    [open, drawn],
  );
  const aspect = episode.aspect.replace(":", " / ");
  // The shot shown in full is what « ce plan » means to Claude.
  useScreenContext(selected ? [shotSelection(selected)] : []);
  const readOnly = isClosed(episode);
  const stale = shots
    .filter(
      (s) => s.image && !s.fresh && !(s.job && isActive({ status: s.job.status as "running" })),
    )
    .map((s) => s.id);

  if (episode.doing === "shots" || query.isPending) {
    return (
      <div
        role="status"
        aria-label={episode.doing === "shots" ? "Découpage en cours" : "Chargement du storyboard"}
        data-testid="storyboard-skeleton"
        className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-3"
      >
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className="flex flex-col gap-2 rounded-card bg-panel p-2">
            <div style={{ aspectRatio: aspect }} className="animate-pulse rounded-chip bg-raised" />
            <div className="h-3 w-2/3 animate-pulse rounded-chip bg-raised" />
          </div>
        ))}
      </div>
    );
  }
  if (query.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Le storyboard ne se charge pas : {query.error.message}{" "}
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Réessayer
        </Button>
      </p>
    );
  }
  if (!board || !episode.drawn || shots.length === 0) {
    return (
      <p className="max-w-prose text-sm text-ink-muted" data-testid="storyboard-empty">
        Le script a changé : il reste à le découper en plans.
      </p>
    );
  }
  const check = (
    <BoardCheck
      key="check"
      episode={episode}
      continuity={continuity.data}
      shots={shots}
      universeSlug={universeSlug}
      readOnly={readOnly}
      onShot={(key) => setPicked(shots.find((s) => s.key === key)?.id ?? null)}
    />
  );
  const film = board.animatic && (
    <Animatic key="film" film={board.animatic} current={board.animatic_current} aspect={aspect} />
  );
  // What the episode waits for comes first.
  const answers = episode.waits === "contradictions" || episode.waits === "board_check";
  return (
    <div className="flex flex-col gap-5">
      {answers ? [check, film] : [film, check]}
      <ContinuityPanel
        episode={episode}
        continuity={continuity.data}
        shots={shots}
        universeSlug={universeSlug}
        readOnly={readOnly}
        onShot={(key) => setPicked(shots.find((s) => s.key === key)?.id ?? null)}
      />
      <Findings findings={board.findings} label="Remarques sur le découpage" />
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <section aria-label="Plans" className="flex min-w-0 flex-col gap-2">
          <div className="flex items-center justify-between gap-3">
            <h2 className="mr-auto text-sm font-semibold">
              {shots.length} plan{shots.length > 1 ? "s" : ""}
            </h2>
            {!readOnly && <ImageModelButton />}
            {!readOnly && stale.length > 1 && (
              <ChangeRequest
                episodeId={episode.id}
                step="storyboard"
                shots={stale}
                title={`Refaire les ${stale.length} images dépassées ?`}
                hint="Leur plan, ou la fiche de continuité, a changé depuis qu’elles sont dessinées."
                placeholder="Laissez vide pour les refaire telles que décrites."
                label="Refaire ces images"
                testId="redraw-stale"
                optional
                pending={redraw.isPending}
                error={redraw.error?.message ?? null}
                onLaunch={(note, usd, done) =>
                  redraw.mutate(
                    { step: "storyboard", shots: stale, note, usd },
                    { onSuccess: done },
                  )
                }
                trigger={
                  <>
                    <RefreshCw aria-hidden="true" />
                    {stale.length} images dépassées
                  </>
                }
              />
            )}
            {!readOnly && (
              <ChangeRequest
                episodeId={episode.id}
                step="shots"
                title="Que changer dans le découpage ?"
                placeholder="Plus de gros plans, un plan de moins à la fin…"
                label="Refaire le découpage"
                testId="redo-shots"
                pending={redraw.isPending}
                error={redraw.error?.message ?? null}
                onLaunch={(note, usd, done) =>
                  redraw.mutate({ step: "shots", note, usd }, { onSuccess: done })
                }
                trigger={
                  <>
                    <ListRestart aria-hidden="true" />
                    Revoir le découpage
                  </>
                }
              />
            )}
          </div>
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-3">
            {shots.map((s) => (
              <li key={s.id}>
                <ShotCard
                  shot={s}
                  aspect={aspect}
                  selected={s.id === selected?.id}
                  onSelect={() => setPicked(s.id)}
                />
              </li>
            ))}
          </ul>
        </section>
        {selected && (
          <div className="lg:sticky lg:top-0">
            <ShotInspector
              key={selected.id}
              episodeId={episode.id}
              universeSlug={universeSlug}
              shot={selected}
              lengths={board.lengths}
              readOnly={readOnly}
              onOpen={() => openShot(selected.id)}
              continuity={
                <ShotContinuity
                  shotKey={selected.key}
                  continuity={continuity.data}
                  readOnly={readOnly}
                  pending={editSheet.isPending}
                  onChange={(changes) => editSheet.mutate({ sheet: changes })}
                />
              }
            />
          </div>
        )}
      </div>
    </div>
  );
}
