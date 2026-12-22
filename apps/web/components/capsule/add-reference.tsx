"use client";

import { BadgeCheck, ImagePlus, X } from "lucide-react";
import { useState } from "react";
import { useFrame } from "@/components/frame/frame-provider";
import { AngleControl, ChoiceControl } from "@/components/studio/meta-row";
import { Button } from "@/components/ui/button";
import {
  type AddReferenceChoice,
  type CapsuleItem,
  ROLE_NAMES,
  addRoles,
  referenceLabel,
} from "@/lib/capsule";
import { useActiveReferences, useAddReference, useReferenceTargets } from "@/lib/capsule-queries";
import { kindName } from "@/lib/entity";
import type { MediaItem } from "@/lib/media";
import { EXPRESSIONS } from "@/lib/meta";
import { cn } from "@/lib/utils";
import { type AssetSrc, RefImage, storedSrc } from "./reference-review";

export interface ReferenceTarget {
  id: string;
  name: string;
  kind: string;
}

/**
 * « Ajouter aux références » (ST-19): the entity, the role (with its angle or expression),
 * the references the entity already has, then « Ajouter et approuver »: one gesture, by a
 * person. The approved references go with the entity into every generation that mentions it.
 */
export function AddReferenceForm({
  media,
  targets,
  initialEntityId,
  active,
  srcOf = storedSrc,
  pending,
  error,
  done,
  onEntityChange,
  onSubmit,
  onClose,
}: {
  media: Pick<MediaItem, "label" | "src"> & Partial<Pick<MediaItem, "kind">>;
  targets: readonly ReferenceTarget[];
  initialEntityId?: string | null;
  /** The approved references of the entity picked; undefined while they load. */
  active: readonly CapsuleItem[] | undefined;
  srcOf?: AssetSrc;
  pending: boolean;
  error: string | null;
  /** The reference just added and approved. */
  done: { item: CapsuleItem; entity: string } | null;
  onEntityChange?: (entityId: string) => void;
  onSubmit: (choice: AddReferenceChoice) => void;
  onClose: () => void;
}) {
  const [entityId, setEntityId] = useState(
    initialEntityId && targets.some((t) => t.id === initialEntityId)
      ? initialEntityId
      : (targets[0]?.id ?? ""),
  );
  const entity = targets.find((t) => t.id === entityId);
  const clip = media.kind === "video";
  const roles = addRoles(entity?.kind ?? "character", clip ? "video" : "image");
  const [roleKey, setRoleKey] = useState<string>(roles[0]!.role);
  const role = roles.find((r) => r.role === roleKey) ?? roles[0]!;
  const [yaw, setYaw] = useState(0);
  const [expression, setExpression] = useState("neutral");
  const pick = (id: string) => {
    setEntityId(id);
    // Another kind has other roles: back to its usual one.
    const kind = targets.find((t) => t.id === id)?.kind ?? "character";
    setRoleKey(addRoles(kind, clip ? "video" : "image")[0]!.role);
    onEntityChange?.(id);
  };
  return (
    <section
      aria-label="Ajouter aux références"
      data-testid="add-reference"
      data-state={done ? "done" : pending ? "pending" : "ready"}
      className="flex w-80 flex-col gap-3 rounded-card border border-line bg-panel p-3 text-sm shadow-lg"
    >
      <header className="flex items-center gap-2">
        <ImagePlus aria-hidden="true" className="size-4 text-ink-muted" />
        <h2 className="mr-auto font-semibold">Ajouter aux références</h2>
        <Button variant="ghost" size="icon-xs" aria-label="Fermer" onClick={onClose}>
          <X aria-hidden="true" />
        </Button>
      </header>
      <p className="truncate text-xs text-ink-muted" title={media.label}>
        {clip ? "Vidéo" : "Image"} : {media.label}
      </p>
      {targets.length === 0 ? (
        <p className="text-xs text-ink-muted" data-testid="add-reference-empty">
          Aucun personnage ni lieu dans cet univers : créez-en un depuis le Lab.
        </p>
      ) : (
        <>
          <label className="flex flex-col gap-1 text-xs text-ink-muted">
            Pour
            <select
              data-testid="add-reference-entity"
              value={entityId}
              onChange={(event) => pick(event.target.value)}
              className="h-8 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink"
            >
              {targets.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} · {kindName(t.kind)}
                </option>
              ))}
            </select>
          </label>
          <fieldset className="flex flex-col gap-1">
            <legend className="text-xs text-ink-muted">Rôle</legend>
            <div className="flex flex-wrap gap-1">
              {roles.map((r) => (
                <button
                  key={r.role}
                  type="button"
                  data-testid="add-reference-role"
                  data-role={r.role}
                  aria-pressed={r.role === role.role}
                  onClick={() => setRoleKey(r.role)}
                  className={cn(
                    "rounded-chip border px-2 py-0.5 text-xs",
                    r.role === role.role
                      ? "border-ink bg-raised text-ink"
                      : "border-line text-ink-muted hover:text-ink",
                  )}
                >
                  {r.label}
                </button>
              ))}
            </div>
          </fieldset>
          {role.asks === "yaw" && (
            <div className="flex items-center gap-2 text-xs text-ink-muted">
              Angle
              <AngleControl yaw={yaw} label="Angle de la vue" onChange={setYaw} />
            </div>
          )}
          {role.asks === "expression" && (
            <div className="flex items-center gap-2 text-xs text-ink-muted">
              Expression
              <ChoiceControl
                value={expression}
                choices={EXPRESSIONS}
                label="Expression"
                onChange={setExpression}
              />
            </div>
          )}
          <div className="flex flex-col gap-1" data-testid="add-reference-active">
            <span className="text-xs text-ink-muted">
              {active === undefined
                ? "Références actives…"
                : `Références actives de ${entity?.name ?? "l’entité"} (${active.length})`}
            </span>
            {active && active.length > 0 && (
              <ul className="flex flex-wrap gap-1">
                {active
                  .filter((i) => i.asset.kind === "image")
                  .slice(0, 12)
                  .map((i) => (
                    <li
                      key={i.id}
                      data-testid="add-reference-active-item"
                      title={referenceLabel(i)}
                    >
                      <RefImage asset={i.asset} alt={referenceLabel(i)} height={40} srcOf={srcOf} />
                    </li>
                  ))}
              </ul>
            )}
            <span className="text-[0.6875rem] text-ink-muted">
              {clip
                ? "Un mouvement ne part pas tout seul : on le choisit dans les références d’une vidéo, ou on le modifie pour le rejouer."
                : `Elles partent avec chaque génération qui mentionne @${entity?.name ?? "l’entité"}.`}
            </span>
          </div>
          {error && (
            <p role="alert" className="text-xs text-danger">
              {error}
            </p>
          )}
          {done ? (
            <p
              role="status"
              data-testid="add-reference-done"
              className="flex items-center gap-1 text-xs text-approved"
            >
              <BadgeCheck aria-hidden="true" className="size-3.5" />
              Approuvée comme{" "}
              {(
                roles.find((r) => r.role === done.item.role)?.label ?? ROLE_NAMES[done.item.role]
              ).toLowerCase()}{" "}
              de {done.entity}.
            </p>
          ) : (
            <Button
              size="sm"
              data-testid="add-reference-submit"
              disabled={pending || !entity}
              onClick={() =>
                onSubmit({
                  entityId,
                  role: role.role,
                  yaw: role.asks === "yaw" ? yaw : null,
                  expression: role.asks === "expression" ? expression : null,
                })
              }
            >
              <BadgeCheck aria-hidden="true" />
              {pending ? "Ajout…" : "Ajouter et approuver"}
            </Button>
          )}
        </>
      )}
    </section>
  );
}

/** The viewer's « Ajouter aux références » button and its form, for an image or a clip it
 * shows; a clip becomes a motion reference (L2-08), checked by the server. */
export function AddReference({ media }: { media: MediaItem }) {
  const [open, setOpen] = useState(false);
  if (media.kind === "audio" || !media.assetId) return null;
  return (
    <div className="relative">
      <Button
        size="sm"
        variant="outline"
        data-testid="viewer-add-reference"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <ImagePlus aria-hidden="true" />
        Ajouter aux références
      </Button>
      {open && (
        <div className="absolute top-full right-0 z-10 mt-1">
          <ConnectedForm key={media.id} media={media} onClose={() => setOpen(false)} />
        </div>
      )}
    </div>
  );
}

function ConnectedForm({ media, onClose }: { media: MediaItem; onClose: () => void }) {
  const { universeId } = useFrame();
  const targets = useReferenceTargets(universeId);
  const list = (targets.data ?? []).filter(
    (t) => media.kind !== "video" || t.kind === "character" || t.kind === "creature",
  );
  const first =
    media.entityId && list.some((t) => t.id === media.entityId) ? media.entityId : list[0]?.id;
  const [entityId, setEntityId] = useState<string | null>(null);
  const shown = entityId ?? first ?? null;
  const active = useActiveReferences(shown);
  const add = useAddReference();
  const [done, setDone] = useState<{ item: CapsuleItem; entity: string } | null>(null);
  if (targets.isPending) return <p className="text-xs text-ink-muted">Chargement…</p>;
  return (
    <AddReferenceForm
      media={media}
      targets={list}
      initialEntityId={shown}
      active={active.data}
      pending={add.isPending}
      error={add.error ? add.error.message : null}
      done={done}
      onEntityChange={(id) => {
        setEntityId(id);
        setDone(null);
      }}
      onSubmit={(choice) =>
        add.mutate(
          { media: { assetId: media.assetId!, outputId: media.outputId }, choice },
          {
            onSuccess: (item) =>
              setDone({ item, entity: list.find((t) => t.id === choice.entityId)?.name ?? "" }),
          },
        )
      }
      onClose={onClose}
    />
  );
}
