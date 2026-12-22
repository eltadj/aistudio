"use client";

import { Bookmark, Calendar, ChevronDown, CircleDollarSign, Cpu, Users, X } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { initials, kindName } from "@/lib/entity";
import {
  EMPTY_GALLERY,
  GALLERY_MEDIA,
  GALLERY_PERIODS,
  GALLERY_STATES,
  GALLERY_USES,
  type GalleryFilters,
  type SavedFilter,
  costLabel,
  dateLabel,
  galleryToSearch,
  isGalleryFiltered,
  parseCost,
  savedFilters,
} from "@/lib/gallery";
import { toggle } from "@/lib/library";
import { cn } from "@/lib/utils";
import { Toggle } from "./library-filters";

const FIELD =
  "h-9 rounded-chip border border-line bg-raised px-2.5 text-sm placeholder:text-ink-faint";

/** Who or what the outputs can be about. */
export interface GallerySubject {
  id: string;
  name: string;
  kind: string;
  thumbUrl: string | null;
}

export interface GalleryModelChoice {
  id: string;
  label: string;
  count: number;
}

function Menu({
  icon,
  label,
  value,
  testId,
  children,
  className,
}: {
  icon: ReactNode;
  label: string;
  /** What is chosen, in place of the label. */
  value: string | null;
  testId: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          data-testid={testId}
          data-active={value !== null}
          className={cn(value !== null && "border-line-strong bg-overlay text-ink")}
        >
          {icon}
          {value === null ? label : <span className="max-w-52 truncate">{value}</span>}
          <ChevronDown aria-hidden="true" />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className={cn("w-72 p-2", className)}>
        {children}
      </PopoverContent>
    </Popover>
  );
}

function Option({
  pressed,
  onClick,
  children,
  value,
}: {
  pressed: boolean;
  onClick: () => void;
  children: ReactNode;
  value: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      data-testid="gallery-option"
      data-value={value}
      onClick={onClick}
      className={cn(
        "flex min-h-9 w-full items-center gap-2 rounded-chip px-2 py-1 text-left text-sm hover:bg-overlay",
        pressed && "bg-overlay",
      )}
    >
      {children}
    </button>
  );
}

function CostMenu({
  filters,
  set,
}: {
  filters: GalleryFilters;
  set: (patch: Partial<GalleryFilters>) => void;
}) {
  const id = useId();
  const box = (name: "cost_min" | "cost_max", label: string) => (
    <label htmlFor={`${id}-${name}`} className="flex flex-1 flex-col gap-1 text-xs text-ink-muted">
      {label}
      <input
        id={`${id}-${name}`}
        inputMode="decimal"
        defaultValue={filters[name] === null ? "" : String(filters[name]).replace(".", ",")}
        onChange={(e) => set({ [name]: parseCost(e.target.value) })}
        placeholder="$"
        className={cn(FIELD, "w-full text-ink")}
      />
    </label>
  );
  return (
    <Menu
      icon={<CircleDollarSign aria-hidden="true" />}
      label="Coût"
      value={costLabel(filters)}
      testId="gallery-cost"
    >
      <p className="px-1 pb-2 text-xs text-ink-muted">
        Ce qu’une image, une vidéo ou un son a coûté.
      </p>
      <div className="flex gap-2 px-1 pb-1">
        {box("cost_min", "À partir de")}
        {box("cost_max", "Jusqu’à")}
      </div>
    </Menu>
  );
}

function DateMenu({
  filters,
  set,
}: {
  filters: GalleryFilters;
  set: (patch: Partial<GalleryFilters>) => void;
}) {
  const id = useId();
  const day = (name: "since" | "until", label: string) => (
    <label htmlFor={`${id}-${name}`} className="flex flex-1 flex-col gap-1 text-xs text-ink-muted">
      {label}
      <input
        id={`${id}-${name}`}
        type="date"
        value={filters[name] ?? ""}
        onChange={(e) => set({ [name]: e.target.value || null, period: null })}
        className={cn(FIELD, "w-full text-ink")}
      />
    </label>
  );
  return (
    <Menu
      icon={<Calendar aria-hidden="true" />}
      label="Date"
      value={dateLabel(filters)}
      testId="gallery-date"
    >
      {GALLERY_PERIODS.map((p) => (
        <Option
          key={p.value}
          value={p.value}
          pressed={filters.period === p.value}
          onClick={() =>
            set({
              period: filters.period === p.value ? null : p.value,
              since: null,
              until: null,
            })
          }
        >
          {p.label}
        </Option>
      ))}
      <div className="mt-2 flex gap-2 border-t border-line px-1 pt-2 pb-1">
        {day("since", "Du")}
        {day("until", "Au")}
      </div>
    </Menu>
  );
}

function SaveMenu({
  onSave,
  pending,
  error,
}: {
  onSave: (name: string, done: () => void) => void;
  pending: boolean;
  error: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const id = useId();
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" data-testid="gallery-save">
          <Bookmark aria-hidden="true" />
          Enregistrer ces filtres
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-72 p-3">
        <form
          className="flex flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!name.trim()) return;
            onSave(name.trim(), () => {
              setName("");
              setOpen(false);
            });
          }}
        >
          <label htmlFor={id} className="text-sm">
            Nom de ces filtres
          </label>
          <input
            id={id}
            value={name}
            maxLength={80}
            onChange={(e) => setName(e.target.value)}
            placeholder="Arthur, gardées"
            className={FIELD}
          />
          {error && (
            <p role="alert" className="text-xs text-danger">
              {error}
            </p>
          )}
          <Button type="submit" size="sm" disabled={pending || !name.trim()} className="self-end">
            Enregistrer
          </Button>
        </form>
      </PopoverContent>
    </Popover>
  );
}

/**
 * Filters of the universe's gallery (S11, docs/plan.md 17.5; L2-11): kept filters first, then
 * what is shown (images, videos, sounds; kept, to sort, rejected), then who, which model, what
 * it serves, what it cost and when.
 */
export function GalleryFilterBar({
  filters,
  subjects,
  models,
  saved,
  saving,
  saveError,
  onChange,
  onSave,
  onForget,
}: {
  filters: GalleryFilters;
  subjects: readonly GallerySubject[];
  models: readonly GalleryModelChoice[];
  saved: readonly SavedFilter[];
  saving: boolean;
  saveError: string | null;
  onChange: (filters: GalleryFilters) => void;
  onSave: (name: string, done: () => void) => void;
  onForget: (id: string) => void;
}) {
  const set = (patch: Partial<GalleryFilters>) => onChange({ ...filters, ...patch });
  const search = galleryToSearch(filters);
  const isSaved = saved.some((s) => galleryToSearch(savedFilters(s)) === search);
  const chosen = filters.entity.map((id) => subjects.find((s) => s.id === id)?.name ?? "…");
  const use = GALLERY_USES.find((u) => u.value === filters.use)?.label ?? null;
  const model =
    filters.model.length === 0
      ? null
      : filters.model.map((id) => models.find((m) => m.id === id)?.label ?? id).join(", ");

  return (
    <div className="space-y-3" data-testid="gallery-filters">
      {saved.length > 0 && (
        <ul aria-label="Filtres enregistrés" className="flex flex-wrap items-center gap-2">
          {saved.map((s) => {
            const on = galleryToSearch(savedFilters(s)) === search;
            return (
              <li
                key={s.id}
                data-testid="saved-filter"
                className={cn(
                  "flex h-8 items-center rounded-full border text-sm",
                  on ? "border-line-strong bg-overlay" : "border-line text-ink-muted",
                )}
              >
                <button
                  type="button"
                  aria-pressed={on}
                  onClick={() => onChange(on ? EMPTY_GALLERY : savedFilters(s))}
                  className="flex h-full items-center gap-1.5 rounded-full pr-1 pl-3 hover:text-ink"
                >
                  <Bookmark aria-hidden="true" className="size-3.5" />
                  {s.name}
                </button>
                <Button
                  variant="ghost"
                  size="icon-xs"
                  className="mr-1 rounded-full"
                  aria-label={`Oublier « ${s.name} »`}
                  onClick={() => onForget(s.id)}
                >
                  <X aria-hidden="true" />
                </Button>
              </li>
            );
          })}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <div role="group" aria-label="Médias" className="flex items-center gap-1">
          <Toggle pressed={filters.media === null} onClick={() => set({ media: null })}>
            Tous les médias
          </Toggle>
          {GALLERY_MEDIA.map((m) => (
            <Toggle
              key={m.value}
              pressed={filters.media === m.value}
              onClick={() => set({ media: m.value })}
              data-testid="gallery-media"
              data-value={m.value}
            >
              {m.label}
            </Toggle>
          ))}
        </div>
        <span aria-hidden="true" className="h-5 w-px bg-line" />
        <div role="group" aria-label="Tri" className="flex items-center gap-1">
          {GALLERY_STATES.map((s) => (
            <Toggle
              key={s.value}
              pressed={filters.state === s.value}
              onClick={() => set({ state: s.value })}
              data-testid="gallery-state"
              data-value={s.value}
            >
              {s.label}
            </Toggle>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Menu
          icon={<Users aria-hidden="true" />}
          label="Qui ou quoi"
          value={chosen.length ? chosen.join(" et ") : null}
          testId="gallery-who"
        >
          {subjects.length === 0 ? (
            <p className="p-2 text-sm text-ink-muted">Aucun personnage, lieu ou accessoire.</p>
          ) : (
            <div
              role="group"
              aria-label="Personnages, lieux et accessoires"
              className="max-h-80 overflow-y-auto"
            >
              {subjects.map((s) => (
                <Option
                  key={s.id}
                  value={s.id}
                  pressed={filters.entity.includes(s.id)}
                  onClick={() => set({ entity: toggle(filters.entity, s.id) })}
                >
                  <Thumb
                    src={s.thumbUrl}
                    alt=""
                    seed={s.id}
                    label={initials(s.name)}
                    className="size-7 shrink-0 text-[0.625rem]"
                  />
                  <span className="min-w-0 flex-1 truncate">{s.name}</span>
                  <span className="text-xs text-ink-muted">{kindName(s.kind)}</span>
                </Option>
              ))}
            </div>
          )}
        </Menu>
        <Menu
          icon={<Bookmark aria-hidden="true" />}
          label="Utilisation"
          value={use}
          testId="gallery-use"
        >
          {GALLERY_USES.map((u) => (
            <Option
              key={u.value}
              value={u.value}
              pressed={filters.use === u.value}
              onClick={() => set({ use: filters.use === u.value ? null : u.value })}
            >
              {u.label}
            </Option>
          ))}
        </Menu>
        <Menu icon={<Cpu aria-hidden="true" />} label="Modèle" value={model} testId="gallery-model">
          {models.length === 0 ? (
            <p className="p-2 text-sm text-ink-muted">Rien n’a encore été généré.</p>
          ) : (
            models.map((m) => (
              <Option
                key={m.id}
                value={m.id}
                pressed={filters.model.includes(m.id)}
                onClick={() => set({ model: toggle(filters.model, m.id) })}
              >
                <span className="min-w-0 flex-1 truncate">{m.label}</span>
                <span className="text-xs text-ink-muted tabular-nums">{m.count}</span>
              </Option>
            ))
          )}
        </Menu>
        <CostMenu filters={filters} set={set} />
        <DateMenu filters={filters} set={set} />
        {isGalleryFiltered(filters) && (
          <>
            <Button
              variant="ghost"
              size="sm"
              data-testid="gallery-clear"
              onClick={() => onChange(EMPTY_GALLERY)}
            >
              <X aria-hidden="true" />
              Effacer les filtres
            </Button>
            {!isSaved && <SaveMenu onSave={onSave} pending={saving} error={saveError} />}
          </>
        )}
      </div>
    </div>
  );
}
