"use client";

import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import type { Entity } from "@/lib/canon";
import { initials } from "@/lib/entity";

/** « À qui donner cette voix ? »: a voice studio opened for nobody asks once the voice is
 * found. The voice they had, if any, is replaced. */
export function GiveVoice({
  characters,
  voiced,
  busy,
  thumbOf = assetContentUrl,
  onGive,
  onCancel,
}: {
  /** The universe's characters, drafts included; null while they are read. */
  characters: readonly Entity[] | null;
  /** Who already has a voice. */
  voiced: ReadonlySet<string>;
  busy: boolean;
  thumbOf?: (assetId: string) => string;
  onGive: (entity: Entity) => void;
  onCancel: () => void;
}) {
  return (
    <div
      role="dialog"
      aria-label="À qui donner cette voix ?"
      data-testid="give-voice"
      className="flex flex-col gap-2 rounded-card border border-line bg-overlay p-3"
    >
      <p className="text-sm font-medium">À qui donner cette voix ?</p>
      {characters === null ? (
        <span className="block h-11 animate-pulse rounded-chip bg-raised motion-reduce:animate-none" />
      ) : characters.length === 0 ? (
        <p className="text-sm text-ink-muted">
          Aucun personnage encore : créez-en un dans le Creative Lab, sa voix vous attendra ici.
        </p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {characters.map((e) => (
            <li key={e.id}>
              <button
                type="button"
                data-testid="give-to"
                data-slug={e.slug}
                disabled={busy}
                onClick={() => onGive(e)}
                className="flex items-center gap-2 rounded-chip border border-line py-1 pr-3 pl-1 text-left hover:border-ink-faint disabled:opacity-50"
              >
                <Thumb
                  src={e.thumbnail_asset_id ? thumbOf(e.thumbnail_asset_id) : null}
                  alt=""
                  seed={e.slug}
                  label={initials(e.name)}
                  className="size-9"
                />
                <span>
                  <span className="block text-sm">{e.name}</span>
                  <span className="block text-xs text-ink-muted">
                    {voiced.has(e.id) ? "remplace sa voix" : "pas encore de voix"}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <Button size="sm" variant="ghost" className="self-start" disabled={busy} onClick={onCancel}>
        Annuler
      </Button>
    </div>
  );
}
