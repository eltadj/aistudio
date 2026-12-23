"use client";

import {
  ArrowRight,
  Clapperboard,
  Eraser,
  Lightbulb,
  type LucideIcon,
  Waypoints,
} from "lucide-react";
import Link from "next/link";
import { Zoomable } from "@/components/media/zoomable";
import { EventRow } from "@/components/canon/event-row";
import { assetContentUrl } from "@/lib/browser-api";
import { describeEvent, eventSubject, type Names, sceneLabel, type StoredEvent } from "@/lib/canon";
import { episodeHref } from "@/lib/episode";
import type { EventsOfEpisode } from "@/lib/world-queries";
import { episodeHeading, type MapEpisode, type StoryMap } from "@/lib/story-map";
import { assetMedia, itemLabel, officialOf } from "@/lib/versions";
import { useCapsuleVersions } from "@/lib/versions-queries";
import { useViewer } from "@/lib/viewer";
import { cn } from "@/lib/utils";

/** The official image of a version of someone's references, and the way to all its versions. */
function VersionFace({
  entityId,
  version,
  href,
}: {
  entityId: string;
  version: number;
  href: string;
}) {
  const versions = useCapsuleVersions(entityId);
  const found = versions.data?.versions.find((v) => v.version === version);
  const face = found ? officialOf(found) : null;
  const media = face ? [assetMedia(face.asset, itemLabel(face, version))] : [];
  const open = useViewer(media);
  return (
    <div className="mt-2 flex items-end gap-3" data-testid="version-face" data-version={version}>
      {face && (
        <Zoomable label={media[0]!.label} onOpen={() => open(0)}>
          {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */}
          <img
            src={assetContentUrl(face.asset.thumbnail_asset_id ?? face.asset.id)}
            alt={media[0]!.label}
            data-asset-id={face.asset.id}
            className="h-28 w-auto rounded-chip"
          />
        </Zoomable>
      )}
      <Link href={href} className="text-xs text-ink-muted underline underline-offset-4">
        Voir les versions
      </Link>
    </div>
  );
}

/** What happens to no one in particular: a fact, a thread, the episode itself. */
const SIGNS: Partial<Record<StoredEvent["event"]["type"], LucideIcon>> = {
  FactDeclared: Lightbulb,
  ThreadOpened: Waypoints,
  ThreadPaidOff: Waypoints,
  EpisodePublished: Clapperboard,
  Retcon: Eraser,
};

/** What an episode does to the world, in the order of the story (S12, M7-04). */
export function Chronology({
  episode,
  story,
  names,
  slug,
  events,
}: {
  episode: MapEpisode;
  story: StoryMap;
  names: Names;
  slug: string;
  events: EventsOfEpisode;
}) {
  const people = new Map(story.rows.map((r) => [r.entity.id, r.entity]));
  const sheet = (id: string) => `/u/${slug}/library/${people.get(id)?.slug ?? id}`;
  return (
    <section
      aria-label={episodeHeading(episode)}
      data-testid="chronology"
      data-episode={episode.number}
      className="flex max-w-3xl flex-col gap-3"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="text-base font-semibold">{episodeHeading(episode)}</h2>
        {episode.id && (
          <Link
            href={episodeHref(episode.id)}
            className="inline-flex items-center gap-1 text-sm text-ink-muted hover:text-ink"
          >
            Ouvrir l’épisode <ArrowRight aria-hidden="true" className="size-4" />
          </Link>
        )}
      </div>
      {!episode.published && episode.planned > 0 && (
        <p className="text-sm text-ink-muted">
          Cet épisode n’est pas publié : ce qu’il apporte n’est pas encore au canon.
        </p>
      )}
      {events.error ? (
        <p role="alert" className="text-sm text-danger">
          Impossible de charger cet épisode : {events.error.message}
        </p>
      ) : !events.data ? (
        <p className="text-sm text-ink-muted">Chargement…</p>
      ) : events.data.length === 0 ? (
        <p className="text-sm text-ink-muted">Rien n’a encore changé dans le monde.</p>
      ) : (
        <ol className="flex flex-col divide-y divide-line">
          {events.data.map((e: StoredEvent) => {
            const subject = eventSubject(e.event, e.subject_id);
            const who = subject ? (people.get(subject) ?? null) : null;
            const name = subject && !who ? names.get(subject) : null;
            return (
              <EventRow
                key={e.id}
                who={who}
                icon={SIGNS[e.event.type]}
                href={who ? sheet(who.id) : undefined}
                data-testid="world-event"
                data-type={e.type}
                data-planned={String(e.branch !== "main")}
              >
                <span className={cn(e.superseded_by && "text-ink-muted line-through")}>
                  {name && <span className="font-medium">{name} · </span>}
                  {describeEvent(e.event, names)}
                </span>
                {sceneLabel(e.at) && (
                  <span className="ml-2 text-xs text-ink-muted">{sceneLabel(e.at)}</span>
                )}
                {e.event.type === "CapsuleVersionPublished" && who && (
                  <VersionFace
                    entityId={who.id}
                    version={e.event.version}
                    href={`${sheet(who.id)}?tab=versions`}
                  />
                )}
              </EventRow>
            );
          })}
        </ol>
      )}
    </section>
  );
}
