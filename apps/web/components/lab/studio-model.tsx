"use client";

import { ChevronDown, Image as ImageIcon, Video } from "lucide-react";
import { type ReactNode, useId, useMemo } from "react";
import { CostChip } from "@/components/studio/cost-chip";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { type Model, type Operator, type ParamValue, modelLabel } from "@/lib/lab";
import { useCapabilities, useEstimates } from "@/lib/lab-queries";
import {
  type Manner,
  type StudioMedia,
  mannerOf,
  mannerParams,
  mannerSummary,
  samplePrice,
  shortLabel,
  valueLabel,
} from "@/lib/studio-model";
import { useModelChoice, useStudioModel } from "@/lib/studio-model-queries";
import { cn } from "@/lib/utils";

/** The settings whose price is worth showing on each value. */
const PRICED = ["quality", "resolution"];

export const STUDIO_CHOICE = "Au choix du studio";
const WORDS = {
  image: {
    title: "Modèle des images",
    change: "Changer le modèle des images",
    icon: ImageIcon,
    scope: "Il fera toutes les prochaines images du studio. Prix pour une image.",
  },
  video: {
    title: "Modèle des vidéos",
    change: "Changer le modèle des vidéos",
    icon: Video,
    scope:
      "Il fera toutes les prochaines vidéos du studio. Ce qui est déjà filmé ne change pas. Prix pour un nouveau clip de 5 s.",
  },
} as const;

export interface StudioModelChoicesProps {
  media: StudioMedia;
  models: readonly Model[];
  model: Model;
  manner: Readonly<Manner>;
  onModel: (backendId: string) => void;
  /** « Au choix du studio »: a choice of its own, when there is one to go back to. */
  onStudio?: () => void;
  /** A person picked `model`; false: the studio did. */
  chosen?: boolean;
  onManner: (name: string, value: ParamValue) => void;
  /** What one costs: by model, and by setting as `quality=high`; undefined while asked. */
  modelUsd?: Readonly<Record<string, number | undefined>>;
  optionUsd?: Readonly<Record<string, number | undefined>>;
  /** What is about to be made: an edit keeps the frame of its image, so nothing there to set. */
  operator?: Operator;
  /** What the choice applies to. */
  scope: string;
  disabled?: boolean;
}

/** The models that make images, or videos, each with what one costs, then how the chosen one works. */
export function StudioModelChoices({
  media,
  models,
  model,
  manner,
  onModel,
  onStudio,
  chosen = true,
  onManner,
  modelUsd = {},
  optionUsd = {},
  operator,
  scope,
  disabled = false,
}: StudioModelChoicesProps) {
  const id = useId();
  // Left to the studio, a clip goes to one model or another: each works as it was last set.
  const settings = chosen || !onStudio ? mannerParams(model, operator) : [];
  return (
    <div className="flex flex-col gap-4" data-testid={`${media}-model-menu`}>
      <fieldset disabled={disabled} className="flex flex-col gap-1">
        <legend className="mb-1 font-medium">{WORDS[media].title}</legend>
        <p className="mb-1 text-xs text-ink-muted">{scope}</p>
        {onStudio && (
          <label data-backend="" className={ROW}>
            <input
              type="radio"
              name={`${id}-model`}
              value=""
              checked={!chosen}
              onChange={onStudio}
              className="size-4 shrink-0 accent-ink"
            />
            <span className="min-w-0 flex-1">
              <span className="block">{STUDIO_CHOICE}</span>
              <span className="block text-xs text-ink-muted">
                {shortLabel(models[0]!)}, sauf pour les plans d’épisode qu’un autre réussit mieux à
                l’essai.
              </span>
            </span>
          </label>
        )}
        {models.map((m) => (
          <label key={m.backend_id} data-backend={m.backend_id} className={ROW}>
            <input
              type="radio"
              name={`${id}-model`}
              value={m.backend_id}
              checked={chosen && m.backend_id === model.backend_id}
              onChange={() => onModel(m.backend_id)}
              className="size-4 shrink-0 accent-ink"
            />
            <span className="min-w-0 flex-1">
              <span className="block truncate">{modelLabel(m)}</span>
              {m.about && <span className="block text-xs text-ink-muted">{m.about}</span>}
            </span>
            <CostChip
              usd={modelUsd[m.backend_id]}
              state={modelUsd[m.backend_id] === undefined ? "pending" : "estimate"}
            />
          </label>
        ))}
      </fieldset>
      {settings.map((param) => (
        <fieldset key={param.name} disabled={disabled} data-manner={param.name}>
          <legend className="mb-1.5 text-xs text-ink-muted">{param.label}</legend>
          <div
            className={cn(
              "gap-1 rounded-chip bg-canvas p-1",
              // Whole sentences do not fit side by side.
              PRICED.includes(param.name) ? "flex" : "grid grid-cols-2",
            )}
          >
            {(param.values ?? []).map((value) => {
              const usd = optionUsd[`${param.name}=${value}`];
              return (
                <label
                  key={value}
                  className="relative flex flex-auto cursor-pointer flex-col items-center gap-0.5 rounded-chip px-1 py-1.5 text-center text-xs text-ink-muted hover:text-ink has-checked:bg-raised has-checked:text-ink has-focus-visible:outline-2 has-focus-visible:outline-ink"
                >
                  <input
                    type="radio"
                    name={`${id}-${param.name}`}
                    value={value}
                    checked={manner[param.name] === value}
                    onChange={() => onManner(param.name, value)}
                    className="absolute inset-0 cursor-pointer opacity-0"
                  />
                  <span
                    className={cn(
                      "font-medium",
                      PRICED.includes(param.name) && "whitespace-nowrap",
                    )}
                  >
                    {valueLabel(param, value)}
                  </span>
                  {PRICED.includes(param.name) && (
                    <span
                      data-testid="option-price"
                      data-usd={usd}
                      className="text-[0.6875rem] tabular-nums"
                    >
                      {usd === undefined ? "…" : optionPrice(usd)}
                    </span>
                  )}
                </label>
              );
            })}
          </div>
          {param.help && <p className="mt-1 text-xs text-ink-muted">{param.help}</p>}
        </fieldset>
      ))}
    </div>
  );
}

const ROW =
  "flex cursor-pointer items-center gap-2.5 rounded-chip px-2 py-1.5 hover:bg-raised has-checked:bg-raised has-focus-visible:outline-2 has-focus-visible:outline-ink";

const MILLS = new Intl.NumberFormat("fr-FR", {
  minimumFractionDigits: 3,
  maximumFractionDigits: 3,
});

/** « 0,053 $ »: two qualities often differ by less than a cent. */
export function optionPrice(usd: number): string {
  return `${MILLS.format(usd)}\u202f$`;
}

/** The choices with the prices of one image, or of one clip, asked only while they are on screen. */
function PricedChoices({
  media,
  models,
  model,
  manner,
  operator,
  ...rest
}: Omit<StudioModelChoicesProps, "modelUsd" | "optionUsd">) {
  const said = useModelChoice(media).data;
  const asked = useMemo(() => {
    const byModel = models.map((m) => ({
      key: m.backend_id,
      spec: samplePrice(m, m.backend_id === model.backend_id ? manner : mannerOf(m, said)),
    }));
    const byOption = mannerParams(model, operator)
      .filter((p) => PRICED.includes(p.name))
      .flatMap((p) =>
        (p.values ?? []).map((v) => ({
          key: `${p.name}=${v}`,
          spec: samplePrice(model, { ...manner, [p.name]: v }),
        })),
      );
    return { byModel, byOption, specs: [...byModel, ...byOption].map((x) => x.spec) };
  }, [models, model, manner, operator, said]);
  const prices = useEstimates(asked.specs).map((q) => q.data?.estimated_usd);
  const named = (list: readonly { key: string }[], from: number) =>
    Object.fromEntries(list.map((x, i) => [x.key, prices[from + i]]));
  return (
    <StudioModelChoices
      media={media}
      models={models}
      model={model}
      manner={manner}
      operator={operator}
      modelUsd={named(asked.byModel, 0)}
      optionUsd={named(asked.byOption, asked.byModel.length)}
      {...rest}
    />
  );
}

/** A button that says which model makes the images, or the videos, and opens the choice. */
export function StudioModelMenu({
  look = "inline",
  scope,
  testId,
  label,
  named = false,
  ...choices
}: Omit<StudioModelChoicesProps, "modelUsd" | "optionUsd" | "scope"> & {
  /** In the top bar, or beside what it launches. */
  look?: "bar" | "inline";
  /** Say which one it is even when the studio picks it: a single thing is launched here. */
  named?: boolean;
  scope?: string;
  testId?: string;
  label?: ReactNode;
}) {
  const { media, model, manner, disabled, chosen = true } = choices;
  const { title, change, icon: Icon, scope: everywhere } = WORDS[media];
  const says = chosen || named;
  const how = says ? mannerSummary(model, manner) : null;
  return (
    <Popover>
      <PopoverTrigger
        disabled={disabled}
        data-testid={testId ?? `${media}-model`}
        data-backend={model.backend_id}
        data-quality={manner.quality}
        data-chosen={chosen}
        title={change}
        className={cn(
          "flex min-w-0 items-center gap-1.5 rounded-chip text-xs whitespace-nowrap text-ink disabled:opacity-60",
          look === "bar"
            ? "h-9 max-w-56 px-2.5 hover:bg-raised max-xl:min-w-fit 2xl:max-w-72"
            : "h-8 max-w-full border border-line-strong bg-raised px-2.5 hover:border-ink-muted",
        )}
      >
        <Icon aria-hidden="true" className="size-4 shrink-0 text-ink-muted" />
        <span className="sr-only">{label ?? `${title} : `}</span>
        {/* A narrow window keeps the picture: the name is in the menu. */}
        <span className={cn("flex min-w-0", look === "bar" && "max-xl:sr-only")}>
          {/* Short of room, the name is cut, never the quality. */}
          <span className="truncate">{says ? shortLabel(model) : STUDIO_CHOICE}</span>
          {how && <span className="shrink-0 whitespace-pre"> · {how}</span>}
        </span>
        <ChevronDown aria-hidden="true" className="size-3.5 shrink-0 text-ink-muted" />
      </PopoverTrigger>
      <PopoverContent
        aria-label={title}
        align={look === "bar" ? "end" : "start"}
        className="max-h-[min(40rem,var(--radix-popover-content-available-height))] w-96 overflow-y-auto"
      >
        <PricedChoices scope={scope ?? everywhere} {...choices} />
      </PopoverContent>
    </Popover>
  );
}

interface StudioModelButtonProps {
  /** The models at hand; the catalogue's when the screen has not read it. */
  models?: readonly Model[];
  operator?: Operator;
  look?: "bar" | "inline";
  named?: boolean;
  disabled?: boolean;
}

function StudioModelButton({
  media,
  models,
  operator = "generate",
  look,
  named,
  disabled,
}: StudioModelButtonProps & { media: StudioMedia }) {
  const catalog = useCapabilities();
  const use = useStudioModel(media, models ?? catalog.data ?? NONE, operator);
  if (!use.model) return null;
  return (
    <StudioModelMenu
      media={media}
      look={look}
      named={named}
      disabled={disabled}
      chosen={use.chosen}
      onStudio={media === "video" ? () => use.choose(null) : undefined}
      models={use.models}
      model={use.model}
      manner={use.manner}
      operator={operator}
      onModel={use.choose}
      onManner={use.set}
    />
  );
}

/** The studio's image model, wherever images are launched (ST-35): what it says is what the next
 * image is made with, and changing it here changes it everywhere. */
export function ImageModelButton(props: StudioModelButtonProps) {
  return <StudioModelButton media="image" {...props} />;
}

/** The studio's video model, wherever videos are launched (ST-51). What is filmed keeps its own. */
export function VideoModelButton(props: StudioModelButtonProps) {
  return <StudioModelButton media="video" {...props} />;
}

const NONE: readonly Model[] = [];
