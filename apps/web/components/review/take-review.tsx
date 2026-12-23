"use client";

import { Wrench } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { RepairTake } from "@/components/production/repair-take";
import { TakeVerdict } from "@/components/production/take-verdict";
import { Key } from "@/components/studio/key";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { clipName, shotNumber } from "@/lib/episode";
import { useJudgeDefect, useReviewTakes } from "@/lib/episode-queries";
import { assetMedia } from "@/lib/lab";
import { type Defect, isClean } from "@/lib/quality";
import { type ReviewOf, TAKE_REASONS, reviewHref, reviewTitle } from "@/lib/review";
import { useViewer } from "@/lib/viewer";
import { Decision, type FilmKeys, type Walk } from "./decision";
import { type Position, ReviewFilm, ReviewHeader, ReviewShell } from "./review-parts";

type Item = ReviewOf<"take">;

/** A clip to look at: what was drawn, what was filmed, what the studio found, then the word. */
export function TakeReview({
  item,
  now,
  position,
  walk,
  busy,
  error,
  srcOf = assetContentUrl,
  fix,
  onFix,
  onNote,
  onJudge,
  onKeep,
  onRefuse,
  initial = null,
}: {
  item: Item;
  now: number;
  position?: Position;
  walk: Walk;
  busy: boolean;
  error: string | null;
  srcOf?: (assetId: string) => string;
  fix?: React.ReactNode;
  onFix?: (() => void) | null;
  onNote?: ((atMs: number) => void) | null;
  onJudge?: (defect: Defect, status: "open" | "wontfix") => void;
  onKeep: () => void;
  onRefuse: (reason: string) => void;
  initial?: "refuse" | null;
}) {
  const film = useRef<FilmKeys>(null);
  const keys: FilmKeys = {
    toggle: () => film.current?.toggle(),
    step: (frames) => film.current?.step(frames),
    hold: () => film.current?.hold() ?? 0,
  };
  const { take } = item;
  const name = clipName(item.unit_key);
  return (
    <ReviewShell
      id={item.id}
      kind="take"
      label="Clip à regarder"
      header={
        <ReviewHeader
          title={reviewTitle(item)}
          asks={item.total > 1 ? `Clip à regarder, prise ${item.number}` : "Clip à regarder"}
          href={reviewHref(item, undefined)}
          since={item.since}
          now={now}
          position={position}
        />
      }
      picture={
        <div className="flex max-w-full gap-4">
          <ol aria-label={`Storyboard, ${name}`} className="flex w-24 shrink-0 flex-col gap-3">
            {item.shots.map((shot) => (
              <li key={shot.key} className="flex flex-col gap-1 text-xs text-ink-muted">
                <Thumb
                  src={shot.image ? srcOf(shot.image.thumbnail_asset_id ?? shot.image.id) : null}
                  alt=""
                  seed={shot.key}
                  ratio={item.aspect.replace(":", " / ")}
                  label={String(shotNumber(shot.key))}
                  className="w-full"
                />
                Plan {shotNumber(shot.key)}
              </li>
            ))}
          </ol>
          {take.clip && (
            <ReviewFilm
              key={take.clip.id}
              ref={film}
              asset={take.clip}
              label={name}
              autoPlay={walk.keyboard}
              srcOf={srcOf}
            />
          )}
        </div>
      }
    >
      <ul className="flex flex-col gap-2 text-sm" aria-label="Ce qui était demandé">
        {item.shots.map((shot) => (
          <li key={shot.key}>
            <span className="font-medium">Plan {shotNumber(shot.key)}</span> : {shot.description}
          </li>
        ))}
        {item.lines.map((line) => (
          <li key={line.line_id} className="border-l-2 border-line pl-3">
            « {line.text} »
          </li>
        ))}
      </ul>
      {take.instruction && (
        <p className="text-sm text-ink-muted">Demandé : « {take.instruction} »</p>
      )}
      <TakeVerdict take={take} onJudge={onJudge} />
      <Decision
        walk={walk}
        busy={busy}
        error={error}
        film={keys}
        approve={{ label: "Garder", testId: "keep-take", onApprove: onKeep }}
        refuse={{
          label: "Écarter",
          reasons: TAKE_REASONS,
          own: true,
          testId: "reject-take",
          onRefuse,
        }}
        fix={fix}
        onFix={onFix}
        onNote={onNote}
        initial={initial}
      />
    </ReviewShell>
  );
}

export function TakeReviewConnected({
  item,
  now,
  position,
  walk,
  onDone,
}: {
  item: Item;
  now: number;
  position: Position;
  walk: Walk;
  onDone: (said: string) => void;
}) {
  const review = useReviewTakes();
  const judge = useJudgeDefect();
  const [fixing, setFixing] = useState(false);
  const name = clipName(item.unit_key);
  // Not `mutate`'s callback: the clip leaves the queue before it would be called.
  const decide = (verdict: "accept" | "reject", reasons: string[] = []) =>
    void review.mutateAsync({ takeIds: [item.id], verdict, reasons }).then(
      () => {
        onDone(verdict === "accept" ? `${name} : prise gardée` : `${name} : prise écartée`);
      },
      () => undefined, // shown on the clip
    );
  const wrong = !isClean(item.take);
  const film = useMemo(
    () =>
      item.take.clip
        ? [
            {
              ...assetMedia(item.take.clip, clipName(item.unit_key), item.id),
              take: { id: item.id, episodeId: item.episode.id, lines: item.lines },
            },
          ]
        : [],
    [item],
  );
  const open = useViewer(film);
  return (
    <TakeReview
      item={item}
      now={now}
      position={position}
      walk={{ ...walk, keyboard: walk.keyboard && !fixing }}
      busy={review.isPending || judge.isPending}
      error={(review.error ?? judge.error)?.message ?? null}
      onKeep={() => decide("accept")}
      onRefuse={(reason) => decide("reject", [reason])}
      onFix={wrong ? () => setFixing(true) : null}
      onNote={film.length > 0 ? (atMs) => open(0, { zoning: true, atMs }) : null}
      onJudge={(defect, status) => judge.mutate({ id: defect.id, status })}
      fix={
        wrong ? (
          <RepairTake
            episodeId={item.episode.id}
            take={item.take}
            lines={item.lines}
            open={fixing}
            onOpenChange={setFixing}
            onLaunched={() => {
              onDone(`${name} : réparation lancée`);
            }}
            trigger={
              <Button variant="outline" data-testid="repair-open">
                <Wrench aria-hidden="true" />
                Réparer <Key>F</Key>
              </Button>
            }
          />
        ) : undefined
      }
    />
  );
}
