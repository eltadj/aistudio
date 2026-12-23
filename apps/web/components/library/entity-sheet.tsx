"use client";

import { AtSign } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { EntityReferences } from "@/components/capsule/reference-board";
import { CapsuleGrid } from "@/components/canon/capsule-grid";
import { CoreAttributes } from "@/components/canon/golden-record";
import { HistoryList } from "@/components/canon/history-list";
import { QueryState } from "@/components/canon/query-state";
import { StatePanel } from "@/components/canon/state-panel";
import { WorldTimeScrubber } from "@/components/canon/world-time-scrubber";
import { useFrame } from "@/components/frame/frame-provider";
import { VersionNotice, Versions } from "@/components/library/versions";
import { EntityVoice } from "@/components/library/entity-voice";
import { Wardrobe } from "@/components/library/wardrobe";
import { Zoomable } from "@/components/media/zoomable";
import { useScreenContext } from "@/components/selection-provider";
import { StageTab } from "@/components/stage/stage-tab";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { TagChip } from "@/components/studio/tag-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { episodeRange, episodeStops, type Names } from "@/lib/canon";
import { subjectKind } from "@/lib/copilot";
import { initials, isEntityKind, kindName } from "@/lib/entity";
import { useViewer } from "@/lib/viewer";
import { assetContentUrl } from "@/lib/browser-api";
import { type LibraryEntity, capsuleLine, thumbnailRatio, thumbnailUrl } from "@/lib/library";
import { replaceUrl } from "@/lib/url";
import {
  useCapsule,
  useEntities,
  useEntityHistory,
  useEntityState,
  useGoldenRecord,
  useLibraryEntity,
  useUniverseBySlug,
} from "@/lib/queries";

/** Tabs of the sheet (docs/plan.md 17.2). */
export const SHEET_TABS = [
  { id: "identity", label: "Identité" },
  { id: "references", label: "Références" },
  { id: "outfits", label: "Tenues" },
  { id: "voice", label: "Voix" },
  { id: "stage", label: "Plateau" },
  { id: "versions", label: "Versions" },
  { id: "state", label: "État dans le temps" },
  { id: "history", label: "Historique" },
] as const;
type SheetTab = (typeof SHEET_TABS)[number]["id"];

/** Kinds that have a wardrobe (L2-02) and a voice (L2-07). */
const WEARERS: readonly string[] = ["character", "creature"];

/** Some tabs are only for whoever has a wardrobe, a voice, or a stage (M9-01). */
function hasTab(kind: string | undefined, tab: SheetTab): boolean {
  if (tab === "outfits" || tab === "voice") return kind !== undefined && WEARERS.includes(kind);
  return tab !== "stage" || kind === "location";
}

function tabOf(value: string | null): SheetTab {
  return SHEET_TABS.find((t) => t.id === value)?.id ?? "identity";
}

/** Who the entity is at a glance: main image, name, badge, kind, summary, tags. */
function SheetHeader({ entity }: { entity: LibraryEntity }) {
  const { mentionInClaude } = useFrame();
  const src = thumbnailUrl(entity);
  const ratio = thumbnailRatio(entity);
  const openViewer = useViewer(
    src && entity.image_asset_id
      ? [
          {
            id: entity.image_asset_id,
            assetId: entity.image_asset_id,
            kind: "image",
            label: entity.name,
            src: assetContentUrl(entity.image_asset_id),
            thumbSrc: src,
            width: entity.thumbnail_width ?? null,
            height: entity.thumbnail_height ?? null,
            durationMs: null,
            fps: null,
            mime: null,
            bytes: null,
            sha256: null,
          },
        ]
      : [],
  );
  // The entity on screen is Claude's context while none of its images is picked (ST-22).
  useScreenContext([
    {
      kind: "entity",
      id: entity.id,
      label: entity.name,
      thumbUrl: src,
      ratio,
      subject: subjectKind(entity.kind),
    },
  ]);
  return (
    <header className="flex gap-5" data-testid="entity-sheet-header">
      <div className="flex h-36 w-28 shrink-0 items-center justify-center overflow-hidden rounded-card border border-line bg-canvas">
        {src ? (
          <Zoomable
            label={`l’image principale de ${entity.name}`}
            onOpen={() => openViewer(0)}
            className="flex h-full w-full items-center justify-center"
          >
            {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio */}
            <img
              src={src}
              alt={`Image principale de ${entity.name}`}
              data-testid="entity-sheet-image"
              style={{ aspectRatio: String(ratio) }}
              className={ratio < 28 / 36 ? "h-full object-contain" : "w-full object-contain"}
            />
          </Zoomable>
        ) : (
          <Thumb
            alt=""
            seed={entity.id}
            label={initials(entity.name)}
            ratio="28 / 36"
            rounded="rounded-none"
            className="h-full w-full text-3xl"
          />
        )}
      </div>
      <div className="min-w-0 flex-1 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold">{entity.name}</h1>
          <LifecycleBadge lifecycle={entity.lifecycle} capsuleVersion={entity.capsule_version} />
        </div>
        <p className="text-xs text-ink-muted">
          {kindName(entity.kind)} · <span className="font-mono">{entity.slug}</span> ·{" "}
          {capsuleLine(entity)}
        </p>
        {entity.description_short && <p className="text-sm">{entity.description_short}</p>}
        {entity.tags.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {entity.tags.map((tag) => (
              <TagChip key={tag} label={tag} />
            ))}
          </div>
        )}
      </div>
      <div className="shrink-0">
        <Button
          variant="outline"
          size="sm"
          onClick={() =>
            mentionInClaude({
              id: entity.id,
              slug: entity.slug,
              name: entity.name,
              kind: isEntityKind(entity.kind) ? entity.kind : undefined,
              lifecycle: entity.lifecycle,
              thumbnailUrl: src,
              summary: entity.description_short || null,
            })
          }
        >
          <AtSign aria-hidden="true" />
          Mentionner à Claude
        </Button>
      </div>
    </header>
  );
}

/**
 * `/u/[universe]/library/[entity]` (docs/plan.md 17.5, S9): the entity's header, then tabs:
 * identity (core attributes and where they come from), references (the candidates to review,
 * then the capsule), versions, state at a story time, history. The tab is in the URL (`?tab=`).
 */
export function EntitySheet({
  universeSlug,
  entitySlug,
}: {
  universeSlug: string;
  entitySlug: string;
}) {
  const pathname = usePathname();
  const tab = tabOf(useSearchParams().get("tab"));
  const universe = useUniverseBySlug(universeSlug);
  const card = useLibraryEntity(universe.data?.id, entitySlug);
  const entities = useEntities(universe.data?.id);
  const entity = card.data ?? undefined;
  const names: Names = useMemo(
    () => new Map((entities.data ?? []).map((e) => [e.id, e.name])),
    [entities.data],
  );

  const record = useGoldenRecord(entity?.id);
  const history = useEntityHistory(entity?.id);
  const capsule = useCapsule(entity?.id);
  const range = episodeRange(history.data ?? []);
  const stops = episodeStops(history.data ?? []);
  const [chosen, setChosen] = useState<number | null>(null);
  const episode = chosen ?? range[1];
  const state = useEntityState(entity?.id, history.isSuccess ? episode : undefined);

  if (universe.isSuccess && universe.data === null) {
    return <p className="p-8 text-sm text-ink-muted">Univers « {universeSlug} » introuvable.</p>;
  }
  if (card.isSuccess && !entity) {
    return <p className="p-8 text-sm text-ink-muted">Entité « {entitySlug} » introuvable.</p>;
  }
  const library = `/u/${universeSlug}/library`;
  return (
    <div className="space-y-6 p-8">
      <nav aria-label="Fil d'Ariane" className="text-xs text-ink-muted">
        <Link href={library} className="hover:underline">
          {universe.data?.name ?? universeSlug} · Bibliothèque
        </Link>
      </nav>
      {entity ? (
        <SheetHeader entity={entity} />
      ) : (
        <p className="text-sm text-ink-muted">Chargement de l’entité…</p>
      )}

      <Tabs
        value={tab}
        onValueChange={(next) =>
          replaceUrl(next === "identity" ? pathname : `${pathname}?tab=${next}`)
        }
      >
        <TabsList aria-label="Fiche de l'entité">
          {SHEET_TABS.filter((t) => hasTab(entity?.kind, t.id)).map((t) => (
            <TabsTrigger key={t.id} value={t.id}>
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>

        <TabsContent value="identity" className="space-y-3">
          <h2 className="text-sm font-medium text-ink-muted">Ce qui ne change jamais</h2>
          <QueryState query={record} label="données de l'entité">
            {(data) => <CoreAttributes record={data} history={history.data ?? []} />}
          </QueryState>
        </TabsContent>

        <TabsContent value="references" className="space-y-6">
          {entity && (
            <EntityReferences
              entityId={entity.id}
              keyboard={tab === "references"}
              onlyWhenCandidates
            />
          )}
          {entity && <VersionNotice entity={entity} href={`${pathname}?tab=versions`} />}
          <CapsuleGrid query={capsule} />
        </TabsContent>

        {entity && WEARERS.includes(entity.kind) && (
          <TabsContent value="outfits">
            <Wardrobe entity={entity} universeId={universe.data?.id} universeSlug={universeSlug} />
          </TabsContent>
        )}

        {entity && WEARERS.includes(entity.kind) && (
          <TabsContent value="voice">
            <EntityVoice
              entity={entity}
              universeId={universe.data?.id}
              universeSlug={universeSlug}
            />
          </TabsContent>
        )}

        {entity?.kind === "location" && (
          <TabsContent value="stage">
            <StageTab entityId={entity.id} name={entity.name} />
          </TabsContent>
        )}

        <TabsContent value="versions">{entity && <Versions entity={entity} />}</TabsContent>

        <TabsContent value="state" className="space-y-3">
          <WorldTimeScrubber range={range} stops={stops} value={episode} onChange={setChosen} />
          <QueryState query={state} label="états">
            {(data) => (
              <StatePanel
                state={data}
                episode={episode}
                names={names}
                stale={state.isPlaceholderData}
              />
            )}
          </QueryState>
        </TabsContent>

        <TabsContent value="history">
          <QueryState query={history} label="événements">
            {(events) => <HistoryList events={events} names={names} />}
          </QueryState>
        </TabsContent>
      </Tabs>
    </div>
  );
}
