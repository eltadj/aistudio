"use client";

import { Check, Focus, Undo2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChoiceControl } from "@/components/studio/meta-row";
import { Button } from "@/components/ui/button";
import { episodeHref } from "@/lib/episode";
import { FRAMINGS } from "@/lib/meta";
import {
  type Part,
  type Point,
  type StageBody,
  type StageCamera,
  type StageContent,
  type StageShot,
  type StageView,
  cameraOf,
  editCamera,
  firstCamera,
  movePart,
  ratioOf,
  removePart,
  standing,
  viewState,
} from "@/lib/stage";
import {
  type StageDraft,
  usePlaceSomebody,
  useShowToShot,
  useStageDraft,
} from "@/lib/stage-queries";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { CameraFields, PartPanel } from "./part-panel";
import { type Standee, StageLens, StageOverview } from "./stage-canvas";

const NOWHERE = "";

/** 3D needs the graphics card; the numbers of the stage do not. */
function draws3d(): boolean {
  try {
    return Boolean(document.createElement("canvas").getContext("webgl2"));
  } catch {
    return false;
  }
}

/** With no shot, somebody of the universe on a mark gives the size of things. */
function scaleFigure(
  content: StageContent,
  bodies: readonly StageBody[],
  chosen: Part | null,
): Standee[] {
  const body = bodies.find((b) => b.kind === "character") ?? bodies[0];
  const mark =
    content.marks.find((m) => chosen?.kind === "mark" && m.name === chosen.id) ?? content.marks[0];
  return body && mark
    ? [{ figure: { ...body, mark: mark.name, facing: "camera" as const }, mark }]
    : [];
}

function SaveState({ draft }: { draft: StageDraft }) {
  return (
    <div
      className="flex items-center gap-2 text-sm"
      data-testid="stage-saved"
      data-state={draft.state}
    >
      {draft.state === "failed" ? (
        <p role="alert" className="text-danger">
          Pas enregistré : {draft.error?.message}{" "}
          <button type="button" className="underline" onClick={draft.retry}>
            Réessayer
          </button>
        </p>
      ) : (
        <p role="status" className="flex items-center gap-1 text-ink-muted">
          {draft.state === "saved" && <Check aria-hidden="true" className="size-4" />}
          {draft.state === "saved" ? "Enregistré" : "Enregistrement…"}
        </p>
      )}
      <Button
        variant="ghost"
        size="sm"
        disabled={!draft.canUndo}
        onClick={draft.undo}
        title="Ctrl + Z"
      >
        <Undo2 aria-hidden="true" />
        Annuler
      </Button>
    </div>
  );
}

const VIEW_WORDS = { none: null, used: "vue donnée", stale: "vue à refaire" } as const;

/** The shots filmed here, one of them on the stage. */
function ShotPicker({
  shots,
  shot,
  onPick,
}: {
  shots: readonly StageShot[];
  shot: StageShot;
  onPick: (id: string) => void;
}) {
  return (
    <ul className="flex gap-1.5 overflow-x-auto p-0.5" aria-label="Plans filmés ici">
      {shots.map((s) => {
        const said = VIEW_WORDS[viewState(s)];
        return (
          <li key={s.id} className="shrink-0">
            <button
              type="button"
              aria-pressed={s.id === shot.id}
              data-testid="stage-shot"
              data-shot={s.key}
              data-view={viewState(s)}
              onClick={() => onPick(s.id)}
              className={cn(
                "rounded-chip border px-2.5 py-1 text-sm",
                s.id === shot.id
                  ? "border-line-strong bg-overlay text-ink"
                  : "border-line bg-panel text-ink-muted hover:text-ink",
              )}
            >
              É{s.episode_number} · Plan {s.ordinal}
              {said && (
                <span className={cn("ml-1.5 text-xs", said === "vue à refaire" && "text-cost")}>
                  {said}
                </span>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/** Who the shot shows, and on which mark each of them stands. */
function Placing({
  shot,
  draft,
  entityId,
}: {
  shot: StageShot;
  draft: StageDraft;
  entityId: string;
}) {
  const place = usePlaceSomebody(entityId, draft);
  if (shot.figures.length === 0) {
    return <p className="text-sm text-ink-muted">Ce plan ne montre personne : seul le décor.</p>;
  }
  return (
    <div className="flex flex-col gap-2">
      <ul className="flex flex-wrap gap-x-5 gap-y-2">
        {shot.figures.map((f) => (
          <li key={f.entity_id} className="flex items-center gap-2 text-sm">
            <span
              aria-hidden="true"
              className="size-3 shrink-0 rounded-full border border-line-strong"
              style={{ background: f.colour ?? "#5b8bd0" }}
            />
            {f.name}
            <ChoiceControl
              label={`Où se tient ${f.name}`}
              value={
                draft.content.marks.find((m) => m.name.toLowerCase() === f.mark?.toLowerCase())
                  ?.name ?? NOWHERE
              }
              choices={[
                { value: NOWHERE, label: "pas sur le plateau" },
                ...draft.content.marks.map((m) => ({ value: m.name, label: m.name })),
              ]}
              onChange={
                shot.editable
                  ? (mark) =>
                      place.mutate({ shotId: shot.id, who: f.entity_id, mark: mark || null })
                  : undefined
              }
            />
          </li>
        ))}
      </ul>
      {place.error && (
        <p role="alert" className="text-sm text-danger">
          {place.error.message}
        </p>
      )}
    </div>
  );
}

/** What to do with the view: give it to the shot, refresh it, or go and draw its image. */
function GiveView({
  shot,
  camera,
  entityId,
  draft,
  view,
  nobody,
  onGiven,
}: {
  shot: StageShot;
  camera: StageCamera;
  entityId: string;
  draft: StageDraft;
  view: StageView;
  nobody: boolean;
  onGiven: () => void;
}) {
  const give = useShowToShot(entityId, draft, view);
  const state = viewState(shot);
  if (!shot.editable) {
    return (
      <p className="text-sm text-ink-muted">
        Ce plan ne se change pas maintenant : son épisode n’en est pas au storyboard, ou il est
        terminé.
      </p>
    );
  }
  return (
    <div className="flex flex-col items-end gap-1.5">
      {state === "used" ? (
        <p
          className="flex flex-wrap items-center justify-end gap-3 text-sm"
          data-testid="view-used"
        >
          L’image du plan sera dessinée sur cette vue.
          <Button asChild>
            <Link href={episodeHref(shot.episode_id, "image")}>Aller au storyboard</Link>
          </Button>
        </p>
      ) : (
        <Button
          data-testid="use-view"
          disabled={give.isPending}
          onClick={() =>
            give.mutate(
              { shot, camera },
              {
                onSuccess: () => {
                  onGiven();
                  toast(`Plan ${shot.ordinal} : sa prochaine image suivra cette vue`, "success");
                },
              },
            )
          }
        >
          {give.isPending
            ? "Un instant…"
            : state === "none"
              ? `Utiliser cette vue pour le plan ${shot.ordinal}`
              : `Mettre à jour la vue du plan ${shot.ordinal}`}
        </Button>
      )}
      {nobody && shot.figures.length > 0 && (
        <p className="text-xs text-ink-muted">
          Personne n’est encore placé : la vue ne montrera que le décor.
        </p>
      )}
      {give.error && (
        <p role="alert" className="text-sm text-danger">
          {give.error.message}
        </p>
      )}
    </div>
  );
}

/** The stage of a place, built and used (docs/plan.md 17.12). Everything the mouse does can be
 * done with the numbers beside it. */
export default function StageEditor({
  entityId,
  view,
  shotId,
  onShot,
}: {
  entityId: string;
  view: StageView;
  shotId: string | null;
  onShot: (id: string) => void;
}) {
  const draft = useStageDraft(entityId, view);
  const { content, change, undo } = draft;
  const [chosen, setChosen] = useState<Part | null>(null);
  const [held, setHeld] = useState<Part | null>(null);
  const [drawn] = useState(draws3d);
  const moving = useRef(false);

  // The first one that has no view yet, and that one until another is picked.
  const [opened] = useState(
    () => (view.shots.find((s) => s.editable && s.view === null) ?? view.shots[0])?.id,
  );
  const shot =
    view.shots.find((s) => s.id === shotId) ??
    view.shots.find((s) => s.id === opened) ??
    view.shots[0] ??
    null;
  const seen = useMemo(() => (shot ? cameraOf(shot, content) : null), [shot, content]);
  const camera = seen?.camera ?? null;
  const offered = seen && !seen.placed ? seen.camera : null;
  const people = shot ? standing(shot, content.marks) : scaleFigure(content, view.bodies, chosen);
  const aspect = shot?.aspect ?? "9:16";
  const wide = ratioOf(aspect) >= 1;

  const move = useCallback(
    (part: Part, x: number, z: number) => {
      change(movePart(part, x, z, offered), moving.current);
      moving.current = true;
    },
    [change, offered],
  );
  const drop = useCallback(() => {
    moving.current = false;
    setHeld(null);
  }, []);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (target.closest("input, textarea, select, [contenteditable=true], [role=dialog]")) return;
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key === "z") {
        event.preventDefault();
        undo();
      } else if ((event.key === "Delete" || event.key === "Backspace") && chosen) {
        if (chosen.kind === "camera") return;
        event.preventDefault();
        change(removePart(chosen));
        setChosen(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo, change, chosen]);

  const aimed = (position: Point, target: Point) =>
    camera && change(editCamera(camera.id, { position, target }, offered));

  return (
    <div className="@container flex flex-col gap-4" data-testid="stage-editor">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {shot ? (
          <ShotPicker shots={view.shots} shot={shot} onPick={onShot} />
        ) : (
          <p className="text-sm text-ink-muted">
            Aucun plan n’est filmé ici pour l’instant. Préparez le décor et ses repères : Claude
            s’en servira pour écrire les plans du prochain épisode.
          </p>
        )}
        <SaveState draft={draft} />
      </div>

      <div className="grid gap-4 @5xl:grid-cols-[minmax(0,1fr)_19rem]">
        <div className="flex min-w-0 flex-col gap-4">
          {drawn ? (
            <div className={cn("flex gap-3", wide ? "flex-col" : "flex-wrap")}>
              <figure
                className={cn(
                  "relative min-w-72 overflow-hidden rounded-card border border-line",
                  wide ? "h-80 w-full" : "h-[26rem] flex-1",
                )}
              >
                <StageOverview
                  content={content}
                  people={people}
                  aspect={aspect}
                  camera={camera}
                  chosen={chosen}
                  held={held}
                  onChoose={setChosen}
                  onHold={setHeld}
                  onMove={move}
                  onDone={drop}
                />
                <figcaption className="pointer-events-none absolute bottom-2 left-2 rounded-chip bg-canvas/80 px-2 py-1 text-xs text-ink-muted">
                  Glissez un repère, un volume ou la caméra ; à côté, vous tournez autour.
                </figcaption>
              </figure>
              {shot && camera && (
                <figure
                  className={cn(
                    "relative overflow-hidden rounded-card border border-line",
                    wide ? "w-full" : "h-[26rem]",
                  )}
                  style={{ aspectRatio: aspect.replace(":", " / ") }}
                >
                  <StageLens
                    content={content}
                    people={people}
                    aspect={aspect}
                    camera={camera}
                    onAim={shot.editable ? aimed : undefined}
                  />
                </figure>
              )}
            </div>
          ) : (
            <p role="alert" className="rounded-card bg-panel p-4 text-sm">
              Ce navigateur n’affiche pas la 3D. Les repères, le décor et la caméra se règlent quand
              même en chiffres ; pour donner une vue à un plan, ouvrez cette page avec un navigateur
              récent.
            </p>
          )}
          {shot && camera && (
            <section
              aria-label={`Plan ${shot.ordinal}`}
              className="flex flex-col gap-4 rounded-card bg-panel p-4"
            >
              <div>
                <h3 className="text-sm font-semibold">
                  Épisode {shot.episode_number}, plan {shot.ordinal} ·{" "}
                  {FRAMINGS.find((f) => f.value === shot.framing)?.label ?? shot.framing}
                </h3>
                <p className="text-sm text-ink-muted">{shot.description}</p>
              </div>
              <Placing shot={shot} draft={draft} entityId={entityId} />
              <GiveView
                shot={shot}
                camera={camera}
                entityId={entityId}
                draft={draft}
                view={view}
                nobody={people.length === 0}
                onGiven={() => onShot(shot.id)}
              />
            </section>
          )}
        </div>

        <div className="gap-3 @xl:columns-2 @5xl:columns-1">
          {shot && camera && shot.editable && (
            <section
              aria-label="Caméra du plan"
              className="mb-3 flex break-inside-avoid flex-col gap-3 rounded-card bg-panel p-4"
            >
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">Caméra du plan {shot.ordinal}</h3>
                <Button
                  variant="outline"
                  size="sm"
                  title="Recadre la caméra sur les personnes du plan, au cadrage demandé"
                  onClick={() => {
                    const { position, target, lens_mm } = firstCamera(shot, content);
                    change(editCamera(camera.id, { position, target, lens_mm }, offered));
                  }}
                >
                  <Focus aria-hidden="true" />
                  Recadrer
                </Button>
              </div>
              <CameraFields camera={camera} draft={draft} offered={offered} />
            </section>
          )}
          <PartPanel draft={draft} chosen={chosen} onChoose={setChosen} />
        </div>
      </div>
    </div>
  );
}
