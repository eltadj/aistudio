"use client";

import { Box, FlaskConical, Pause, Play, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type ReactNode, useId, useState } from "react";
import { MediaCard } from "@/components/media/media-card";
import { Zoomable } from "@/components/media/zoomable";
import { AngleControl, ChoiceControl, MetaList, MetaRow } from "@/components/studio/meta-row";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  MOVES,
  type ShotChanges,
  type Storyboard,
  type StoryboardShot,
  clipName,
  seconds,
  shotHref,
  shotNumber,
} from "@/lib/episode";
import {
  useChooseImage,
  useEditShot,
  useLaunchStep,
  useSetReferences,
  useShotToLab,
} from "@/lib/episode-queries";
import { assetMedia, isActive } from "@/lib/lab";
import { FRAMINGS } from "@/lib/meta";
import { useSequence } from "@/lib/sequence";
import { stageHref } from "@/lib/stage";
import { cn } from "@/lib/utils";
import { ChangeRequest } from "./change-request";
import { Findings } from "./findings";
import { ShotReferences } from "./shot-references";

/** The lengths offered, the shot's own among them. */
function lengthsOf({ min_s, max_s, step_s }: Storyboard["lengths"], own: number): number[] {
  const steps = Math.round((max_s - min_s) / step_s);
  const all = Array.from({ length: steps + 1 }, (_, i) => min_s + i * step_s);
  return [...new Set([...all, own])].sort((a, b) => a - b);
}

function Description({
  shot,
  readOnly,
  onSave,
}: {
  shot: StoryboardShot;
  readOnly: boolean;
  onSave: (description: string) => void;
}) {
  const id = useId();
  const [text, setText] = useState(shot.shot.description);
  const changed = text.trim() !== shot.shot.description && text.trim() !== "";
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-semibold">
        Ce qu’on voit
      </label>
      <textarea
        id={id}
        value={text}
        rows={3}
        readOnly={readOnly}
        maxLength={1000}
        data-testid="shot-description"
        onChange={(event) => setText(event.target.value)}
        className="field-sizing-content rounded-chip border border-line bg-canvas px-3 py-2 text-sm text-ink focus-visible:border-line-strong"
      />
      {changed && (
        <div className="flex gap-2 self-end">
          <Button variant="ghost" size="sm" onClick={() => setText(shot.shot.description)}>
            Annuler
          </Button>
          <Button variant="outline" size="sm" onClick={() => onSave(text.trim())}>
            Enregistrer
          </Button>
        </div>
      )}
    </div>
  );
}

/** The lines of the shot, read in order. */
export function ShotLines({ shot }: { shot: StoryboardShot }) {
  const heard = shot.lines.filter((l) => l.audio);
  const { playing, error, play, stop } = useSequence(
    heard.map((l) => assetContentUrl(l.audio!.id)),
  );
  if (shot.lines.length === 0) return null;
  return (
    <section aria-label="Répliques du plan" className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold">Répliques</h3>
      <ul className="flex flex-col gap-2">
        {shot.lines.map((l) => {
          const at = heard.indexOf(l);
          const live = at >= 0 && playing === at;
          return (
            <li key={l.line.line_id} data-testid="shot-line" className="flex items-start gap-2">
              <Button
                variant="outline"
                size="icon"
                disabled={at < 0}
                aria-label={live ? `Arrêter ${l.speaker}` : `Écouter ${l.speaker}`}
                onClick={() => (live ? stop() : play(at))}
              >
                {live ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
              </Button>
              <p className="min-w-0 text-sm">
                <span className="font-medium">{l.speaker}</span>{" "}
                <span className="text-xs text-ink-muted">
                  {l.silent
                    ? "sans voix"
                    : l.job && isActive({ status: l.job.status as "running" })
                      ? "voix en cours"
                      : l.job?.error
                        ? (l.job.error.title ?? "voix en échec")
                        : l.temporary
                          ? "voix d’essai"
                          : l.audio
                            ? ""
                            : "voix à faire"}
                </span>
                <span className="block">{l.line.text}</span>
              </p>
            </li>
          );
        })}
      </ul>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </section>
  );
}

/** One shot in full: its image, what the camera does, who speaks, and what it is made from. */
export function ShotInspector({
  episodeId,
  universeSlug,
  shot: s,
  lengths,
  readOnly,
  onOpen,
  continuity,
}: {
  episodeId: string;
  universeSlug: string | null;
  shot: StoryboardShot;
  /** How long a shot may last. */
  lengths: Storyboard["lengths"];
  /** The episode is closed: to look at only. */
  readOnly: boolean;
  /** Opens the viewer on this shot. */
  onOpen: () => void;
  /** What the continuity sheet says of it. */
  continuity?: ReactNode;
}) {
  const router = useRouter();
  const edit = useEditShot();
  const choose = useChooseImage();
  const references = useSetReferences();
  const redo = useLaunchStep(episodeId);
  const lab = useShotToLab();
  const number = shotNumber(s.key);
  const change = (changes: ShotChanges) => edit.mutate({ shotId: s.id, changes });
  const working = Boolean(s.job && isActive({ status: s.job.status as "running" }));
  const camera = s.shot.camera;
  const error = edit.error ?? choose.error ?? lab.error;
  return (
    <section
      aria-label={`Plan ${number}`}
      data-testid="shot-inspector"
      data-shot={s.key}
      className="flex flex-col gap-5 rounded-card bg-panel p-5"
    >
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">
          <Link
            href={shotHref(episodeId, s.id)}
            data-testid="open-shot"
            title="Ses prises, leurs défauts et leurs références"
            className="underline-offset-4 hover:underline"
          >
            Plan {number}
          </Link>
        </h2>
        <p className="text-sm text-ink-muted">
          {s.unit_key ? clipName(s.unit_key) : ""} · {seconds(s.shot.duration_s)}
        </p>
      </header>
      {s.image && (
        <div className="flex flex-col gap-2">
          <Zoomable
            label={`l’image du plan ${number}`}
            onOpen={onOpen}
            className="mx-auto rounded-chip"
          >
            <MediaCard item={assetMedia(s.image, `Plan ${number}`)} width={300} height={380} />
          </Zoomable>
          {!s.fresh && !working && (
            <p className="text-xs text-cost" data-testid="stale-image">
              Le plan a changé depuis cette image : refaites-la, ou gardez-la telle quelle.
            </p>
          )}
          {s.versions.length > 1 && (
            <ul className="flex gap-1.5 overflow-x-auto p-0.5" aria-label="Versions de l’image">
              {s.versions.map((v, i) => {
                const current = v.id === s.image?.id;
                return (
                  <li key={v.id}>
                    <button
                      type="button"
                      data-testid="image-version"
                      data-asset-id={v.id}
                      aria-pressed={current}
                      aria-label={`Version ${s.versions.length - i}`}
                      disabled={readOnly || choose.isPending}
                      onClick={() => choose.mutate({ shotId: s.id, assetId: v.id })}
                      className={cn(
                        "block rounded-chip",
                        current ? "outline-2 outline-ink" : "opacity-70 hover:opacity-100",
                      )}
                    >
                      <Thumb
                        src={assetContentUrl(v.thumbnail_asset_id ?? v.id)}
                        alt=""
                        seed={v.id}
                        ratio={v.width && v.height ? `${v.width} / ${v.height}` : "9 / 16"}
                        className="h-16"
                      />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
      {s.job?.error && (
        <p role="alert" className="text-sm text-danger">
          {s.job.error.title ?? "L’image n’est pas arrivée"}
          {s.job.error.hint && (
            <span className="block text-xs text-ink-muted">{s.job.error.hint}</span>
          )}
        </p>
      )}
      {!readOnly && (
        <div className="flex flex-wrap items-center gap-2">
          <ChangeRequest
            episodeId={episodeId}
            step="storyboard"
            shots={[s.id]}
            title={`Que changer dans l’image du plan ${number} ?`}
            placeholder="Laissez vide pour une autre version du même plan."
            label={s.image ? "Refaire l’image" : "Dessiner ce plan"}
            testId="redraw-shot"
            optional
            pending={redo.isPending}
            error={redo.error?.message ?? null}
            onLaunch={(note, usd, done) =>
              redo.mutate({ step: "storyboard", shots: [s.id], note, usd }, { onSuccess: done })
            }
            trigger={
              <>
                <RefreshCw aria-hidden="true" />
                {s.image ? "Refaire l’image" : "Dessiner ce plan"}
              </>
            }
          />
          <Button
            variant="ghost"
            data-testid="open-in-lab"
            disabled={lab.isPending || !universeSlug}
            title="Essayer des choses à partir de ce plan, sans toucher à l’épisode"
            onClick={() =>
              lab.mutate(s.id, {
                onSuccess: (x) => router.push(`/u/${universeSlug}/lab/${x.id}`),
              })
            }
          >
            <FlaskConical aria-hidden="true" />
            Ouvrir dans le Lab
          </Button>
        </div>
      )}
      <Description
        key={`${s.id}-${s.shot.description}`}
        shot={s}
        readOnly={readOnly}
        onSave={(description) => change({ description })}
      />
      {continuity}
      <section aria-label="Caméra" aria-busy={edit.isPending || undefined}>
        <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold">Caméra</h3>
          {universeSlug && !readOnly && (
            <Button asChild variant="ghost" size="sm">
              <Link
                href={stageHref(universeSlug, s.shot.location.slug, s.id)}
                data-testid="place-camera"
                title="La maquette du lieu : qui se tient où, et ce que voit la caméra"
              >
                <Box aria-hidden="true" />
                {camera.stage_camera_id
                  ? "Revoir la caméra sur le plateau"
                  : "Placer la caméra sur le plateau"}
              </Link>
            </Button>
          )}
        </div>
        {camera.stage_camera_id && !readOnly && (
          <p className="mb-1 text-xs text-ink-muted" data-testid="on-stage">
            Ce plan suit une vue du plateau. Changer ici son cadrage ou son angle la lui retire.
          </p>
        )}
        <MetaList>
          <MetaRow label="Cadrage">
            <ChoiceControl
              label="Cadrage"
              value={camera.framing}
              choices={FRAMINGS}
              onChange={
                readOnly ? undefined : (v) => change({ framing: v as ShotChanges["framing"] })
              }
            />
          </MetaRow>
          <MetaRow label="Mouvement">
            <ChoiceControl
              label="Mouvement"
              value={camera.move}
              choices={MOVES}
              onChange={readOnly ? undefined : (v) => change({ move: v as ShotChanges["move"] })}
            />
          </MetaRow>
          <MetaRow label="Angle">
            <AngleControl
              label="Angle de la caméra"
              yaw={camera.yaw_deg}
              onChange={readOnly ? undefined : (yaw) => change({ yaw_deg: yaw })}
            />
          </MetaRow>
          <MetaRow label="Durée">
            <ChoiceControl
              label="Durée du plan"
              value={String(s.shot.duration_s)}
              choices={lengthsOf(lengths, s.shot.duration_s).map((l) => ({
                value: String(l),
                label: seconds(l),
              }))}
              onChange={readOnly ? undefined : (v) => change({ duration_s: Number(v) })}
            />
          </MetaRow>
        </MetaList>
      </section>
      <ShotLines key={s.lines.map((l) => l.audio?.id).join()} shot={s} />
      <ShotReferences
        shot={s}
        readOnly={readOnly || !s.unit_id}
        pending={references.isPending}
        error={references.error?.message ?? null}
        onChange={(overrides) => references.mutate({ unitId: s.unit_id!, overrides })}
      />
      <Findings findings={s.findings} label="Remarques sur le plan" />
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error.message}
        </p>
      )}
    </section>
  );
}
