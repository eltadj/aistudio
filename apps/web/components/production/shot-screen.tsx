"use client";

import {
  ArrowLeft,
  Check,
  ChevronLeft,
  ChevronRight,
  FlaskConical,
  MessageSquareWarning,
  RefreshCw,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { LineageFold, Origin } from "@/components/lab/origin";
import { VideoModelButton } from "@/components/lab/studio-model";
import { MediaCard } from "@/components/media/media-card";
import { Zoomable } from "@/components/media/zoomable";
import { useScreenContext } from "@/components/selection-provider";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type Clip,
  type Episode,
  type StoryboardShot,
  type Take,
  clipName,
  episodeHref,
  isClosed,
  seconds,
  shotHref,
  shotNumber,
  shownTake,
  remadeBy,
  startsFrom,
  takeWorking,
  theClip,
} from "@/lib/episode";
import {
  useClips,
  useEpisode,
  useJudgeDefect,
  useLaunchStep,
  useReviewTakes,
  useSetReferences,
  useShotToLab,
  useStoryboard,
  useTakeReading,
} from "@/lib/episode-queries";
import { assetMedia } from "@/lib/lab";
import { useGeneration } from "@/lib/lab-queries";
import type { MediaItem } from "@/lib/media";
import { isClean, isNotable } from "@/lib/quality";
import { useUniverses } from "@/lib/queries";
import { takeFilms, takeNumber } from "@/lib/reading";
import { REF_ROLE_LABELS } from "@/lib/refs";
import { replaceUrl } from "@/lib/url";
import { useViewer } from "@/lib/viewer";
import { AdoptVideo } from "./adopt-video";
import { ChangeRequest } from "./change-request";
import { NextTake } from "./next-take";
import { RepairTake } from "./repair-take";
import { ShotLines } from "./shot-inspector";
import { ShotReferences } from "./shot-references";
import { shotSelection } from "./storyboard-tab";
import { LookedAt, TakeColumn, sharedWith } from "./take-column";

/**
 * S15 Shot (docs/plan.md 17.5; M7-03): the takes of a shot side by side, each with its defects
 * and its likeness on its own time; how the one picked was made; what the next one starts from.
 */
export function ShotScreen({ episodeId, shotId }: { episodeId: string; shotId: string }) {
  const episode = useEpisode(episodeId);
  const board = useStoryboard(episodeId, true);
  const clips = useClips(episodeId, true);
  const failed = [episode, board, clips].find((q) => q.isError && !q.data);
  const shot = board.data?.shots.find((s) => s.id === shotId);
  if (failed || (board.data && !shot)) {
    return (
      <div className="flex flex-col items-start gap-3 p-8">
        <h1 className="text-xl font-semibold">Ce plan ne s’ouvre pas</h1>
        <p role="alert" className="text-sm text-danger">
          {failed?.error?.message ?? "Il n’est plus dans le storyboard de cet épisode."}
        </p>
        <Button asChild variant="outline">
          <Link href={`${episodeHref(episodeId)}?tab=storyboard`}>Voir le storyboard</Link>
        </Button>
      </div>
    );
  }
  if (!episode.data || !board.data || !shot || !clips.data) {
    return (
      <div role="status" aria-label="Chargement du plan" className="flex flex-col gap-4 p-8">
        <div className="h-8 w-64 animate-pulse rounded-chip bg-panel" />
        <div className="h-96 max-w-4xl animate-pulse rounded-card bg-panel" />
      </div>
    );
  }
  return (
    <ShotWorkspace
      episode={episode.data}
      shot={shot}
      shots={board.data.shots}
      clip={clips.data.clips.find((c) => c.unit.shots.includes(shot.key)) ?? null}
    />
  );
}

function ShotWorkspace({
  episode,
  shot,
  shots,
  clip,
}: {
  episode: Episode;
  shot: StoryboardShot;
  shots: readonly StoryboardShot[];
  clip: Clip | null;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const asked = useSearchParams().get("take");
  const universes = useUniverses();
  const slug = universes.data?.find((u) => u.id === episode.universe_id)?.slug ?? null;
  const { universe: current, chooseUniverse } = useFrame();
  useEffect(() => {
    if (slug && slug !== current) chooseUniverse(slug);
  }, [slug, current, chooseUniverse]);
  useScreenContext([shotSelection(shot)]);

  const review = useReviewTakes();
  const judge = useJudgeDefect();
  const launch = useLaunchStep(episode.id);
  const references = useSetReferences();
  const lab = useShotToLab();

  const readOnly = isClosed(episode);
  const number = shotNumber(shot.key);
  const index = shots.findIndex((s) => s.id === shot.id);
  const [before, after] = [shots[index - 1], shots[index + 1]];
  const aspect = episode.aspect.replace(":", " / ");
  const takes = useMemo(() => clip?.takes ?? [], [clip]);
  const selected = takes.find((t) => t.id === asked) ?? (clip ? shownTake(clip) : null);
  const plan = clip ? shots.filter((s) => clip.unit.shots.includes(s.key)) : [shot];
  const lines = plan.flatMap((s) => s.lines.map((l) => l.line));
  const ids = plan.map((s) => s.id);
  const idle = !takes[0] || !takeWorking(takes[0]);
  const opens = clip !== null && startsFrom(clip.next) > 0;
  const filming = ["generating", "final_review"].includes(episode.status) && clip !== null;

  const show = (takeId: string) => replaceUrl(`${pathname}?take=${takeId}`);
  const decide = (take: Take, verdict: "accept" | "reject") =>
    review.mutate({ takeIds: [take.id], verdict });
  const films = clip ? takeFilms([clip], () => lines, episode.id, readOnly) : [];
  const image: MediaItem[] = shot.image
    ? [{ ...assetMedia(shot.image, `Plan ${number}, storyboard`), id: shot.id }]
    : [];
  // The storyboard first: any take is one key away from what was drawn.
  const open = useViewer([...image, ...films]);
  const openTake = (takeId: string, zoning = false) =>
    open(image.length + films.findIndex((f) => f.id === takeId), { zoning });
  const error = review.error ?? judge.error ?? lab.error;

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="shot-page" data-shot={shot.key}>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 px-6 pt-5 pb-3">
        <Button asChild variant="ghost" size="icon" aria-label="Retour à l’épisode">
          <Link
            href={`${episodeHref(episode.id)}?tab=${clip && takes.length ? "clips" : "storyboard"}`}
          >
            <ArrowLeft aria-hidden="true" />
          </Link>
        </Button>
        <div className="min-w-0">
          <h1 className="text-xl font-semibold" data-testid="shot-title">
            Plan {number}
          </h1>
          <p className="truncate text-sm text-ink-muted">
            {episode.title}
            {clip && ` · ${clipName(clip.unit.key)}`} · {seconds(shot.shot.duration_s)}
          </p>
        </div>
        <nav aria-label="Autres plans" className="flex">
          <StepTo shot={before} episodeId={episode.id} label="Plan précédent">
            <ChevronLeft aria-hidden="true" />
          </StepTo>
          <StepTo shot={after} episodeId={episode.id} label="Plan suivant">
            <ChevronRight aria-hidden="true" />
          </StepTo>
        </nav>
        <span className="flex-1" />
        {!readOnly && (
          <Button
            variant="ghost"
            data-testid="open-in-lab"
            disabled={lab.isPending || !slug}
            title="Essayer des choses à partir de ce plan, sans toucher à l’épisode"
            onClick={() =>
              lab.mutate(shot.id, { onSuccess: (x) => router.push(`/u/${slug}/lab/${x.id}`) })
            }
          >
            <FlaskConical aria-hidden="true" />
            Ouvrir dans le Lab
          </Button>
        )}
        {filming && !readOnly && (
          <AdoptVideo
            episodeId={episode.id}
            unitId={clip.unit.id}
            unitKey={clip.unit.key}
            onAdopted={show}
          />
        )}
      </header>
      <div
        tabIndex={0}
        role="region"
        aria-label="Prises et réglages du plan"
        className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto px-6 pb-8 outline-none"
      >
        {error && (
          <p role="alert" className="text-sm text-danger">
            {error.message}
          </p>
        )}
        <div className="grid items-start gap-6 lg:grid-cols-[15rem_minmax(0,1fr)]">
          <section aria-label="Ce qui est demandé" className="flex flex-col gap-3">
            {shot.image ? (
              <Zoomable label={`le storyboard du plan ${number}`} onOpen={() => open(0)}>
                <MediaCard item={image[0]!} width={240} height={360} className="h-auto" />
              </Zoomable>
            ) : (
              <Thumb alt="" seed={shot.id} label={String(number)} ratio={aspect} className="w-40" />
            )}
            <p className="text-sm">{shot.shot.description}</p>
            <ShotLines shot={shot} />
            {clip && sharedWith(clip.unit.key, clip.unit.shots, shot.key) && (
              <p className="text-sm text-ink-muted" data-testid="shared-clip">
                {sharedWith(clip.unit.key, clip.unit.shots, shot.key)}&nbsp;: garder ou refaire une
                prise vaut pour tous.
              </p>
            )}
          </section>
          <section aria-label="Prises" className="flex min-w-0 flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-semibold">
                {takes.length > 1 ? `${takes.length} prises` : "Prises"}
              </h2>
              {films.length > 1 && selected?.clip && (
                <Button
                  variant="ghost"
                  size="sm"
                  data-testid="compare-takes"
                  onClick={() => {
                    const other = films.find((f) => f.id !== selected.id)!;
                    open(image.length + films.findIndex((f) => f.id === selected.id), {
                      compareWith: other.id,
                    });
                  }}
                >
                  Comparer en grand
                </Button>
              )}
            </div>
            {takes.length === 0 ? (
              <p data-testid="no-take" className="rounded-card bg-panel p-5 text-sm text-ink-muted">
                {filming
                  ? "Rien n’est encore filmé pour ce plan. Lancez les clips depuis l’épisode, ou adoptez une vidéo du Lab."
                  : "Les prises apparaissent ici une fois l’animatique approuvée et les clips lancés."}
              </p>
            ) : (
              <ul className="grid grid-cols-[repeat(auto-fit,minmax(18rem,1fr))] gap-4">
                {takes.map((take) => (
                  <li key={take.id} className="flex max-w-xl min-w-0 flex-col [&>*]:flex-1">
                    <ConnectedColumn
                      episodeId={episode.id}
                      take={take}
                      number={takeNumber({ takes }, take.id)}
                      aspect={aspect}
                      shot={shot.key}
                      selected={take.id === selected?.id}
                      onSelect={() => show(take.id)}
                      onJudge={
                        readOnly
                          ? undefined
                          : (defect, status) => judge.mutate({ id: defect.id, status })
                      }
                      actions={
                        !readOnly &&
                        take.clip && (
                          <>
                            {take.status !== "accepted" && !takeWorking(take) && (
                              <Button
                                variant="outline"
                                disabled={review.isPending}
                                data-testid="keep-take"
                                onClick={() => decide(take, "accept")}
                              >
                                <Check aria-hidden="true" />
                                Garder
                              </Button>
                            )}
                            {(take.status === "needs_review" || take.status === "accepted") && (
                              <Button
                                variant="ghost"
                                disabled={review.isPending}
                                data-testid="reject-take"
                                onClick={() => decide(take, "reject")}
                              >
                                <X aria-hidden="true" />
                                Écarter
                              </Button>
                            )}
                            {idle && !isClean(take) && (
                              <RepairTake episodeId={episode.id} take={take} lines={lines} />
                            )}
                            {isNotable(take) && (
                              <Button
                                variant="ghost"
                                data-testid="note-open"
                                onClick={() => openTake(take.id, true)}
                              >
                                <MessageSquareWarning aria-hidden="true" />
                                Signaler un défaut
                              </Button>
                            )}
                          </>
                        )
                      }
                    />
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
        {selected && (
          <TakeOrigin
            key={selected.id}
            episodeId={episode.id}
            take={selected}
            number={takeNumber({ takes }, selected.id)}
          />
        )}
        <section
          aria-label="Prochaine prise"
          data-testid="next-take"
          className="flex flex-col gap-3 rounded-card bg-panel p-5"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold">
                {readOnly ? "Ce qui était prévu" : "Pour la prochaine prise"}
              </h2>
              {!readOnly && (
                <p className="text-sm text-ink-muted">
                  {opens ? "" : "Une référence changée ici part avec la prochaine prise. "}
                  Les prises déjà faites ne changent pas.
                </p>
              )}
            </div>
            {!readOnly && (
              <span className="ml-auto">
                <VideoModelButton />
              </span>
            )}
            {filming && !readOnly && idle && takes.length > 0 && (
              <ChangeRequest
                episodeId={episode.id}
                step="clips"
                shots={ids}
                title={`Que changer dans ${theClip(clip.unit.key)} ?`}
                hint={remadeBy(clip)}
                placeholder="Laissez vide pour une autre prise du même clip."
                label="Refaire le clip"
                testId="redo-clip"
                optional
                pending={launch.isPending}
                error={launch.error?.message ?? null}
                onLaunch={(note, usd, done) =>
                  launch.mutate({ step: "clips", shots: ids, note, usd }, { onSuccess: done })
                }
                trigger={
                  <>
                    <RefreshCw aria-hidden="true" />
                    Refaire le clip
                  </>
                }
              />
            )}
          </div>
          {opens ? (
            <NextTake
              next={clip.next}
              overrides={clip.unit.overrides}
              aspect={aspect}
              storyboardHref={`${episodeHref(episode.id)}?tab=storyboard&shot=${shot.id}`}
              readOnly={readOnly}
              pending={references.isPending}
              error={references.error?.message ?? null}
              onChange={(overrides) => references.mutate({ unitId: clip.unit.id, overrides })}
            />
          ) : (
            <ShotReferences
              shot={shot}
              readOnly={readOnly || !shot.unit_id}
              pending={references.isPending}
              error={references.error?.message ?? null}
              onChange={(overrides) => references.mutate({ unitId: shot.unit_id!, overrides })}
            />
          )}
        </section>
      </div>
    </div>
  );
}

function StepTo({
  shot,
  episodeId,
  label,
  children,
}: {
  shot: StoryboardShot | undefined;
  episodeId: string;
  label: string;
  children: React.ReactNode;
}) {
  if (!shot)
    return (
      <Button variant="ghost" size="icon" disabled aria-label={label}>
        {children}
      </Button>
    );
  return (
    <Button asChild variant="ghost" size="icon" aria-label={label} title={label}>
      <Link href={shotHref(episodeId, shot.id)}>{children}</Link>
    </Button>
  );
}

function ConnectedColumn({
  episodeId,
  ...props
}: { episodeId: string } & Omit<React.ComponentProps<typeof TakeColumn>, "reading">) {
  const reading = useTakeReading(episodeId, props.take.clip ? props.take.id : null);
  return <TakeColumn reading={reading.data} {...props} />;
}

/** How a take was made: its references and its exact request, what was checked, where it comes
 * from (docs/plan.md 20, M7-03). */
function TakeOrigin({
  episodeId,
  take,
  number,
}: {
  episodeId: string;
  take: Take;
  number: number;
}) {
  const generation = useGeneration(take.generation_id);
  const reading = useTakeReading(episodeId, take.clip ? take.id : null);
  const detail = generation.data?.id === take.generation_id ? generation.data : undefined;
  const refs = detail?.spec.references ?? [];
  const seen = refs.filter((r) => r.item.media !== "audio");
  const open = useViewer(
    seen.map((r) => ({
      id: r.item.asset_id,
      assetId: r.item.asset_id,
      kind: r.item.media,
      label: r.item.label,
      src: assetContentUrl(r.item.asset_id),
      thumbSrc: null,
      width: null,
      height: null,
      durationMs: null,
      fps: null,
      mime: null,
      bytes: null,
      sha256: r.item.sha256,
    })),
  );
  const output = detail?.outputs[0];
  return (
    <section
      aria-label={`Comment la prise ${number} a été faite`}
      data-testid="take-origin"
      data-take-id={take.id}
      className="grid gap-6 rounded-card bg-panel p-5 lg:grid-cols-2"
    >
      <div className="flex min-w-0 flex-col gap-3">
        <h2 className="text-lg font-semibold">Comment la prise {number} a été faite</h2>
        {generation.isError && (
          <p role="alert" className="text-sm text-danger">
            {generation.error.message}
          </p>
        )}
        {!detail && !generation.isError && (
          <div aria-busy="true" className="h-40 animate-pulse rounded-chip bg-raised" />
        )}
        {detail && (
          <>
            {refs.length > 0 ? (
              <ul aria-label="Références envoyées" className="flex flex-wrap gap-3">
                {refs.map((r) => (
                  <li
                    key={r.item.asset_id}
                    data-testid="take-reference"
                    data-asset-id={r.item.asset_id}
                    className="flex w-20 flex-col gap-1 text-xs"
                  >
                    {r.item.media === "audio" ? (
                      <span className="flex size-20 items-center justify-center rounded-chip bg-raised text-ink-muted">
                        Voix
                      </span>
                    ) : (
                      <Zoomable label={r.item.label} onOpen={() => open(seen.indexOf(r))}>
                        <Thumb
                          src={r.item.media === "image" ? assetContentUrl(r.item.asset_id) : null}
                          alt=""
                          seed={r.item.asset_id}
                          className="size-20"
                        />
                      </Zoomable>
                    )}
                    <span className="line-clamp-2" title={r.item.label}>
                      {r.item.label}
                    </span>
                    <span className="text-ink-muted">{REF_ROLE_LABELS[r.item.role]}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-ink-muted">Filmée sans référence.</p>
            )}
            <Origin detail={detail} asset={take.clip ?? {}} references={false} />
            {output && <LineageFold outputId={output.id} />}
          </>
        )}
      </div>
      {reading.data && <LookedAt reading={reading.data} />}
    </section>
  );
}
