"use client";

import { useId } from "react";
import {
  type Model,
  type Operator,
  type Param,
  type ParamValue,
  modelLabel,
  paramError,
  paramsFor,
} from "@/lib/lab";
import { valueLabel } from "@/lib/studio-model";
import { cn } from "@/lib/utils";

const FIELD =
  "h-8 rounded-chip border border-line bg-raised px-2 text-sm text-ink outline-none focus-visible:border-ink-muted disabled:opacity-60";

function Labelled({
  label,
  children,
  error,
}: {
  label: string;
  children: (id: string) => React.ReactNode;
  error?: string | null;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-xs text-ink-muted">
        {label}
      </label>
      {children(id)}
      {error && <span className="text-[0.6875rem] text-danger">{error}</span>}
    </div>
  );
}

/** One parameter of the model, with the control its type calls for (docs/plan.md 10). */
function ParamField({
  param,
  value,
  disabled,
  onChange,
}: {
  param: Param;
  value: ParamValue | undefined;
  disabled?: boolean;
  onChange: (value: ParamValue) => void;
}) {
  const error = value === undefined ? null : paramError(param, value);
  const small =
    param.type === "int" && param.min !== null && param.max !== null && param.max - param.min <= 15;
  return (
    <Labelled label={param.label} error={error}>
      {(id) => {
        if (param.type === "enum" || small) {
          const values =
            param.type === "enum"
              ? (param.values ?? [])
              : Array.from({ length: param.max! - param.min! + 1 }, (_, i) =>
                  String(param.min! + i),
                );
          return (
            <select
              id={id}
              className={FIELD}
              disabled={disabled}
              value={value === undefined ? "" : String(value)}
              data-param={param.name}
              onChange={(e) =>
                onChange(param.type === "enum" ? e.target.value : Number(e.target.value))
              }
            >
              {values.map((v) => (
                <option key={v} value={v}>
                  {valueLabel(param, v)}
                </option>
              ))}
            </select>
          );
        }
        if (param.type === "bool") {
          return (
            <input
              id={id}
              type="checkbox"
              className="size-4"
              disabled={disabled}
              checked={value === true}
              data-param={param.name}
              onChange={(e) => onChange(e.target.checked)}
            />
          );
        }
        if (param.type === "text") {
          return (
            <input
              id={id}
              type="text"
              className={cn(FIELD, "w-40")}
              disabled={disabled}
              maxLength={param.max_length ?? undefined}
              value={typeof value === "string" ? value : ""}
              data-param={param.name}
              onChange={(e) => onChange(e.target.value)}
            />
          );
        }
        return (
          <input
            id={id}
            type="number"
            className={cn(FIELD, "w-24 tabular-nums")}
            disabled={disabled}
            min={param.min ?? undefined}
            max={param.max ?? undefined}
            step={param.type === "int" ? 1 : "any"}
            value={typeof value === "number" ? value : ""}
            data-param={param.name}
            onChange={(e) => onChange(Number(e.target.value))}
          />
        );
      }}
    </Labelled>
  );
}

/**
 * The model and its parameters (docs/plan.md 10 and S4): the models of `GET /capabilities`
 * for the medium, then the parameters that apply to the operator, at their defaults.
 */
export function ModelPicker({
  models,
  model,
  operator,
  values,
  cameraPresets,
  cameraPreset,
  disabled,
  onModel,
  onValue,
  onCameraPreset,
}: {
  models: readonly Model[];
  model: Model | null;
  operator: Operator;
  values: Readonly<Record<string, ParamValue>>;
  cameraPresets: readonly { id: string; label: string }[];
  cameraPreset: string | null;
  disabled?: boolean;
  onModel: (backendId: string) => void;
  onValue: (name: string, value: ParamValue) => void;
  onCameraPreset: (id: string) => void;
}) {
  return (
    <div className="flex flex-wrap items-end gap-3" data-testid="model-picker">
      <Labelled label="Modèle">
        {(id) => (
          <select
            id={id}
            className={cn(FIELD, "min-w-44")}
            disabled={disabled || models.length === 0}
            value={model?.backend_id ?? ""}
            onChange={(e) => onModel(e.target.value)}
          >
            {models.length === 0 && <option value="">Aucun modèle disponible</option>}
            {models.map((m) => (
              <option key={m.backend_id} value={m.backend_id}>
                {modelLabel(m)}
              </option>
            ))}
          </select>
        )}
      </Labelled>
      {model &&
        paramsFor(model, operator).map((p) => (
          <ParamField
            key={p.name}
            param={p}
            value={values[p.name]}
            disabled={disabled}
            onChange={(v) => onValue(p.name, v)}
          />
        ))}
      {cameraPresets.length > 0 && (
        <Labelled label="Caméra">
          {(id) => (
            <select
              id={id}
              className={FIELD}
              disabled={disabled}
              value={cameraPreset ?? cameraPresets[0]!.id}
              onChange={(e) => onCameraPreset(e.target.value)}
            >
              {cameraPresets.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          )}
        </Labelled>
      )}
    </div>
  );
}
