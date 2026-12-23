"use client";

import { ArrowRight, Columns2, History, Stamp, Undo2 } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useId, useState } from "react";
import { Zoomable } from "@/components/media/zoomable";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { useApproveChangeSet, useRejectChangeSet } from "@/lib/canon-queries";
import { entryEpisode, episodeLabel } from "@/lib/canon-entry";
import { formatAgo } from "@/lib/format";
import type { MediaItem } from "@/lib/media";
import { toast } from "@/lib/toast";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";
import {
  assetMedia,
  authorLabel,
  type CapsuleVersion,
  type CapsuleVersions,
  changeLine,
  itemLabel,
  profileChanges,
  type ProfileRevision,
  sinceLabel,
  versionDiff,
  type VersionItem,
} from "@/lib/versions";
import {
  useCapsuleVersions,
  useProfileRevisions,
  usePublishVersion,
  useRestoreProfile,
  useRestoreVersion,
} from "@/lib/versions-queries";
import { useViewer } from "@/lib/viewer";

type SrcOf = (assetId: string) => string;
interface EntityRef {
  id: string;
  name: string;
  lifecycle: string;
}

/** Thumbnails of a set of references, each at its real ratio; one opens the viewer. */
function Strip({
  items,
  version,
  srcOf,
  empty,
  tone,
}: {
  items: readonly VersionItem[];
  version: number;
  srcOf: SrcOf;
  empty?: string;
  /** Edge of the images: added (green), removed (red), or none. */
  tone?: "added" | "removed";
}) {
  const media: MediaItem[] = items.map((i) => assetMedia(i.asset, itemLabel(i, version)));
  const open = useViewer(media);
  if (items.length === 0) return empty ? <p className="text-xs text-ink-muted">{empty}</p> : null;
  return (
    <ul className="flex flex-wrap items-end gap-2">
      {items.map((item, index) => {
        const width = item.asset.width ?? 1;
        const height = item.asset.height ?? 1;
        const label = media[index]!.label;
        return (
          <li key={item.asset.id} data-testid="version-reference" data-asset-id={item.asset.id}>
            <Zoomable label={label} onOpen={() => open(index)}>
              {item.asset.kind === "audio" ? (
                <span className="flex h-20 w-16 items-center justify-center rounded-chip bg-raised text-xs">
                  Voix
                </span>
              ) : (
                /* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */
                <img
                  src={srcOf(item.asset.thumbnail_asset_id ?? item.asset.id)}
                  alt={label}
                  title={label}
                  loading="lazy"
                  style={{ aspectRatio: `${width} / ${height}` }}
                  className={cn(
                    "h-20 w-auto rounded-chip object-contain",
                    tone === "added" && "ring-2 ring-approved",
                    tone === "removed" && "opacity-70 ring-2 ring-danger",
                    !tone && item.anchor && "ring-2 ring-candidate",
                  )}
                />
              )}
            </Zoomable>
          </li>
        );
      })}
    </ul>
  );
}

/** What two versions have apart, and their official images side by side when they differ. */
export function VersionComparison({
  versions,
  srcOf = assetContentUrl,
}: {
  versions: readonly CapsuleVersion[];
  srcOf?: SrcOf;
}) {
  const ids = [useId(), useId()] as const;
  const last = versions.at(-1)!;
  const [pair, setPair] = useState<[number, number]>([versions.at(-2)!.version, last.version]);
  const at = (n: number) => versions.find((v) => v.version === n) ?? last;
  const [a, b] = [at(pair[0]), at(pair[1])];
  const diff = versionDiff(a, b);
  const faces = diff.official
    ? [
        assetMedia(diff.official.a.asset, itemLabel(diff.official.a, a.version)),
        assetMedia(diff.official.b.asset, itemLabel(diff.official.b, b.version)),
      ]
    : [];
  const openFaces = useViewer(faces);
  const side = (index: 0 | 1, value: number) => (
    <label htmlFor={ids[index]} className="flex items-center gap-1.5 text-sm">
      <span className="sr-only">{index === 0 ? "Première version" : "Deuxième version"}</span>
      <select
        id={ids[index]}
        data-testid={index === 0 ? "compare-a" : "compare-b"}
        value={value}
        onChange={(e) => {
          const next = Number(e.target.value);
          setPair(index === 0 ? [next, pair[1]] : [pair[0], next]);
        }}
        className="h-8 rounded-chip border border-line-strong bg-raised px-2 text-sm"
      >
        {versions.map((v) => (
          <option key={v.version} value={v.version}>
            Version {v.version}
          </option>
        ))}
      </select>
    </label>
  );
  const same = a.version === b.version || (!diff.onlyA.length && !diff.onlyB.length);
  return (
    <section
      aria-label="Comparer deux versions"
      data-testid="version-comparison"
      className="space-y-4 rounded-card bg-panel p-4"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-2 text-sm font-medium">Comparer</h2>
        {side(0, a.version)}
        <ArrowRight aria-hidden="true" className="size-4 text-ink-muted" />
        {side(1, b.version)}
        {diff.official && (
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            data-testid="compare-official"
            onClick={() => openFaces(1, { compareWith: faces[0]!.id })}
          >
            <Columns2 aria-hidden="true" />
            Comparer les images officielles
          </Button>
        )}
      </div>
      {same && !diff.official ? (
        <p className="text-sm text-ink-muted">
          {a.version === b.version
            ? "Choisissez deux versions différentes."
            : "Ces deux versions ont les mêmes références."}
        </p>
      ) : (
        <div className="grid gap-4 md:grid-cols-3">
          <Column title={`Seulement dans la version ${a.version}`} testId="only-a">
            <Strip
              items={diff.onlyA}
              version={a.version}
              srcOf={srcOf}
              tone="removed"
              empty="Aucune"
            />
          </Column>
          <Column title={`Seulement dans la version ${b.version}`} testId="only-b">
            <Strip
              items={diff.onlyB}
              version={b.version}
              srcOf={srcOf}
              tone="added"
              empty="Aucune"
            />
          </Column>
          <Column title="Dans les deux" testId="in-both">
            <Strip items={diff.both} version={b.version} srcOf={srcOf} empty="Aucune" />
          </Column>
        </div>
      )}
    </section>
  );
}

function Column({
  title,
  testId,
  children,
}: {
  title: string;
  testId: string;
  children: ReactNode;
}) {
  return (
    <div className="space-y-2" data-testid={testId}>
      <h3 className="text-xs text-ink-muted">{title}</h3>
      {children}
    </div>
  );
}

/** What the references validated since would change, and « Publier la version N ». */
function NextVersion({
  data,
  busy,
  srcOf,
  onPublish,
}: {
  data: CapsuleVersions;
  busy: boolean;
  srcOf: SrcOf;
  onPublish: (episode: number) => void;
}) {
  const episodeId = useId();
  const last = data.versions.at(-1)!;
  const [episode, setEpisode] = useState(last.since.episode);
  const { added, removed } = data.working;
  return (
    <section
      aria-label="Prochaine version"
      data-testid="next-version"
      className="space-y-3 rounded-card border border-candidate/60 bg-panel p-4"
    >
      <div>
        <h2 className="text-sm font-semibold">Des références ont changé</h2>
        <p className="text-sm text-ink-muted" data-testid="next-version-changes">
          {changeLine(added.length, removed.length)}. L’histoire garde la version {last.version}{" "}
          tant que vous ne publiez pas.
        </p>
      </div>
      <ul className="flex flex-wrap gap-2" aria-label="Références qui changent">
        {[...added.map((a) => [a, true] as const), ...removed.map((a) => [a, false] as const)].map(
          ([a, isNew]) => (
            <li key={a.id} data-testid="next-version-image" data-new={isNew}>
              <Thumb
                src={a.kind === "audio" ? null : srcOf(a.thumbnail_asset_id ?? a.id)}
                alt={isNew ? "Référence ajoutée" : "Référence retirée"}
                seed={a.id}
                label={a.kind === "audio" ? "Voix" : undefined}
                ratio={`${a.width ?? 1} / ${a.height ?? 1}`}
                className={cn(
                  "h-14 w-auto ring-2",
                  isNew ? "ring-approved" : "opacity-60 ring-danger",
                )}
              />
            </li>
          ),
        )}
      </ul>
      <form
        className="flex flex-wrap items-center gap-x-4 gap-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          onPublish(episode);
        }}
      >
        <label htmlFor={episodeId} className="flex items-center gap-2 text-sm">
          À partir de l’épisode
          <input
            id={episodeId}
            data-testid="version-episode"
            type="number"
            min={0}
            step={1}
            value={episode}
            disabled={busy}
            onChange={(e) => setEpisode(Math.max(0, Math.floor(Number(e.target.value) || 0)))}
            className="h-8 w-16 rounded-chip border border-line-strong bg-raised px-2 text-sm"
          />
        </label>
        <Button type="submit" disabled={busy} data-testid="publish-version">
          <Stamp aria-hidden="true" />
          {busy ? "Publication…" : `Publier la version ${last.version + 1}`}
        </Button>
        <span className="text-xs text-ink-muted">
          Gratuit. Les épisodes d’avant ne changent pas.
        </span>
      </form>
    </section>
  );
}

export function VersionsView({
  entity,
  data,
  now,
  busy = false,
  error = null,
  srcOf = assetContentUrl,
  onPublish,
  onApprove,
  onReject,
  onRestore,
}: {
  entity: EntityRef;
  data: CapsuleVersions;
  now: number;
  busy?: boolean;
  error?: string | null;
  srcOf?: SrcOf;
  onPublish: (episode: number) => void;
  onApprove: (changeSetId: string) => void;
  onReject: (changeSetId: string) => void;
  onRestore: (version: number) => void;
}) {
  const [asked, setAsked] = useState<number | null>(null);
  const { versions, pending } = data;
  if (versions.length === 0) {
    return (
      <p className="text-sm text-ink-muted" data-testid="versions-empty">
        {entity.name} aura une première version à son entrée dans l’histoire. Les références que
        vous validez d’ici là en feront partie.
      </p>
    );
  }
  return (
    <div className="space-y-6">
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {pending ? (
        <section
          aria-label="Version proposée"
          data-testid="pending-version"
          className="flex flex-wrap items-center gap-3 rounded-card border border-candidate/60 bg-panel p-4"
        >
          <p className="mr-auto text-sm">
            Une nouvelle version attend votre décision, à partir de :{" "}
            {episodeLabel(entryEpisode(pending))}.
            {pending.author_kind !== "human" && (
              <span className="text-ink-muted"> Proposée par Claude.</span>
            )}
          </p>
          <Button variant="outline" disabled={busy} onClick={() => onReject(pending.id)}>
            Refuser
          </Button>
          <Button disabled={busy} onClick={() => onApprove(pending.id)}>
            <Stamp aria-hidden="true" />
            Publier
          </Button>
        </section>
      ) : (
        data.working.changed && (
          <NextVersion
            key={`next-${versions.length}`}
            data={data}
            busy={busy}
            srcOf={srcOf}
            onPublish={onPublish}
          />
        )
      )}
      {versions.length > 1 && (
        <VersionComparison key={`compare-${versions.length}`} versions={versions} srcOf={srcOf} />
      )}
      <ol className="space-y-3" data-testid="capsule-versions" aria-label="Versions publiées">
        {[...versions].reverse().map((v) => {
          const before = versions.find((x) => x.version === v.version - 1);
          const diff = before ? versionDiff(before, v) : null;
          return (
            <li
              key={v.version}
              data-testid="capsule-version"
              data-version={v.version}
              className="space-y-3 rounded-card border border-line p-4"
            >
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <h2 className="font-semibold">Version {v.version}</h2>
                {v.in_force && (
                  <span className="rounded-chip bg-approved-soft px-1.5 py-0.5 text-xs text-approved">
                    En vigueur
                  </span>
                )}
                <p className="text-sm text-ink-muted">
                  {sinceLabel(v.since)} · publiée {formatAgo(v.published_at, now)}
                  {diff && ` · ${changeLine(diff.onlyB.length, diff.onlyA.length)}`}
                </p>
                {v.items && !(v.in_force && !data.working.changed) && asked !== v.version && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="ml-auto"
                    disabled={busy}
                    data-testid="restore-version"
                    onClick={() => setAsked(v.version)}
                  >
                    <Undo2 aria-hidden="true" />
                    Restaurer comme brouillon
                  </Button>
                )}
              </div>
              {asked === v.version && (
                <div
                  role="group"
                  aria-label={`Restaurer la version ${v.version}`}
                  className="flex flex-wrap items-center gap-2 rounded-chip bg-raised p-3 text-sm"
                >
                  <p className="mr-auto max-w-prose">
                    Vos références de travail redeviennent celles de la version {v.version}. Les
                    images validées depuis repassent « à valider ». L’histoire ne change pas tant
                    que vous ne publiez pas.
                  </p>
                  <Button variant="outline" size="sm" onClick={() => setAsked(null)}>
                    Annuler
                  </Button>
                  <Button
                    size="sm"
                    disabled={busy}
                    data-testid="confirm-restore"
                    onClick={() => {
                      setAsked(null);
                      onRestore(v.version);
                    }}
                  >
                    Restaurer
                  </Button>
                </div>
              )}
              {v.items ? (
                <Strip items={v.items} version={v.version} srcOf={srcOf} />
              ) : (
                <p className="text-sm text-danger">Le contenu de cette version est introuvable.</p>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** The revisions of the profile, latest first: what each changed, and taking one up again. */
export function ProfileRevisions({
  revisions,
  draft,
  now,
  busy = false,
  onRestore,
}: {
  revisions: readonly ProfileRevision[];
  /** Only a draft's profile changes; in the story, facts change with events. */
  draft: boolean;
  now: number;
  busy?: boolean;
  onRestore: (revision: ProfileRevision) => void;
}) {
  if (revisions.length < 2) return null;
  return (
    <section aria-label="Versions du profil" className="space-y-3">
      <h2 className="text-sm font-medium text-ink-muted">Profil</h2>
      <ol className="space-y-2" data-testid="profile-revisions">
        {revisions.map((r, index) => {
          const changes = profileChanges(revisions[index + 1]?.profile ?? null, r.profile);
          const first = index === revisions.length - 1;
          return (
            <li key={r.id} data-testid="profile-revision" className="border-t border-line pt-2">
              <div className="flex flex-wrap items-center gap-x-3 text-sm">
                <span className="font-medium">
                  {index === 0 ? "Profil actuel" : `Profil ${r.revision}`}
                </span>
                <span className="text-xs text-ink-muted">
                  {formatAgo(r.created_at, now)} · {authorLabel(r.source)}
                </span>
                {draft && index > 0 && !first && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="ml-auto"
                    disabled={busy}
                    onClick={() => onRestore(r)}
                  >
                    <Undo2 aria-hidden="true" />
                    Reprendre ce profil
                  </Button>
                )}
              </div>
              {!first && (
                <dl className="mt-1 grid grid-cols-[8rem_1fr] gap-x-3 gap-y-0.5 text-sm">
                  {changes.map((c) => (
                    <div key={c.key} className="contents">
                      <dt className="text-ink-muted">{c.label}</dt>
                      <dd>
                        {c.before && (
                          <del className="mr-2 text-ink-muted decoration-danger">{c.before}</del>
                        )}
                        {c.after && <ins className="no-underline">{c.after}</ins>}
                      </dd>
                    </div>
                  ))}
                  {changes.length === 0 && (
                    <dd className="col-span-2 text-ink-muted">Rien n’a changé.</dd>
                  )}
                </dl>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/** Tab « Versions » (L2-05): published versions, the next one, comparison, the profile. */
export function Versions({ entity }: { entity: EntityRef }) {
  const now = useNow();
  const versions = useCapsuleVersions(entity.id);
  const revisions = useProfileRevisions(entity.id);
  const publish = usePublishVersion(entity.id);
  const restore = useRestoreVersion(entity.id);
  const restoreProfile = useRestoreProfile(entity.id);
  const approve = useApproveChangeSet();
  const reject = useRejectChangeSet();
  const failure = [publish, restore, restoreProfile, approve, reject].find((m) => m.error)?.error;
  if (versions.isPending) {
    return <div aria-busy="true" className="h-40 animate-pulse rounded-card bg-raised" />;
  }
  if (versions.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Impossible de charger les versions : {versions.error.message}
      </p>
    );
  }
  const next = (versions.data.versions.at(-1)?.version ?? 0) + 1;
  return (
    <div className="space-y-8">
      <VersionsView
        entity={entity}
        data={versions.data}
        now={now}
        busy={[publish, restore, approve, reject].some((m) => m.isPending)}
        error={failure?.message ?? null}
        onPublish={(episode) =>
          publish.mutate(episode, {
            onSuccess: () =>
              toast(`Version ${next} de ${entity.name} publiée, ${sinceLabel({ episode })}`),
          })
        }
        onApprove={(id) => approve.mutate(id)}
        onReject={(id) => reject.mutate({ changeSetId: id, reason: "Refusée depuis les versions" })}
        onRestore={(version) =>
          restore.mutate(version, {
            onSuccess: () =>
              toast(`Références de la version ${version} restaurées comme brouillon`),
          })
        }
      />
      <ProfileRevisions
        revisions={revisions.data ?? []}
        draft={entity.lifecycle === "draft"}
        now={now}
        busy={restoreProfile.isPending}
        onRestore={(r) => restoreProfile.mutate(r.profile)}
      />
    </div>
  );
}

/** Above the references: those validated or removed since are not in the story yet. */
export function VersionNotice({ entity, href }: { entity: EntityRef; href: string }) {
  const { data } = useCapsuleVersions(entity.id);
  if (!data || (!data.working.changed && !data.pending)) return null;
  return (
    <p
      data-testid="version-notice"
      className="flex flex-wrap items-center gap-2 rounded-chip border border-candidate/60 px-3 py-2 text-sm"
    >
      <History aria-hidden="true" className="size-4 text-candidate" />
      <span>
        {data.pending
          ? "Une nouvelle version attend votre décision."
          : `L’histoire utilise encore la version ${data.versions.at(-1)?.version} : ${changeLine(data.working.added.length, data.working.removed.length)}.`}
      </span>
      <Link href={href} className="font-medium underline underline-offset-2">
        Voir les versions
      </Link>
    </p>
  );
}
