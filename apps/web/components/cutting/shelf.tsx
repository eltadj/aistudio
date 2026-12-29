"use client";

import { LoaderCircle, Play, Plus, Square, Upload } from "lucide-react";
import { type DragEvent, type ReactNode, useRef, useState } from "react";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { shotNumber } from "@/lib/episode";
import type { EditTake } from "@/lib/film";
import { EMPTY_GALLERY, type GalleryMedia } from "@/lib/gallery";
import { useUniverseGallery } from "@/lib/gallery-queries";
import type { Asset } from "@/lib/lab";
import { formatDuration } from "@/lib/media";
import { useSequence } from "@/lib/sequence";
import { cn } from "@/lib/utils";
import { type Carried, useDesk } from "./desk-context";

export interface Brought {
  asset: Asset;
  label: string;
}

/** A file of the universe, as the shelf shows it. */
export interface ShelfFile extends Brought {
  /** Where it comes from: « Importé », the exploration. */
  from: string;
}

/** What can be added to the film: the takes, the files of the universe, sounds, titles. */
export function Shelf({
  universeId,
  brought,
  importing,
  problem,
  onImport,
}: {
  universeId: string | undefined;
  brought: readonly Brought[];
  importing: boolean;
  problem: string | null;
  onImport: (files: File[]) => void;
}) {
  const [tab, setTab] = useState("takes");
  const file = (kinds: Asset["kind"][]): ShelfFile[] =>
    brought.filter((b) => kinds.includes(b.asset.kind)).map((b) => ({ ...b, from: "Importé" }));
  const bring = { importing, problem, onImport };
  return (
    <Tabs value={tab} onValueChange={setTab} className="flex min-h-0 flex-1 flex-col">
      <TabsList
        aria-label="Ce qu’on peut ajouter"
        className="shrink-0 gap-0 [&>button]:flex-auto [&>button]:justify-center [&>button]:px-1"
      >
        <TabsTrigger value="takes">Prises</TabsTrigger>
        <TabsTrigger value="files">Médias</TabsTrigger>
        <TabsTrigger value="sounds">Sons</TabsTrigger>
        <TabsTrigger value="titles">Titres</TabsTrigger>
      </TabsList>
      <div className="min-h-0 flex-1 overflow-y-auto pt-3 pr-1">
        <TabsContent value="takes" className="pt-3">
          <Takes />
        </TabsContent>
        <TabsContent value="files" className="flex flex-col gap-3 pt-3">
          <Import accept="video/*,image/*" label="Importer une vidéo ou une image" {...bring} />
          <UniverseFiles
            universeId={universeId}
            media={["video", "image"]}
            mine={file(["video", "image"])}
          />
        </TabsContent>
        <TabsContent value="sounds" className="flex flex-col gap-3 pt-3">
          <Import accept="audio/*" label="Importer une musique ou un son" {...bring} />
          <UniverseFiles universeId={universeId} media={["audio"]} mine={file(["audio"])} />
        </TabsContent>
        <TabsContent value="titles" className="pt-3">
          <Written />
        </TabsContent>
      </div>
    </Tabs>
  );
}

function useCarry(what: Carried) {
  const { carry, editable } = useDesk();
  return {
    draggable: editable,
    onDragStart: (event: DragEvent) => {
      carry(what);
      event.dataTransfer.effectAllowed = "copy";
      event.dataTransfer.setData("text/plain", "studio");
    },
    onDragEnd: () => carry(null),
  };
}

/** Something to add: a click puts it where the film is, or one drags it to the timeline. */
function Addable({
  what,
  name,
  detail,
  children,
  testId,
}: {
  what: Carried;
  name: string;
  detail?: ReactNode;
  children: ReactNode;
  testId: string;
}) {
  const { add, editable } = useDesk();
  const carry = useCarry(what);
  return (
    <button
      type="button"
      data-testid={testId}
      disabled={!editable}
      title="Cliquez pour l’ajouter ici, ou glissez-le dans le film"
      onClick={() => add(what)}
      {...carry}
      className="group flex w-full items-center gap-2 rounded-chip p-1 text-left text-xs hover:bg-raised disabled:opacity-60"
    >
      {children}
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="line-clamp-2 font-medium">{name}</span>
        {detail && <span className="truncate text-ink-muted">{detail}</span>}
      </span>
      <Plus
        aria-hidden="true"
        className="size-4 shrink-0 text-ink-muted opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100"
      />
      <span className="sr-only">Ajouter au film</span>
    </button>
  );
}

function TakeLine({ take, name, missing }: { take: EditTake; name: string; missing: boolean }) {
  const { srcOf, table } = useDesk();
  const still = take.asset.thumbnail_asset_id;
  return (
    <Addable
      what={{ kind: "take", take }}
      testId="shelf-take"
      name={`${name} · prise ${take.number}`}
      detail={
        <>
          {formatDuration(take.asset.duration_ms)}
          {take.kept && (missing ? " · pas dans le film" : " · gardée")}
        </>
      }
    >
      <Thumb
        src={still ? srcOf(still) : null}
        alt=""
        seed={take.take_id}
        label={String(take.number)}
        ratio={table.aspect.replace(":", " / ")}
        className={cn("w-9 shrink-0", !take.kept && "opacity-70")}
      />
    </Addable>
  );
}

function Takes() {
  const { table, edit } = useDesk();
  const [all, setAll] = useState(false);
  const there = new Set(edit.pieces.map((p) => p.shot_id));
  const others = table.takes.filter((t) => !t.kept).length;
  const shown = table.takes.filter((t) => all || t.kept);
  return (
    <div className="flex flex-col gap-1">
      {shown.map((take) => {
        const numbers = take.shot_ids.flatMap((id) => {
          const shot = table.shots.find((s) => s.id === id);
          return shot ? [shotNumber(shot.key)] : [];
        });
        return (
          <TakeLine
            key={take.take_id}
            take={take}
            name={`Plan ${numbers.join(" et ")}`}
            missing={!take.shot_ids.some((id) => there.has(id))}
          />
        );
      })}
      {others > 0 && (
        <Button variant="ghost" size="sm" onClick={() => setAll(!all)} className="self-start">
          {all ? "Seulement les prises gardées" : `Voir aussi les autres prises (${others})`}
        </Button>
      )}
    </div>
  );
}

function Import({
  accept,
  label,
  importing,
  problem,
  onImport,
}: {
  accept: string;
  label: string;
  importing: boolean;
  problem: string | null;
  onImport: (files: File[]) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const { editable } = useDesk();
  return (
    <div className="flex flex-col gap-2">
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept={accept}
        data-testid="import-file"
        onChange={(e) => {
          onImport([...(e.target.files ?? [])]);
          e.target.value = "";
        }}
      />
      <Button
        variant="outline"
        size="sm"
        disabled={importing || !editable}
        onClick={() => input.current?.click()}
      >
        {importing ? (
          <LoaderCircle aria-hidden="true" className="motion-safe:animate-spin" />
        ) : (
          <Upload aria-hidden="true" />
        )}
        {importing ? "Le fichier arrive" : label}
      </Button>
      {problem && (
        <p role="alert" className="text-xs text-danger">
          {problem}
        </p>
      )}
    </div>
  );
}

function UniverseFiles({
  universeId,
  media,
  mine,
}: {
  universeId: string | undefined;
  media: GalleryMedia[];
  mine: readonly ShelfFile[];
}) {
  const [one, setOne] = useState<GalleryMedia>(media[0]!);
  const [q, setQ] = useState("");
  const feed = useUniverseGallery(universeId, { ...EMPTY_GALLERY, media: one, q });
  const { table } = useDesk();
  // Its takes have their own tab.
  const known = new Set([...mine, ...table.takes].map((f) => f.asset.id));
  const found: ShelfFile[] = (feed.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((item) => !known.has(item.output.asset.id))
    .map((item) => ({
      asset: item.output.asset,
      label: item.prompt || item.exploration_title || "Sans description",
      from: item.episode_id ? "Épisode" : (item.exploration_title ?? "Lab"),
    }));
  return (
    <div className="flex flex-col gap-2">
      <FileList files={mine} />
      <h3 className="text-xs font-semibold">
        {media.includes("audio") ? "Voix et sons du studio" : "Galerie de l’univers"}
      </h3>
      <div className="flex gap-1">
        <input
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Chercher"
          aria-label="Chercher dans la galerie"
          className="h-7 min-w-0 flex-1 rounded-chip border border-line-strong bg-canvas px-2 text-xs"
        />
        {media.length > 1 && (
          <select
            value={one}
            aria-label="Vidéos ou images"
            onChange={(e) => setOne(e.target.value as GalleryMedia)}
            className="h-7 rounded-chip border border-line-strong bg-canvas px-1 text-xs"
          >
            <option value="video">Vidéos</option>
            <option value="image">Images</option>
          </select>
        )}
      </div>
      <FileList files={found} />
      {feed.isSuccess && found.length === 0 && (
        <p className="text-xs text-ink-muted">
          {q ? "Rien ne correspond." : "Rien pour l’instant. Importez un fichier au-dessus."}
        </p>
      )}
      {feed.hasNextPage && (
        <Button
          variant="ghost"
          size="sm"
          disabled={feed.isFetchingNextPage}
          onClick={() => void feed.fetchNextPage()}
        >
          En voir plus
        </Button>
      )}
    </div>
  );
}

function FileList({ files }: { files: readonly ShelfFile[] }) {
  const { srcOf } = useDesk();
  const sounds = files.filter((f) => f.asset.kind === "audio");
  const { playing, play, stop } = useSequence(sounds.map((f) => srcOf(f.asset.id)).slice(0, 200));
  if (files.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1">
      {files.map((file) => {
        const n = sounds.indexOf(file);
        const { asset } = file;
        const still = asset.thumbnail_asset_id ?? (asset.kind === "image" ? asset.id : null);
        return (
          <li key={asset.id} className="flex items-center gap-1">
            {n >= 0 && (
              <Button
                variant="ghost"
                size="icon"
                onClick={() => (playing === n ? stop() : play(n))}
                title={playing === n ? "Arrêter" : "Écouter"}
              >
                {playing === n ? <Square aria-hidden="true" /> : <Play aria-hidden="true" />}
                <span className="sr-only">
                  {playing === n ? "Arrêter" : "Écouter"} {file.label}
                </span>
              </Button>
            )}
            <div className="min-w-0 flex-1">
              <Addable
                what={{ kind: "file", asset, label: file.label }}
                testId="shelf-file"
                name={file.label}
                detail={[asset.duration_ms ? formatDuration(asset.duration_ms) : null, file.from]
                  .filter(Boolean)
                  .join(" · ")}
              >
                {n < 0 && (
                  <Thumb
                    src={still ? srcOf(still) : null}
                    alt=""
                    seed={asset.id}
                    ratio={
                      asset.width && asset.height ? `${asset.width} / ${asset.height}` : "1 / 1"
                    }
                    className="w-9 shrink-0"
                  />
                )}
              </Addable>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** What is written or drawn on the spot. */
function Written() {
  const items: { what: Carried; name: string; detail: string; face: ReactNode }[] = [
    {
      what: { kind: "title", band: false },
      name: "Titre",
      detail: "Des lettres sur l’image",
      face: <span className="font-bold text-white">Aa</span>,
    },
    {
      what: { kind: "title", band: true },
      name: "Titre sur un bandeau",
      detail: "Lisible sur toutes les images",
      face: <span className="bg-black/80 px-1 font-bold text-white">Aa</span>,
    },
    {
      what: { kind: "colour", colour: "#000000" },
      name: "Fond noir",
      detail: "Une seconde, pour un carton ou une pause",
      face: null,
    },
    {
      what: { kind: "colour", colour: "#ffffff" },
      name: "Fond blanc",
      detail: "Une seconde, pour un éclair",
      face: null,
    },
  ];
  return (
    <div className="flex flex-col gap-1">
      {items.map((item) => (
        <Addable
          key={item.name}
          what={item.what}
          name={item.name}
          detail={item.detail}
          testId="shelf-written"
        >
          <span
            aria-hidden="true"
            style={{ background: item.what.kind === "colour" ? item.what.colour : undefined }}
            className="flex h-10 w-12 shrink-0 items-center justify-center rounded-chip bg-overlay text-xs ring-1 ring-line ring-inset"
          >
            {item.face}
          </span>
        </Addable>
      ))}
    </div>
  );
}
