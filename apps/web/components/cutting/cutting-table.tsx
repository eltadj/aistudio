"use client";

import { ArrowLeft, Check, CloudOff, LoaderCircle, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useStore } from "zustand";
import { useFrame } from "@/components/frame/frame-provider";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { Autosave } from "@/lib/autosave";
import { assetContentUrl } from "@/lib/browser-api";
import { type Episode, episodeHref } from "@/lib/episode";
import { useEpisode } from "@/lib/episode-queries";
import { type FilmEdit, type FilmTable, whole } from "@/lib/film";
import { FilmDraft } from "@/lib/film-draft";
import { sameFilm, step } from "@/lib/film-edit";
import {
  clearDraft,
  readVersion,
  saveDraft,
  useFilmTable,
  useUseEdit,
} from "@/lib/film-edit-queries";
import { useUniverses } from "@/lib/queries";
import { toast } from "@/lib/toast";
import { uploadFile } from "@/lib/upload";
import { CuttingDesk } from "./desk";
import { type Brought, Shelf } from "./shelf";
import { Versions } from "./versions";

/** S14, « Table de montage » (ADR 0026, TM-03): the film in the hands of a person. */
export function CuttingTable({ episodeId }: { episodeId: string }) {
  const episode = useEpisode(episodeId);
  const table = useFilmTable(episodeId);
  const failed = [episode, table].find((q) => q.isError && !q.data);
  if (failed) {
    return (
      <div className="flex flex-col items-start gap-3 p-8">
        <h1 className="text-xl font-semibold">La table de montage ne s’ouvre pas</h1>
        <p role="alert" className="max-w-prose text-sm text-danger">
          {failed.error?.message}
        </p>
        <Button asChild variant="outline">
          <Link href={episodeHref(episodeId)}>Revenir à l’épisode</Link>
        </Button>
      </div>
    );
  }
  // The draft may have changed since it was last read: never start from an old copy.
  if (!episode.data || !table.data || (table.isFetching && !table.isFetchedAfterMount)) {
    return (
      <div
        role="status"
        aria-label="Chargement du montage"
        className="flex h-full flex-col gap-3 p-4"
      >
        <div className="h-8 w-64 animate-pulse rounded-chip bg-panel" />
        <div className="flex-1 animate-pulse rounded-card bg-panel" />
        <div className="h-48 animate-pulse rounded-card bg-panel" />
      </div>
    );
  }
  return <Workspace episode={episode.data} table={table.data} reload={() => table.refetch()} />;
}

function Workspace({
  episode,
  table,
  reload,
}: {
  episode: Episode;
  table: FilmTable;
  reload: () => Promise<{ data?: FilmTable }>;
}) {
  const [draft] = useState(
    () =>
      new FilmDraft(table, (edit, revision) =>
        edit ? saveDraft(episode.id, edit, revision) : clearDraft(episode.id, revision),
      ),
  );
  const { saver } = draft;
  const { history, film, media } = useStore(draft.state);
  useEffect(() => draft.read(table), [draft, table]);
  const [brought, setBrought] = useState<Brought[]>([]);
  const [importing, setImporting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [taking, setTaking] = useState(false);
  const use = useUseEdit(episode.id);

  const universes = useUniverses();
  const slug = universes.data?.find((u) => u.id === episode.universe_id)?.slug ?? null;
  const { universe, chooseUniverse } = useFrame();
  useEffect(() => {
    if (slug && slug !== universe) chooseUniverse(slug);
  }, [slug, universe, chooseUniverse]);

  useEffect(() => {
    // Nothing made here is lost by closing the page.
    const leave = (e: BeforeUnloadEvent) => {
      if (saver.state.getState().status === "saved") return;
      void saver.flush().catch(() => undefined);
      e.preventDefault();
    };
    window.addEventListener("beforeunload", leave);
    return () => {
      window.removeEventListener("beforeunload", leave);
      void saver.flush().catch(() => undefined);
    };
  }, [saver]);

  const again = async () => {
    const { data } = await reload();
    if (data) draft.restart(data);
  };
  const takeUp = async (number: number | null) => {
    setTaking(true);
    try {
      const version = number === null ? null : await readVersion(episode.id, number);
      const earlier = version?.edit ?? table.automatic;
      draft.meet(version?.media ?? []);
      draft.change((h) => step(h, whole(earlier)));
    } catch (error) {
      toast(`Cette version ne s’ouvre pas : ${(error as Error).message}`, "info");
    } finally {
      setTaking(false);
    }
  };
  const bring = async (files: File[]) => {
    setImporting(true);
    setProblem(null);
    for (const file of files) {
      try {
        const asset = await uploadFile(file);
        if (!["video", "image", "audio"].includes(asset.kind))
          throw new Error("ce n’est ni une vidéo, ni une image, ni un son");
        draft.meet([asset]);
        const label = file.name.replace(/\.[^.]+$/, "");
        setBrought((all) => [{ asset, label }, ...all.filter((b) => b.asset.id !== asset.id)]);
      } catch (error) {
        setProblem(`« ${file.name} » n’a pas été importé : ${(error as Error).message}`);
      }
    }
    setImporting(false);
  };
  const putInUse = async () => {
    try {
      const revision = await saver.flush();
      draft.used(await use.mutateAsync(revision));
      toast("Ce montage est maintenant le film. Ses vidéos se fabriquent.");
    } catch {
      // Said beside the button.
    }
  };
  const isFilm = useMemo(() => sameFilm(film, history.now), [film, history.now]);
  const shown = useMemo(() => ({ ...table, media }), [table, media]);
  const published = table.status === "published";
  return (
    <div className="flex h-full min-h-[40rem] min-w-[52rem] flex-col gap-3 p-4">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button asChild variant="ghost" size="icon">
          <Link href={`${episodeHref(episode.id)}?tab=montage`} title="Revenir à l’épisode">
            <ArrowLeft aria-hidden="true" />
            <span className="sr-only">Revenir à l’épisode</span>
          </Link>
        </Button>
        <h1 className="text-lg font-semibold">
          Table de montage{" "}
          <span className="text-sm font-normal text-ink-muted">
            {episode.title || `Épisode ${episode.number}`}
          </span>
        </h1>
        {table.editable && <Saved saver={saver} onReload={() => void again()} />}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {use.error && (
            <p role="alert" className="max-w-sm text-xs text-danger">
              {use.error.message}
            </p>
          )}
          <Versions table={table} busy={taking} onTake={(n) => void takeUp(n)} />
          {isFilm ? (
            <p
              data-testid="is-film"
              className="inline-flex h-9 items-center gap-1.5 text-sm text-ink-muted"
            >
              <Check aria-hidden="true" className="size-4 text-approved" />
              C’est le film de l’épisode.
              <Link
                href={`${episodeHref(episode.id)}?tab=${published ? "export" : "montage"}`}
                className="text-ink underline underline-offset-2"
              >
                {published ? "Voir ses fichiers" : "Le regarder"}
              </Link>
            </p>
          ) : (
            <UseMontage
              published={published}
              disabled={!table.editable}
              pending={use.isPending}
              onUse={() => void putInUse()}
            />
          )}
        </div>
      </header>
      {!table.editable && (
        <p role="status" className="rounded-chip bg-candidate-soft px-3 py-2 text-sm">
          L’épisode travaille : le montage se regarde, et se change de nouveau dès qu’il a fini.
        </p>
      )}
      <CuttingDesk
        episodeId={episode.id}
        table={shown}
        history={history}
        setHistory={(next) => draft.change(next)}
        srcOf={assetContentUrl}
        shelf={
          <Shelf
            universeId={episode.universe_id}
            brought={brought}
            importing={importing}
            problem={problem}
            onImport={(files) => void bring(files)}
          />
        }
      />
    </div>
  );
}

function UseMontage({
  published,
  disabled,
  pending,
  onUse,
}: {
  published: boolean;
  disabled: boolean;
  pending: boolean;
  onUse: () => void;
}) {
  const [open, setOpen] = useState(false);
  const face = (
    <>
      {pending && <LoaderCircle aria-hidden="true" className="motion-safe:animate-spin" />}
      Utiliser ce montage
    </>
  );
  if (!published)
    return (
      <Button
        onClick={onUse}
        disabled={disabled || pending}
        data-testid="use-montage"
        title="Il devient le film de l’épisode. Gratuit."
      >
        {face}
      </Button>
    );
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button disabled={disabled || pending} data-testid="use-montage">
          {face}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="flex flex-col gap-3">
        <p>
          Cet épisode est publié. Ses fichiers sont refaits avec ce montage, et l’histoire ne change
          pas. Une vidéo déjà partie vers un réseau reste comme elle est.
        </p>
        <Button
          data-testid="use-montage-confirm"
          onClick={() => {
            setOpen(false);
            onUse();
          }}
        >
          Refaire les fichiers
        </Button>
      </PopoverContent>
    </Popover>
  );
}

export function Saved({ saver, onReload }: { saver: Autosave<FilmEdit>; onReload: () => void }) {
  const { status, problem } = useStore(saver.state);
  if (status === "failed" || status === "stale")
    return (
      <span role="alert" className="inline-flex items-center gap-2 text-xs text-danger">
        {status === "failed" ? (
          <CloudOff aria-hidden="true" className="size-4" />
        ) : (
          <TriangleAlert aria-hidden="true" className="size-4" />
        )}
        {status === "failed" ? `Pas enregistré : ${problem}` : problem}
        <Button
          variant="outline"
          size="sm"
          onClick={status === "failed" ? () => void saver.flush().catch(() => undefined) : onReload}
        >
          {status === "failed" ? "Réessayer" : "Recharger"}
        </Button>
      </span>
    );
  return (
    <span
      role="status"
      data-testid="save-state"
      data-status={status}
      className="inline-flex items-center gap-1.5 text-xs text-ink-muted"
    >
      {status === "saved" ? (
        <Check aria-hidden="true" className="size-3.5" />
      ) : (
        <LoaderCircle aria-hidden="true" className="size-3.5 motion-safe:animate-spin" />
      )}
      {status === "saved" ? "Enregistré" : "Enregistrement"}
    </span>
  );
}
