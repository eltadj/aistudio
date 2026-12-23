"use client";

import { ChevronDown, MapPin, Plus, Trash2 } from "lucide-react";
import type { ReactNode } from "react";
import { ChoiceControl } from "@/components/studio/meta-row";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  BLOCKS,
  LENSES,
  type Part,
  type StageCamera,
  type StageContent,
  editBlock,
  editCamera,
  editMark,
  editRoom,
  heightUnder,
  newBlock,
  newMark,
  removePart,
  samePart,
} from "@/lib/stage";
import type { StageDraft } from "@/lib/stage-queries";
import { cn } from "@/lib/utils";
import { Measure, NameField } from "./fields";

function Section({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={title}
      className="mb-3 flex break-inside-avoid flex-col gap-3 rounded-card bg-panel p-4"
    >
      <div className="flex min-h-7 items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{title}</h3>
        {action}
      </div>
      {children}
    </section>
  );
}

function PartChip({ label, on, onClick }: { label: string; on: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      data-testid="stage-part"
      className={cn(
        "max-w-full truncate rounded-chip border px-2 py-1 text-sm",
        on
          ? "border-line-strong bg-overlay text-ink"
          : "border-line bg-raised text-ink-muted hover:text-ink",
      )}
    >
      {label}
    </button>
  );
}

const Grid = ({ children }: { children: ReactNode }) => (
  <div className="grid grid-cols-3 gap-2">{children}</div>
);

/** The numbers of the camera of a shot: where it is, what it looks at, its lens. */
export function CameraFields({
  camera,
  draft,
  offered,
}: {
  camera: StageCamera;
  draft: StageDraft;
  /** The camera proposed for the shot, not placed yet. */
  offered: StageCamera | null;
}) {
  const set = (changes: Partial<StageCamera>, together = false) =>
    draft.change(editCamera(camera.id, changes, offered), together);
  const point = (key: "position" | "target", axis: 0 | 1 | 2) => ({
    value: camera[key][axis]!,
    onChange: (value: number, together: boolean) =>
      set({ [key]: camera[key].map((v, i) => (i === axis ? value : v)) }, together),
  });
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2 text-sm">
        <span className="text-ink-muted">Objectif</span>
        <ChoiceControl
          label="Objectif de la caméra"
          value={String(camera.lens_mm)}
          choices={[...new Set([...LENSES, camera.lens_mm])]
            .sort((a, b) => a - b)
            .map((mm) => ({ value: String(mm), label: `${mm} mm${LENS_WORDS[mm] ?? ""}` }))}
          onChange={(mm) => set({ lens_mm: Number(mm) })}
        />
      </div>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 text-xs font-medium">La caméra est à</legend>
        <Grid>
          <Measure label="Droite" {...point("position", 0)} />
          <Measure label="Hauteur" min={0.05} {...point("position", 1)} />
          <Measure label="Devant" {...point("position", 2)} />
        </Grid>
      </fieldset>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 text-xs font-medium">Elle regarde</legend>
        <Grid>
          <Measure label="Droite" {...point("target", 0)} />
          <Measure label="Hauteur" {...point("target", 1)} />
          <Measure label="Devant" {...point("target", 2)} />
        </Grid>
      </fieldset>
    </div>
  );
}

const LENS_WORDS: Record<number, string> = {
  18: " · très large",
  24: " · large",
  35: " · naturel",
  50: " · serré",
  85: " · portrait",
};

/** What is chosen on the stage, in numbers. */
function Chosen({
  part,
  draft,
  onChoose,
}: {
  part: Part;
  draft: StageDraft;
  onChoose: (part: Part | null) => void;
}) {
  const { content, change } = draft;
  const remove = (label: string) => (
    <Button
      variant="ghost"
      size="sm"
      onClick={() => {
        change(removePart(part));
        onChoose(null);
      }}
    >
      <Trash2 aria-hidden="true" />
      {label}
    </Button>
  );
  if (part.kind === "mark") {
    const mark = content.marks.find((m) => m.name === part.id);
    if (!mark) return null;
    const under = heightUnder(content, mark.x, mark.z);
    return (
      <Section title="Repère choisi" action={remove("Retirer")}>
        <NameField
          label="Nom"
          value={mark.name}
          taken={content.marks.filter((m) => m !== mark).map((m) => m.name)}
          onChange={(name) => {
            change(editMark(mark.name, { name }));
            onChoose({ kind: "mark", id: name });
          }}
        />
        <Grid>
          <Measure
            label="Droite"
            value={mark.x}
            onChange={(x, t) => change(editMark(mark.name, { x }), t)}
          />
          <Measure
            label="Devant"
            value={mark.z}
            onChange={(z, t) => change(editMark(mark.name, { z }), t)}
          />
          <Measure
            label="Hauteur"
            value={mark.y}
            onChange={(y, t) => change(editMark(mark.name, { y }), t)}
          />
        </Grid>
        {under > 0 && mark.y !== under && (
          <Button
            variant="outline"
            size="sm"
            className="self-start"
            onClick={() => change(editMark(mark.name, { y: under }))}
          >
            Poser sur le meuble
          </Button>
        )}
      </Section>
    );
  }
  if (part.kind !== "block") return null;
  const block = content.scenery.blocks.find((b) => b.id === part.id);
  if (!block) return null;
  const size = (label: string, key: "width" | "height" | "depth") => (
    <Measure
      label={label}
      min={0.05}
      value={block[key]}
      onChange={(value, t) => change(editBlock(block.id, { [key]: value }), t)}
    />
  );
  return (
    <Section title="Volume choisi" action={remove("Retirer")}>
      <NameField
        label="Nom"
        value={block.name}
        onChange={(name) => change(editBlock(block.id, { name }))}
      />
      <Grid>
        {size(block.shape === "cylinder" ? "Diamètre" : "Largeur", "width")}
        {size("Hauteur", "height")}
        {block.shape === "box" && size("Profondeur", "depth")}
      </Grid>
      <Grid>
        <Measure
          label="Droite"
          value={block.x}
          onChange={(x, t) => change(editBlock(block.id, { x }), t)}
        />
        <Measure
          label="Devant"
          value={block.z}
          onChange={(z, t) => change(editBlock(block.id, { z }), t)}
        />
        <Measure
          label="Du sol"
          value={block.y}
          onChange={(y, t) => change(editBlock(block.id, { y }), t)}
        />
        {block.shape === "box" && (
          <Measure
            label="Tourné de"
            unit="°"
            min={-360}
            max={360}
            step={15}
            value={block.turn_deg}
            onChange={(turn_deg, t) => change(editBlock(block.id, { turn_deg }), t)}
          />
        )}
      </Grid>
    </Section>
  );
}

/** Everything of the stage by its name, for whoever would rather not aim with the mouse. */
export function PartPanel({
  draft,
  chosen,
  onChoose,
}: {
  draft: StageDraft;
  chosen: Part | null;
  onChoose: (part: Part | null) => void;
}) {
  const { content, change } = draft;
  const { room, blocks } = content.scenery;
  const add = (part: Part, next: (content: StageContent) => StageContent) => {
    change(next);
    onChoose(part);
  };
  const chip = (part: Part, label: string) => (
    <li key={part.id} className="max-w-full">
      <PartChip
        label={label}
        on={samePart(part, chosen)}
        onClick={() => onChoose(samePart(part, chosen) ? null : part)}
      />
    </li>
  );
  return (
    <div className="contents" data-testid="stage-panel">
      {chosen && <Chosen part={chosen} draft={draft} onChoose={onChoose} />}
      <Section
        title="Repères"
        action={
          <Button
            variant="outline"
            size="sm"
            disabled={content.marks.length >= 40}
            onClick={() => {
              const mark = newMark(content);
              add({ kind: "mark", id: mark.name }, (c) => ({ ...c, marks: [...c.marks, mark] }));
            }}
          >
            <MapPin aria-hidden="true" />
            Ajouter un repère
          </Button>
        }
      >
        {content.marks.length > 0 ? (
          <ul className="flex flex-wrap gap-1.5" aria-label="Repères du plateau">
            {content.marks.map((m) => chip({ kind: "mark", id: m.name }, m.name))}
          </ul>
        ) : (
          <p className="text-sm text-ink-muted">
            Un repère est un endroit où quelqu’un se tient : « Comptoir », « Porte ». Claude s’en
            sert aussi pour écrire les plans.
          </p>
        )}
      </Section>
      <Section
        title="Décor"
        action={
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="sm" disabled={blocks.length >= 80}>
                <Plus aria-hidden="true" />
                Ajouter un volume
                <ChevronDown aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {BLOCKS.map((preset) => (
                <DropdownMenuItem
                  key={preset.name}
                  onSelect={() => {
                    const block = newBlock(preset, content);
                    add({ kind: "block", id: block.id }, (c) => ({
                      ...c,
                      scenery: { ...c.scenery, blocks: [...c.scenery.blocks, block] },
                    }));
                  }}
                >
                  {preset.name}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        }
      >
        {blocks.length > 0 && (
          <ul className="flex flex-wrap gap-1.5" aria-label="Volumes du décor">
            {blocks.map((b) => chip({ kind: "block", id: b.id }, b.name))}
          </ul>
        )}
        <Grid>
          <Measure
            label="Largeur"
            min={0.5}
            value={room.width}
            onChange={(width, t) => change(editRoom({ width }), t)}
          />
          <Measure
            label="Profondeur"
            min={0.5}
            value={room.depth}
            onChange={(depth, t) => change(editRoom({ depth }), t)}
          />
          <Measure
            label="Hauteur"
            min={0.5}
            value={room.height}
            onChange={(height, t) => change(editRoom({ height }), t)}
          />
        </Grid>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={room.walls}
            onChange={(event) => change(editRoom({ walls: event.target.checked }))}
            className="size-4 accent-ink"
          />
          Des murs (décochez pour un lieu en plein air)
        </label>
      </Section>
    </div>
  );
}
