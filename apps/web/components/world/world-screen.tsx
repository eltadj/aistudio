"use client";

import { Palette, Pencil } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type ReactNode, useState } from "react";
import { CARD_WALL, EntityCard } from "@/components/library/entity-card";
import { Zoomable } from "@/components/media/zoomable";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import type { Universe } from "@/lib/canon";
import { LIBRARY_VIEWS } from "@/lib/library";
import { useEntities, useLibrary, useUniverseBySlug } from "@/lib/queries";
import { useCreateExploration } from "@/lib/lab-queries";
import { styleMedia } from "@/lib/start";
import { mapNames, openingEpisode } from "@/lib/story-map";
import { styleGuideOf } from "@/lib/style";
import { replaceUrl } from "@/lib/url";
import { cn } from "@/lib/utils";
import { useViewer } from "@/lib/viewer";
import { useEpisodeEvents, useRules, useStoryMap } from "@/lib/world-queries";
import { Chronology } from "./chronology";
import { StoryMap } from "./story-map";
import { StyleEditor } from "./style-editor";

/** Tabs of the World Engine: the canon as it stands, then what governs it. */
export const WORLD_TABS = [
  { id: "canon", label: "Au canon" },
  { id: "story", label: "Histoire" },
  { id: "rules", label: "Règles" },
  { id: "bible", label: "Direction artistique" },
] as const;
type WorldTab = (typeof WORLD_TABS)[number]["id"];

const SEVERITY: Record<string, string> = {
  blocker: "Interdit",
  high: "Très important",
  medium: "Important",
  low: "À savoir",
};

function Empty({ children }: { children: ReactNode }) {
  return (
    <p
      data-testid="world-empty"
      className="max-w-prose rounded-card border border-dashed border-line p-6 text-sm text-ink-muted"
    >
      {children}
    </p>
  );
}

/** While a tab loads, or why it could not. */
function Waiting({ query, what }: { query: { error: Error | null }; what: string }) {
  return query.error ? (
    <p role="alert" className="text-sm text-danger">
      Impossible de charger {what} : {query.error.message}
    </p>
  ) : (
    <p className="text-sm text-ink-muted">Chargement…</p>
  );
}

/** Characters, places and props of the published canon, as their images. */
function CanonWall({ universeId, slug }: { universeId?: string; slug: string }) {
  const canon = useLibrary(universeId, {
    kind: null,
    lifecycles: [...LIBRARY_VIEWS[1].lifecycles],
    tags: [],
    q: "",
  });
  const items = (canon.data?.pages ?? []).flatMap((p) => p.items);
  if (!canon.data) return <Waiting query={canon} what="le canon" />;
  if (items.length === 0) {
    return (
      <Empty>
        Rien n’est encore au canon. Un personnage ou un lieu y entre depuis la dernière étape de son
        parcours, dans le Creative Lab.
      </Empty>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      <ul className={CARD_WALL} aria-label="Au canon">
        {items.map((e) => (
          <li key={e.id} className="max-w-full">
            <EntityCard entity={e} href={`/u/${slug}/library/${e.slug}`} />
          </li>
        ))}
      </ul>
      {canon.hasNextPage && (
        <Button
          variant="outline"
          className="self-center"
          disabled={canon.isFetchingNextPage}
          onClick={() => void canon.fetchNextPage()}
        >
          Afficher plus
        </Button>
      )}
    </div>
  );
}

/** The story as a map, and what the episode picked on it does to the world (M7-04). */
function StoryTab({ universeId, slug }: { universeId?: string; slug: string }) {
  const pathname = usePathname();
  const asked = useSearchParams().get("episode");
  const story = useStoryMap(universeId);
  const entities = useEntities(universeId);
  const episodes = story.data?.episodes ?? [];
  const picked = episodes.find((e) => String(e.number) === asked)?.number;
  const number = picked ?? openingEpisode(episodes);
  const episode = episodes.find((e) => e.number === number) ?? null;
  const events = useEpisodeEvents(universeId, episode);
  if (!story.data) return <Waiting query={story} what="l’histoire" />;
  if (!episode) return <Empty>L’histoire de cet univers n’a pas commencé.</Empty>;
  return (
    <div className="flex flex-col gap-8">
      <StoryMap
        story={story.data}
        slug={slug}
        selected={episode.number}
        onSelect={(n) => replaceUrl(`${pathname}?tab=story&episode=${n}`)}
      />
      <Chronology
        episode={episode}
        story={story.data}
        names={mapNames(story.data, entities.data ?? [])}
        slug={slug}
        events={events}
      />
    </div>
  );
}

function Rules({ universeId }: { universeId?: string }) {
  const rules = useRules(universeId);
  if (!rules.data) return <Waiting query={rules} what="les règles" />;
  const active = rules.data.filter((r) => r.enabled);
  if (active.length === 0) return <Empty>Aucune règle pour cet univers.</Empty>;
  return (
    <ul className="flex max-w-3xl flex-col gap-2">
      {active.map((r) => (
        <li
          key={r.id}
          data-testid="world-rule"
          className="flex items-start gap-4 rounded-card bg-panel px-4 py-3"
        >
          <span className="w-28 shrink-0 text-xs leading-5 text-ink-muted">
            {SEVERITY[r.severity] ?? r.severity}
          </span>
          <span className="text-sm">{r.description}</span>
        </li>
      ))}
    </ul>
  );
}

/** The art direction: the bible's words, the official style images and the guide, changed by
 * hand or from a style exploration (L2-06). */
function Bible({ universe }: { universe: Universe }) {
  const router = useRouter();
  const explore = useCreateExploration(universe.id);
  const [editing, setEditing] = useState(false);
  const bible = universe.bible_md;
  const style = universe.style;
  const guide = styleGuideOf(style);
  const format = typeof style.format === "string" ? style.format : null;
  const seconds = typeof style.episode_s === "number" ? style.episode_s : null;
  const images = styleMedia(style, assetContentUrl);
  const openViewer = useViewer(images);
  if (editing) {
    return (
      <div className="max-w-3xl">
        <StyleEditor
          universe={universe}
          onDone={() => setEditing(false)}
          onCancel={() => setEditing(false)}
        />
      </div>
    );
  }
  const written = Boolean(guide.trim()) || images.length > 0;
  return (
    <div className="flex max-w-3xl flex-col gap-4 text-sm leading-relaxed">
      {bible.trim() && <p className="max-w-prose text-base whitespace-pre-line">{bible.trim()}</p>}
      {!written && (
        <Empty>
          Aucun style officiel : explorez-en plusieurs dans le Lab, ou importez vos images.
        </Empty>
      )}
      {images.length > 0 && (
        <ul className="flex flex-wrap gap-3" aria-label="Images de style">
          {images.map((image, i) => (
            <li
              key={image.id}
              data-testid="style-image"
              data-asset-id={image.assetId}
              className="flex w-min flex-col gap-1"
            >
              <Zoomable label={image.label} onOpen={() => openViewer(i)}>
                {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */}
                <img
                  src={image.src}
                  alt={image.label}
                  className="block h-48 w-auto max-w-none rounded-chip"
                  draggable={false}
                />
              </Zoomable>
              {i === 0 && (
                <span className="text-xs text-ink-muted">Suivie par chaque nouvelle image</span>
              )}
            </li>
          ))}
        </ul>
      )}
      {guide.trim() && (
        <p className="max-w-prose whitespace-pre-line" data-testid="world-style-guide">
          {guide.trim()}
        </p>
      )}
      {(format || seconds) && (
        <p className="text-ink-muted">
          {[format && `Format ${format}`, seconds && `épisodes de ${seconds} s`]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant={written ? "outline" : undefined}
          disabled={explore.isPending}
          data-testid="explore-style"
          onClick={() =>
            explore.mutate("style", {
              onSuccess: (x) => router.push(`/u/${universe.slug}/lab/${x.id}`),
            })
          }
        >
          <Palette aria-hidden="true" />
          {written ? "Explorer un autre style" : "Explorer des styles"}
        </Button>
        <Button variant="outline" data-testid="edit-style" onClick={() => setEditing(true)}>
          <Pencil aria-hidden="true" />
          Modifier le style
        </Button>
        {explore.isError && (
          <p role="alert" className="text-xs text-danger">
            {explore.error.message}
          </p>
        )}
      </div>
    </div>
  );
}

/**
 * `/u/[universe]/world` (docs/plan.md 17.5, S12; ST-21): the World Engine as it stands, what is
 * in the canon, what happened, the rules and the art direction. The canon changes through
 * an entry a person approves, the style by hand (L2-06).
 */
export function WorldScreen({ universeSlug }: { universeSlug: string }) {
  const pathname = usePathname();
  const asked = useSearchParams().get("tab");
  const tab: WorldTab = WORLD_TABS.find((t) => t.id === asked)?.id ?? "canon";
  const universe = useUniverseBySlug(universeSlug);
  const u = universe.data;
  if (universe.isSuccess && u === null) {
    return <p className="p-8 text-sm text-ink-muted">Univers « {universeSlug} » introuvable.</p>;
  }
  return (
    <div className="flex flex-col gap-6 p-8">
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold">World Engine</h1>
        <p className="text-sm text-ink-muted">
          Ce qui est vrai dans {u?.name ?? "cet univers"}, d’un épisode à l’autre.
        </p>
      </header>
      <nav aria-label="World Engine" className="flex flex-wrap gap-1">
        {WORLD_TABS.map((t) => (
          <Link
            key={t.id}
            href={t.id === "canon" ? pathname : `${pathname}?tab=${t.id}`}
            aria-current={t.id === tab ? "page" : undefined}
            className={cn(
              "inline-flex h-9 items-center rounded-chip px-3.5 text-sm",
              t.id === tab
                ? "bg-overlay font-semibold text-ink"
                : "text-ink-muted hover:bg-raised hover:text-ink",
            )}
          >
            {t.label}
          </Link>
        ))}
      </nav>
      <div data-testid="world-tab" data-tab={tab}>
        {tab === "canon" && <CanonWall universeId={u?.id} slug={universeSlug} />}
        {tab === "story" && <StoryTab universeId={u?.id} slug={universeSlug} />}
        {tab === "rules" && <Rules universeId={u?.id} />}
        {tab === "bible" && u && <Bible universe={u} />}
      </div>
    </div>
  );
}
