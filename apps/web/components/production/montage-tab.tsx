"use client";

import { Clapperboard, Flame, LoaderCircle, RefreshCw, Scissors } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useScreenContext } from "@/components/selection-provider";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type Episode,
  type Montage,
  type MontageCut,
  OPENINGS,
  type OpeningKey,
  type StoryboardShot,
  cutAt,
  filmOffset,
  isClosed,
  seconds,
  shotNumber,
  shotsLabel,
  cutName,
  cuttingHref,
  isShot,
  theClip,
} from "@/lib/episode";
import {
  useContinuity,
  useDecideGate,
  useMontage,
  useSetMoment,
  useStoryboard,
} from "@/lib/episode-queries";
import { formatDuration } from "@/lib/media";
import { claimPlayback } from "@/lib/now-playing";
import { cn } from "@/lib/utils";
import { ChangeRequest } from "./change-request";
import { FilmCheck } from "./film-check";
import { shotSelection } from "./storyboard-tab";

const KEYS = Object.keys(OPENINGS) as OpeningKey[];

/**
 * The film (gate 3): one of its three openings in the player, its shots under it at their
 * length, and the shot on screen with what can be done of it.
 */
export function MontageView({
  montage,
  shots = [],
  aspect,
  opening,
  onOpening,
  cut,
  onCut,
  goTo = null,
  actions,
  table,
  srcOf = assetContentUrl,
}: {
  montage: Montage;
  /** The storyboard: the image and the words of each shot. */
  shots?: readonly StoryboardShot[];
  aspect: string;
  opening: OpeningKey;
  onOpening: (key: OpeningKey) => void;
  /** The shot on screen. */
  cut: MontageCut | null;
  onCut: (cut: MontageCut | null) => void;
  /** An instant of the film to show, in seconds; another object asks for it again. */
  goTo?: { atS: number } | null;
  actions?: ReactNode;
  /** The way to the editing table. */
  table?: ReactNode;
  srcOf?: (assetId: string) => string;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const release = useRef<(() => void) | null>(null);
  useEffect(() => () => release.current?.(), []);
  const film = montage.openings.find((o) => o.key === opening)?.preview ?? null;
  const planned = new Map(shots.map((s) => [s.id, s]));
  const shot = cut?.shot_id ? planned.get(cut.shot_id) : undefined;
  const picture = (id: string | null) => {
    const image = id ? planned.get(id)?.image : null;
    return image ? srcOf(image.thumbnail_asset_id ?? image.id) : null;
  };
  const follow = () => {
    if (video.current) onCut(cutAt(montage, opening, video.current.currentTime));
  };
  const offset = filmOffset(montage, opening);
  useEffect(() => {
    if (!goTo || !video.current) return;
    video.current.pause();
    video.current.currentTime = goTo.atS + offset;
    video.current.scrollIntoView({ block: "nearest" });
  }, [goTo, offset]);
  return (
    <div className="flex flex-col gap-4" data-testid="montage" data-opening={opening}>
      <div className="flex flex-wrap gap-6 rounded-card bg-panel p-4">
        {film ? (
          <video
            ref={video}
            key={film.id}
            controls
            playsInline
            preload="metadata"
            data-testid="montage-film"
            data-asset-id={film.id}
            aria-label={`Le film, ${OPENINGS[opening].label.toLowerCase()}`}
            src={srcOf(film.id)}
            poster={film.thumbnail_asset_id ? srcOf(film.thumbnail_asset_id) : undefined}
            onTimeUpdate={follow}
            onSeeked={follow}
            onPlay={(event) => {
              const player = event.currentTarget;
              release.current = claimPlayback(() => player.pause());
            }}
            onPause={() => release.current?.()}
            style={{ aspectRatio: aspect }}
            className="h-[30rem] max-h-[50vh] max-w-full rounded-chip bg-canvas"
          />
        ) : (
          <div
            role="status"
            style={{ aspectRatio: aspect }}
            className="flex h-[30rem] max-h-[50vh] max-w-full flex-col items-center justify-center gap-3 rounded-chip bg-canvas text-sm text-ink-muted"
          >
            <LoaderCircle aria-hidden="true" className="size-7 motion-safe:animate-spin" />
            Cette version se monte
          </div>
        )}
        <div className="flex min-w-64 flex-1 flex-col gap-5">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              <Clapperboard aria-hidden="true" className="size-5" />
              Le film, avec trois ouvertures
            </h2>
            <p className="max-w-prose text-sm text-ink-muted">
              {montage.seconds > 0 && `${seconds(montage.seconds)}, sous-titres compris. `}
              Le même film commence de trois façons, pour voir laquelle retient le mieux.
            </p>
            {table && <div className="flex flex-wrap items-center gap-3 pt-3">{table}</div>}
          </div>
          <div role="radiogroup" aria-label="Ouverture" className="flex max-w-xl flex-col gap-1">
            {KEYS.map((key) => {
              const file = montage.openings.find((o) => o.key === key)?.preview;
              const on = key === opening;
              return (
                <button
                  key={key}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  data-testid={`opening-${key}`}
                  data-ready={Boolean(file)}
                  onClick={() => onOpening(key)}
                  className={cn(
                    "flex items-center gap-3 rounded-chip px-3 py-2 text-left hover:bg-raised",
                    on && "bg-raised",
                  )}
                >
                  <span
                    aria-hidden="true"
                    className={cn(
                      "size-4 shrink-0 rounded-full border",
                      on ? "border-4 border-ink" : "border-line-strong",
                    )}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium">{OPENINGS[key].label}</span>
                    <span className="block text-xs text-ink-muted">{OPENINGS[key].hint}</span>
                  </span>
                  <span className="text-xs text-ink-muted tabular-nums">
                    {file ? formatDuration(file.duration_ms) : "En préparation"}
                  </span>
                </button>
              );
            })}
          </div>
          {cut && (
            <section
              aria-label={cutName(cut)}
              data-testid="montage-shot"
              data-key={cut.key}
              className="mt-auto flex flex-col gap-2 border-t border-line pt-4"
            >
              <h3 className="text-sm font-semibold">
                {cutName(cut)}{" "}
                <span className="font-normal text-ink-muted">· {seconds(cut.seconds)}</span>
              </h3>
              {shot?.shot.description && (
                <p className="max-w-prose text-sm text-ink-muted">{shot.shot.description}</p>
              )}
              {cut.lines.map((line) => (
                <p key={line.line_id} className="text-sm">
                  « {line.text} »
                </p>
              ))}
              {actions && <div className="flex flex-wrap items-center gap-2 pt-1">{actions}</div>}
            </section>
          )}
        </div>
      </div>
      {montage.cuts.length > 0 && (
        <section aria-label="Les plans du film" className="overflow-x-auto pb-1">
          <ol className="flex min-w-full gap-1">
            {montage.cuts.map((c) => {
              const here = c.start_s === cut?.start_s;
              const strong = isShot(c) && c.shot_id === montage.moment_shot_id;
              return (
                <li
                  key={c.start_s}
                  style={{ flexGrow: c.seconds, flexBasis: 0 }}
                  className="min-w-24"
                >
                  <button
                    type="button"
                    data-testid="cut"
                    data-key={c.key}
                    data-start={c.start_s}
                    aria-current={here || undefined}
                    onClick={() => {
                      onCut(c);
                      if (video.current)
                        // A little inside: its first image may still be the end of the one before.
                        video.current.currentTime = c.start_s + offset + 0.5 / montage.fps;
                    }}
                    className={cn(
                      "flex w-full items-center gap-2 rounded-chip bg-panel p-1.5 text-left text-xs hover:bg-raised",
                      here && "bg-raised ring-1 ring-ink ring-inset",
                    )}
                  >
                    <Thumb
                      src={picture(c.shot_id)}
                      alt=""
                      seed={c.shot_id ?? String(c.start_s)}
                      ratio={aspect}
                      label={isShot(c) ? String(shotNumber(c.key)) : "+"}
                      className="w-9 shrink-0"
                    />
                    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                      <span className="flex items-center gap-1 font-medium">
                        {cutName(c)}
                        {strong && (
                          <>
                            <Flame
                              aria-hidden="true"
                              className="size-3.5 shrink-0 text-candidate"
                            />
                            <span className="sr-only">, moment fort</span>
                          </>
                        )}
                      </span>
                      <span className="text-ink-muted tabular-nums">{seconds(c.seconds)}</span>
                      {c.lines[0] && (
                        <span className="truncate text-ink-muted">« {c.lines[0].text} »</span>
                      )}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        </section>
      )}
    </div>
  );
}

/** Tab « Montage » (gate 3): the bar at the foot approves it. */
export function MontageTab({ episode }: { episode: Episode }) {
  const query = useMontage(episode.id, true);
  const board = useStoryboard(episode.id, true);
  const setMoment = useSetMoment(episode.id);
  const decide = useDecideGate(episode.id);
  const [opening, setOpening] = useState<OpeningKey>("direct");
  const [at, setAt] = useState<number | null>(null);
  const [goTo, setGoTo] = useState<{ atS: number } | null>(null);
  const continuity = useContinuity(episode.id);
  const montage = query.data;
  const cut = montage?.cuts.find((c) => c.start_s === at) ?? montage?.cuts[0] ?? null;
  const shots = board.data?.shots ?? [];
  const shot = shots.find((s) => s.id === cut?.shot_id);
  useScreenContext(shot ? [shotSelection(shot)] : []);
  const aspect = episode.aspect.replace(":", " / ");

  if (query.isPending) {
    return (
      <div
        role="status"
        aria-label="Chargement du montage"
        className="h-[32rem] animate-pulse rounded-card bg-panel"
      />
    );
  }
  if (!montage) {
    return (
      <p role="alert" className="text-sm text-danger">
        Le montage ne se charge pas : {query.error?.message}{" "}
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Réessayer
        </Button>
      </p>
    );
  }
  const strong = cut?.shot_id === montage.moment_shot_id;
  const together = cut ? montage.cuts.filter((c) => c.unit_key === cut.unit_key) : [];
  const error = setMoment.error ?? decide.error;
  const check = (
    <FilmCheck
      key="check"
      episode={episode}
      continuity={continuity.data}
      cuts={montage.cuts.filter(isShot)}
      onShow={({ shotId, atS }) => {
        const shown = montage.cuts.find((c) => c.shot_id === shotId);
        setGoTo({ atS: atS ?? (shown ? shown.start_s + 0.5 / montage.fps : 0) });
      }}
    />
  );
  // What the episode waits for comes first.
  const answers = episode.waits === "film_notes" || episode.waits === "film_check";
  return (
    <div className="flex flex-col gap-5">
      {answers && check}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error.message}
        </p>
      )}
      <MontageView
        montage={montage}
        shots={shots}
        aspect={aspect}
        opening={opening}
        onOpening={setOpening}
        cut={cut}
        onCut={(next) => setAt(next?.start_s ?? null)}
        goTo={goTo}
        table={
          montage.editable && (
            <>
              <Button asChild variant="outline">
                <Link href={cuttingHref(episode.id)} data-testid="open-table">
                  <Scissors aria-hidden="true" />
                  Ouvrir la table de montage
                </Link>
              </Button>
              <p className="text-xs text-ink-muted" data-testid="montage-version">
                {montage.version ? `Votre montage, version ${montage.version}.` : ""}
                {montage.draft ? " Des changements vous attendent sur la table." : ""}
                {!montage.version &&
                  !montage.draft &&
                  "Coupez, rallongez, ajoutez : tout se change, et c’est gratuit."}
              </p>
            </>
          )
        }
        actions={
          cut &&
          isShot(cut) &&
          !isClosed(episode) && (
            <>
              {strong ? (
                <p className="inline-flex items-center gap-1.5 text-sm text-ink-muted">
                  <Flame aria-hidden="true" className="size-4 text-candidate" />
                  C’est le moment fort
                </p>
              ) : (
                <Button
                  variant="outline"
                  size="sm"
                  data-testid="set-moment"
                  disabled={setMoment.isPending}
                  title="L’ouverture « Moment fort » commence par ce plan. Gratuit."
                  onClick={() =>
                    setMoment.mutate(cut.shot_id, { onSuccess: () => setOpening("moment") })
                  }
                >
                  <Flame aria-hidden="true" />
                  En faire le moment fort
                </Button>
              )}
              <ChangeRequest
                episodeId={episode.id}
                step="clips"
                shots={[cut.shot_id]}
                title={`Que changer dans le plan ${shotNumber(cut.key)} ?`}
                hint={
                  together.length > 1
                    ? `Les plans d’un clip se filment ensemble : ${theClip(cut.unit_key)} est refait en entier (${shotsLabel(together.map((c) => c.key)).toLowerCase()}).`
                    : undefined
                }
                placeholder="Plus près de son visage, un geste plus lent…"
                label="Refaire le clip"
                testId="redo-shot-clip"
                pending={decide.isPending}
                error={decide.error?.message ?? null}
                onLaunch={(note, usd, done) =>
                  decide.mutate(
                    { gate: "final", note, shots: [cut.shot_id], usd },
                    { onSuccess: done },
                  )
                }
                trigger={
                  <>
                    <RefreshCw aria-hidden="true" />
                    Refaire ce plan
                  </>
                }
              />
            </>
          )
        }
      />
      {!answers && check}
    </div>
  );
}
