"use client";

import { ChevronDown, Image as ImageIcon } from "lucide-react";
import { type ReactNode, useId, useMemo } from "react";
import { CostChip } from "@/components/studio/cost-chip";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  type Manner,
  imageModelSummary,
  mannerOf,
  mannerParams,
  samplePrice,
  valueLabel,
} from "@/lib/image-model";
import { useImageChoice, useImageModel } from "@/lib/image-model-queries";
import { type Model, type Operator, type ParamValue, modelLabel } from "@/lib/lab";
import { useCapabilities, useEstimates } from "@/lib/lab-queries";
import { cn } from "@/lib/utils";

/** The settings whose price is worth showing on each value. */
const PRICED = ["quality", "resolution"];

export interface ImageModelChoicesProps {
  models: readonly Model[];
  model: Model;
  manner: Readonly<Manner>;
  onModel: (backendId: string) => void;
  onManner: (name: string, value: ParamValue) => void;
  /** What an image costs: by model, and by setting as `quality=high`; undefined while asked. */
  modelUsd?: Readonly<Record<string, number | undefined>>;
  optionUsd?: Readonly<Record<string, number | undefined>>;
  /** What is about to be made: an edit keeps the frame of its image, so nothing there to set. */
  operator?: Operator;
  /** What the choice applies to. */
  scope: string;
  disabled?: boolean;
}

/** The models that make images, each with what one costs, then how the chosen one works. */
export function ImageModelChoices({
  models,
  model,
  manner,
  onModel,
  onManner,
  modelUsd = {},
  optionUsd = {},
  operator,
  scope,
  disabled = false,
}: ImageModelChoicesProps) {
  const id = useId();
  return (
    <div className="flex flex-col gap-4" data-testid="image-model-menu">
      <fieldset disabled={disabled} className="flex flex-col gap-1">
        <legend className="mb-1 font-medium">Modèle des images</legend>
        <p className="mb-1 text-xs text-ink-muted">{scope}</p>
        {models.map((m) => (
          <label
            key={m.backend_id}
            data-backend={m.backend_id}
            className="flex cursor-pointer items-center gap-2.5 rounded-chip px-2 py-1.5 hover:bg-raised has-checked:bg-raised has-focus-visible:outline-2 has-focus-visible:outline-ink"
          >
            <input
              type="radio"
              name={`${id}-model`}
              value={m.backend_id}
              checked={m.backend_id === model.backend_id}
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
      {mannerParams(model, operator).map((param) => (
        <fieldset key={param.name} disabled={disabled} data-manner={param.name}>
          <legend className="mb-1.5 text-xs text-ink-muted">{param.label}</legend>
          <div className="flex gap-1 rounded-chip bg-canvas p-1">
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
                  <span className="font-medium whitespace-nowrap">{valueLabel(param, value)}</span>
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

const MILLS = new Intl.NumberFormat("fr-FR", {
  minimumFractionDigits: 3,
  maximumFractionDigits: 3,
});

/** « 0,053 $ »: two qualities often differ by less than a cent. */
export function optionPrice(usd: number): string {
  return `${MILLS.format(usd)}\u202f$`;
}

/** The choices with the prices of one image, asked only while they are on screen. */
function PricedChoices({
  models,
  model,
  manner,
  operator,
  ...rest
}: Omit<ImageModelChoicesProps, "modelUsd" | "optionUsd">) {
  const choice = useImageChoice();
  const said = choice.data;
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
    <ImageModelChoices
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

const WHOLE_STUDIO = "Il fera toutes les prochaines images du studio. Prix pour une image.";

/** A button that says which model makes the images, and opens the choice. */
export function ImageModelMenu({
  look = "inline",
  scope = WHOLE_STUDIO,
  testId = "image-model",
  label,
  ...choices
}: Omit<ImageModelChoicesProps, "modelUsd" | "optionUsd" | "scope"> & {
  /** In the top bar, or beside what it launches. */
  look?: "bar" | "inline";
  scope?: string;
  testId?: string;
  label?: ReactNode;
}) {
  const { model, manner, disabled } = choices;
  return (
    <Popover>
      <PopoverTrigger
        disabled={disabled}
        data-testid={testId}
        data-backend={model.backend_id}
        data-quality={manner.quality}
        title="Changer le modèle des images"
        className={cn(
          "flex min-w-0 items-center gap-1.5 rounded-chip text-xs whitespace-nowrap text-ink disabled:opacity-60",
          look === "bar"
            ? "h-9 max-w-64 px-2.5 hover:bg-raised max-lg:min-w-fit"
            : "h-8 max-w-full border border-line-strong bg-raised px-2.5 hover:border-ink-muted",
        )}
      >
        <ImageIcon aria-hidden="true" className="size-4 shrink-0 text-ink-muted" />
        <span className="sr-only">{label ?? "Modèle des images : "}</span>
        {/* A narrow window keeps the picture: the name is in the menu. */}
        <span className={cn("truncate", look === "bar" && "max-lg:sr-only")}>
          {imageModelSummary(model, manner)}
        </span>
        <ChevronDown aria-hidden="true" className="size-3.5 shrink-0 text-ink-muted" />
      </PopoverTrigger>
      <PopoverContent
        aria-label="Modèle des images"
        align={look === "bar" ? "end" : "start"}
        className="max-h-[min(40rem,var(--radix-popover-content-available-height))] w-96 overflow-y-auto"
      >
        <PricedChoices scope={scope} {...choices} />
      </PopoverContent>
    </Popover>
  );
}

/** The studio's image model, wherever images are launched (ST-35): what it says is what the next
 * image is made with, and changing it here changes it everywhere. */
export function ImageModelButton({
  models,
  operator = "generate",
  look,
  disabled,
}: {
  /** The models at hand; the catalogue's when the screen has not read it. */
  models?: readonly Model[];
  operator?: Operator;
  look?: "bar" | "inline";
  disabled?: boolean;
}) {
  const catalog = useCapabilities();
  const use = useImageModel(models ?? catalog.data ?? NONE, operator);
  if (!use.model) return null;
  return (
    <ImageModelMenu
      look={look}
      disabled={disabled}
      models={use.models}
      model={use.model}
      manner={use.manner}
      operator={operator}
      onModel={use.choose}
      onManner={use.set}
    />
  );
}

const NONE: readonly Model[] = [];
