"use client";

import { Captions, Check, Download, FileVideo, LoaderCircle, Package, X } from "lucide-react";
import Link from "next/link";
import { Zoomable } from "@/components/media/zoomable";
import { MediaCard } from "@/components/media/media-card";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { useApproveReference, useRetireReference } from "@/lib/capsule-queries";
import {
  EXPORT_FILES,
  type Episode,
  type ExportFile,
  type Montage,
  shotNumber,
} from "@/lib/episode";
import { useMontage } from "@/lib/episode-queries";
import { assetMedia } from "@/lib/lab";
import { formatBytes, formatDuration } from "@/lib/media";
import { downloadUrl, useViewer } from "@/lib/viewer";

type Proposed = Montage["proposed"][number];
const PUBLISH = ["direct", "close", "moment"];
const ICONS: Partial<Record<ExportFile["key"], typeof FileVideo>> = {
  subtitles: Captions,
  timeline: Package,
};

function Save({ file, label }: { file: ExportFile; label: string }) {
  return (
    <Button asChild variant="outline" size="sm">
      <a
        href={downloadUrl(file.asset.id)}
        download={file.name}
        data-testid={`download-${file.key}`}
        aria-label={`Télécharger ${label}`}
      >
        <Download aria-hidden="true" />
        Télécharger
      </a>
    </Button>
  );
}

/** The files of a published episode: three to publish, what goes with them, and the images it
 * gives back to its characters and places. */
export function ExportView({
  montage,
  busy = false,
  srcOf = assetContentUrl,
  libraryHref = null,
  onOpen,
  onDecide,
}: {
  montage: Pick<Montage, "files" | "proposed">;
  busy?: boolean;
  srcOf?: (assetId: string) => string;
  libraryHref?: string | null;
  onOpen?: (assetId: string) => void;
  onDecide?: (item: Proposed, verdict: "approve" | "reject") => void;
}) {
  const films = montage.files.filter((f) => PUBLISH.includes(f.key));
  const others = montage.files.filter((f) => !PUBLISH.includes(f.key));
  return (
    <div className="flex max-w-6xl flex-col gap-8" data-testid="export">
      <section aria-label="Vidéos à publier" className="flex flex-col gap-3">
        <div>
          <h2 className="text-lg font-semibold">À publier</h2>
          <p className="max-w-prose text-sm text-ink-muted">
            Le même épisode, trois ouvertures : publiez-en une par plateforme, ou l’une après
            l’autre, et gardez celle qui retient le mieux.
          </p>
        </div>
        <ul className="flex flex-wrap gap-5">
          {films.map((file) => {
            const words = EXPORT_FILES[file.key];
            const poster = file.asset.thumbnail_asset_id;
            const media = {
              ...assetMedia(file.asset, words.label),
              src: srcOf(file.asset.id),
              thumbSrc: poster ? srcOf(poster) : null,
            };
            const size = [file.asset.width, file.asset.height].join(" × ");
            return (
              <li
                key={file.key}
                data-testid="export-film"
                data-key={file.key}
                className="flex w-52 flex-col gap-3"
              >
                <Zoomable
                  label={`${words.label}, ${formatDuration(file.asset.duration_ms)}`}
                  onOpen={() => onOpen?.(file.asset.id)}
                >
                  <MediaCard item={media} width={208} height={370} />
                </Zoomable>
                <div>
                  <h3 className="text-sm font-semibold">{words.label}</h3>
                  <p className="text-xs text-ink-muted tabular-nums">
                    {size} · {formatDuration(file.asset.duration_ms)} ·{" "}
                    {formatBytes(file.asset.bytes)}
                  </p>
                </div>
                <Save file={file} label={words.label} />
              </li>
            );
          })}
        </ul>
      </section>
      {others.length > 0 && (
        <section aria-label="Autres fichiers" className="flex max-w-3xl flex-col gap-2">
          <h2 className="text-lg font-semibold">Pour aller plus loin</h2>
          <ul className="flex flex-col divide-y divide-line">
            {others.map((file) => {
              const words = EXPORT_FILES[file.key];
              const Icon = ICONS[file.key] ?? FileVideo;
              return (
                <li key={file.key} className="flex flex-wrap items-center gap-3 py-3">
                  <Icon aria-hidden="true" className="size-5 shrink-0 text-ink-muted" />
                  <div className="min-w-48 flex-1">
                    <p className="text-sm font-medium">{words.label}</p>
                    <p className="text-xs text-ink-muted">{words.hint}</p>
                  </div>
                  <span className="text-xs text-ink-muted tabular-nums">
                    {formatBytes(file.asset.bytes)}
                  </span>
                  <Save file={file} label={words.label} />
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {montage.proposed.length > 0 && (
        <section
          aria-label="Images proposées comme références"
          className="flex flex-col gap-3"
          data-testid="proposed-references"
        >
          <div>
            <h2 className="text-lg font-semibold">Pour les prochains épisodes</h2>
            <p className="max-w-prose text-sm text-ink-muted">
              Ces images de l’épisode peuvent servir de références. Approuvez celles qui sont
              fidèles ; aucune n’est utilisée sans vous.
            </p>
          </div>
          <ul className="flex flex-wrap gap-4">
            {montage.proposed.map((item) => (
              <ProposedCard
                key={item.item_id}
                item={item}
                busy={busy}
                srcOf={srcOf}
                onOpen={onOpen}
                onDecide={onDecide}
              />
            ))}
          </ul>
          {libraryHref && (
            <Link href={libraryHref} className="self-start text-sm underline underline-offset-4">
              Voir tout ce qui attend une décision
            </Link>
          )}
        </section>
      )}
    </div>
  );
}

function ProposedCard({
  item,
  busy,
  srcOf,
  onOpen,
  onDecide,
}: {
  item: Proposed;
  busy: boolean;
  srcOf: (assetId: string) => string;
  onOpen?: (assetId: string) => void;
  onDecide?: (item: Proposed, verdict: "approve" | "reject") => void;
}) {
  const ratio = item.asset.width && item.asset.height ? item.asset.width / item.asset.height : 1;
  const said = {
    candidate:
      item.identity === null
        ? "Ressemblance à vérifier à l’œil"
        : `Ressemblance ${Math.round(item.identity * 100)}\u202f%`,
    approved: "Approuvée",
    retired: "Écartée",
  }[item.status];
  return (
    <li
      data-testid="proposed-reference"
      data-status={item.status}
      data-asset-id={item.asset.id}
      className="flex w-40 flex-col gap-2"
    >
      <Zoomable
        label={`${item.entity_name}, plan ${shotNumber(item.shot_key)}`}
        onOpen={() => onOpen?.(item.asset.id)}
      >
        <Thumb
          src={srcOf(item.asset.thumbnail_asset_id ?? item.asset.id)}
          alt=""
          seed={item.item_id}
          ratio={String(ratio)}
          label=""
          className="w-40"
        />
      </Zoomable>
      <div>
        <p className="text-sm font-medium">{item.entity_name}</p>
        <p className="text-xs text-ink-muted">Plan {shotNumber(item.shot_key)}</p>
        <p
          className={
            item.status === "approved" ? "text-xs text-approved" : "text-xs text-ink-muted"
          }
        >
          {said}
        </p>
      </div>
      {item.status === "candidate" && onDecide && (
        <div className="flex gap-1">
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            aria-label={`Approuver l’image de ${item.entity_name}`}
            onClick={() => onDecide(item, "approve")}
          >
            <Check aria-hidden="true" />
            Approuver
          </Button>
          <Button
            variant="ghost"
            size="icon-xs"
            disabled={busy}
            aria-label={`Écarter l’image de ${item.entity_name}`}
            onClick={() => onDecide(item, "reject")}
          >
            <X aria-hidden="true" />
          </Button>
        </div>
      )}
    </li>
  );
}

/** Tab « Export »: the files, once the montage is approved. */
export function ExportTab({ episode }: { episode: Episode }) {
  const query = useMontage(episode.id, true);
  const approve = useApproveReference();
  const retire = useRetireReference();
  const montage = query.data;
  const shown = [
    ...(montage?.files ?? [])
      .filter((f) => f.asset.kind === "video")
      .map((f) => assetMedia(f.asset, EXPORT_FILES[f.key].label)),
    ...(montage?.proposed ?? []).map((p) =>
      assetMedia(p.asset, `${p.entity_name}, plan ${shotNumber(p.shot_key)}`),
    ),
  ];
  const open = useViewer(shown);
  if (episode.status === "publishing" || query.isPending) {
    return (
      <div
        role="status"
        data-testid="export-pending"
        className="flex flex-col items-center gap-3 rounded-card bg-panel p-16 text-sm text-ink-muted"
      >
        <LoaderCircle aria-hidden="true" className="size-7 motion-safe:animate-spin" />
        {episode.doing === "export" && episode.total > 0
          ? `Les fichiers se préparent en pleine qualité : ${episode.done} sur ${episode.total}`
          : "L’épisode se publie"}
      </div>
    );
  }
  if (!montage) {
    return (
      <p role="alert" className="text-sm text-danger">
        Les fichiers ne se chargent pas : {query.error?.message}{" "}
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Réessayer
        </Button>
      </p>
    );
  }
  const error = approve.error ?? retire.error;
  const waiting = montage.proposed.find((p) => p.status === "candidate");
  return (
    <>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error.message}
        </p>
      )}
      <ExportView
        montage={montage}
        busy={approve.isPending || retire.isPending}
        libraryHref={waiting ? `/inbox?item=${waiting.item_id}` : null}
        onOpen={(assetId) => open(shown.findIndex((m) => m.assetId === assetId))}
        onDecide={(item, verdict) =>
          verdict === "approve"
            ? approve.mutate({ itemId: item.item_id, anchor: false })
            : retire.mutate({ itemId: item.item_id, reason: "Pas assez fidèle" })
        }
      />
    </>
  );
}
