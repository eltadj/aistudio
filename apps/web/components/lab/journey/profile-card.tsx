"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import { Check, Plus, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import { CostChip } from "@/components/studio/cost-chip";
import { TagChip } from "@/components/studio/tag-chip";
import { Button } from "@/components/ui/button";
import {
  type Profile,
  profileFields,
  cleanHex,
  cleanTag,
  compactFields,
  profileRows,
  splitList,
} from "@/lib/journey";
import { toApiPromptDoc } from "@/lib/prompt-doc";
import { cn } from "@/lib/utils";
import { NextButton, NextSlot } from "./next-slot";

const INPUT =
  "h-7 w-full min-w-0 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink placeholder:text-ink-muted disabled:opacity-60";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[7rem_1fr] items-start gap-2 py-1">
      <span className="pt-1 text-xs text-ink-muted">{label}</span>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function Fields({
  title,
  values,
  fields,
  disabled,
  onChange,
}: {
  title: string;
  values: Record<string, string>;
  fields: { key: string; label: string }[];
  disabled: boolean;
  onChange: (values: Record<string, string>) => void;
}) {
  return (
    <fieldset className="border-t border-claude/30 pt-2">
      <legend className="text-xs font-medium text-claude-ink">{title}</legend>
      {profileRows(values, fields).map((row) => (
        <Row key={row.key} label={row.label}>
          <input
            aria-label={`${title} : ${row.label}`}
            className={INPUT}
            value={row.value}
            disabled={disabled}
            onChange={(event) => onChange({ ...values, [row.key]: event.target.value })}
          />
        </Row>
      ))}
    </fieldset>
  );
}

/**
 * Claude's proposal (docs/plan.md 17.7, step 3), violet like everything Claude proposes:
 * possible names, logline, core with its palette swatches, surface, personality, don'ts, tags
 * and the English generation prompt. Every field is editable before « Appliquer »; the
 * description it came from stays beside it.
 */
export function ProfileCard({
  profile,
  names,
  origin,
  costUsd,
  applying,
  disabled,
  onApply,
  onIgnore,
  regenerate,
}: {
  profile: Profile;
  /** Other possible names Claude offered. */
  names: string[];
  /** "claude": a proposal; "saved": the profile applied, edited by hand. */
  origin: "claude" | "saved";
  /** What the proposal cost (settled). */
  costUsd: number | null;
  applying: boolean;
  disabled: boolean;
  onApply: (profile: Profile) => void;
  onIgnore?: () => void;
  /** The paid « Régénérer » button, with its estimate. */
  regenerate?: ReactNode;
}) {
  const [draft, setDraft] = useState<Profile>(profile);
  const [colour, setColour] = useState("");
  const [tag, setTag] = useState("");
  const [donts, setDonts] = useState(() => (profile.donts ?? []).join(", "));
  const set = (patch: Partial<Profile>) => setDraft((d) => ({ ...d, ...patch }));
  const palette = draft.palette ?? [];
  const tags = draft.tags ?? [];
  const claude = origin === "claude";

  const addColour = () => {
    const hex = cleanHex(colour);
    if (!hex || palette.includes(hex)) return;
    set({ palette: [...palette, hex] });
    setColour("");
  };
  const addTag = () => {
    const clean = cleanTag(tag);
    if (clean && !tags.includes(clean)) set({ tags: [...tags, clean] });
    setTag("");
  };
  const apply = () =>
    onApply({
      ...draft,
      name: draft.name.trim() || profile.name,
      logline: (draft.logline ?? "").trim(),
      core: compactFields(draft.core ?? {}),
      surface: compactFields(draft.surface ?? {}),
      donts: splitList(donts),
    });

  return (
    <section
      aria-label={claude ? "Proposition de Claude" : "Profil"}
      data-testid="profile-card"
      data-origin={origin}
      className={cn(
        "flex flex-col gap-1 rounded-card border p-4",
        claude ? "border-claude/60 bg-claude-soft/40" : "border-line bg-panel",
      )}
    >
      <header className="flex items-center justify-between gap-2 pb-1">
        <h3 className={cn("text-sm font-semibold", claude && "text-claude-ink")}>
          {claude ? "Proposition de Claude" : "Profil appliqué"}
        </h3>
        {costUsd !== null && <CostChip usd={costUsd} state="settled" />}
      </header>
      <Row label="Nom">
        <input
          aria-label="Nom"
          className={INPUT}
          value={draft.name}
          disabled={disabled}
          onChange={(event) => set({ name: event.target.value })}
        />
        {names.length > 0 && (
          <div className="flex flex-wrap gap-1 pt-1" aria-label="Autres noms" role="group">
            {names.map((n) => (
              <button
                key={n}
                type="button"
                disabled={disabled}
                aria-pressed={draft.name === n}
                onClick={() => set({ name: n })}
                className="rounded-chip border border-dashed border-claude px-1.5 text-xs leading-5 text-claude-ink hover:bg-claude/20"
              >
                {n}
              </button>
            ))}
          </div>
        )}
      </Row>
      <Row label="Logline">
        <input
          aria-label="Logline"
          className={INPUT}
          value={draft.logline ?? ""}
          disabled={disabled}
          onChange={(event) => set({ logline: event.target.value })}
        />
      </Row>
      <Fields
        title={
          draft.kind === "location" ? "Caractéristiques permanentes" : "Ce qui ne change jamais"
        }
        values={draft.core ?? {}}
        fields={profileFields(draft.kind).core}
        disabled={disabled}
        onChange={(core) => set({ core })}
      />
      <Row label="Palette">
        <div className="flex flex-wrap items-center gap-1.5" data-testid="profile-palette">
          {palette.map((hex) => (
            <span
              key={hex}
              className="inline-flex h-6 items-center gap-1 rounded-chip border border-line bg-raised pr-0.5 pl-1 text-xs"
            >
              <span
                aria-hidden="true"
                className="size-3.5 rounded-sm border border-line"
                style={{ backgroundColor: hex }}
              />
              <span className="font-mono">{hex}</span>
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Retirer ${hex}`}
                disabled={disabled}
                onClick={() => set({ palette: palette.filter((c) => c !== hex) })}
              >
                <X aria-hidden="true" />
              </Button>
            </span>
          ))}
          <input
            aria-label="Ajouter une couleur"
            placeholder="#C9A227"
            className={cn(INPUT, "w-24 font-mono")}
            value={colour}
            disabled={disabled}
            onChange={(event) => setColour(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                addColour();
              }
            }}
          />
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Ajouter la couleur"
            disabled={disabled || !cleanHex(colour)}
            onClick={addColour}
          >
            <Plus aria-hidden="true" />
          </Button>
        </div>
      </Row>
      <Fields
        title={draft.kind === "location" ? "Peut changer" : "Ce qui peut changer"}
        values={draft.surface ?? {}}
        fields={profileFields(draft.kind).surface}
        disabled={disabled}
        onChange={(surface) => set({ surface })}
      />
      {draft.kind !== "location" && (
        <Row label="Personnalité">
          <textarea
            aria-label="Personnalité"
            rows={2}
            className={cn(INPUT, "h-auto py-1")}
            value={draft.personality ?? ""}
            disabled={disabled}
            onChange={(event) => set({ personality: event.target.value })}
          />
        </Row>
      )}
      <Row label="Interdits">
        <input
          aria-label="Interdits"
          placeholder="jamais de lunettes, pas de chapeau"
          className={INPUT}
          value={donts}
          disabled={disabled}
          onChange={(event) => setDonts(event.target.value)}
        />
      </Row>
      <Row label="Tags">
        <div className="flex flex-wrap items-center gap-1.5">
          {tags.map((t) => (
            <TagChip
              key={t}
              label={t}
              onRemove={disabled ? undefined : () => set({ tags: tags.filter((x) => x !== t) })}
            />
          ))}
          <input
            aria-label="Ajouter un tag au profil"
            placeholder="nuit"
            className={cn(INPUT, "w-28")}
            value={tag}
            disabled={disabled}
            onChange={(event) => setTag(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                addTag();
              }
            }}
          />
        </div>
      </Row>
      <div className="border-t border-claude/30 pt-2">
        <PromptEditor
          label="Prompt de génération (EN)"
          placeholder="The base prompt the concepts start from"
          initial={draft.generation_prompt as PromptDoc}
          onChange={(doc) => set({ generation_prompt: toApiPromptDoc(doc) })}
          disabled={disabled}
        />
      </div>
      <footer className="flex flex-wrap items-end justify-between gap-2 border-t border-claude/30 pt-3">
        <div className="flex gap-2">
          <NextSlot when={claude}>
            <NextButton
              variant={claude ? undefined : "outline"}
              data-testid="profile-apply"
              disabled={disabled || applying}
              onClick={apply}
            >
              <Check aria-hidden="true" />
              {applying ? "Application…" : claude ? "Appliquer la fiche" : "Appliquer"}
            </NextButton>
          </NextSlot>
          {onIgnore && (
            <Button variant="ghost" disabled={applying} onClick={onIgnore}>
              Ignorer
            </Button>
          )}
        </div>
        {regenerate}
      </footer>
    </section>
  );
}
