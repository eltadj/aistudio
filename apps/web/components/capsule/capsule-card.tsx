"use client";

import { AlertTriangle, Check, Circle, ChevronRight } from "lucide-react";
import { type ReactNode, createContext, useContext } from "react";
import { AudioPlayer } from "@/components/media/audio-player";
import {
  type CapsuleBuild,
  type CapsuleCheck,
  type CapsuleItem,
  coverage,
  flagged,
  formatScore,
  outsideChecklist,
  referenceLabel,
  shortSha,
} from "@/lib/capsule";
import { cn } from "@/lib/utils";
import { type AssetSrc, RefImage, storedSrc, useOpenReferences } from "./reference-review";

/** Opens the viewer on a reference of the card, among its approved ones (ST-18). */
const OpenReference = createContext<((item: CapsuleItem) => void) | null>(null);

function useOpen(item: CapsuleItem | undefined): (() => void) | undefined {
  const open = useContext(OpenReference);
  return open && item ? () => open(item) : undefined;
}

const SLOT_HEIGHT = 128;
const VOICE_HEIGHT = 36;

function Slot({
  label,
  item,
  srcOf,
}: {
  label: string;
  item: CapsuleItem | undefined;
  srcOf: AssetSrc;
}) {
  const open = useOpen(item);
  return (
    <li
      data-testid="capsule-slot"
      data-covered={String(Boolean(item))}
      className="flex flex-col items-start gap-1"
    >
      {item ? (
        <RefImage asset={item.asset} alt={label} height={SLOT_HEIGHT} srcOf={srcOf} onOpen={open} />
      ) : (
        <span
          className="flex items-end rounded-chip border border-dashed border-line-strong p-1 text-[0.6875rem] text-ink-muted"
          style={{ height: SLOT_HEIGHT, width: Math.round(SLOT_HEIGHT * 0.75) }}
        >
          manque
        </span>
      )}
      <span className="max-w-24 text-[0.6875rem] leading-tight text-ink-muted">{label}</span>
    </li>
  );
}

function CheckRow({
  check,
  items,
  srcOf,
}: {
  check: CapsuleCheck;
  items: ReadonlyMap<string, CapsuleItem>;
  srcOf: AssetSrc;
}) {
  const anchors = [...items.values()].filter((i) => i.status === "approved" && i.is_anchor);
  const voices = [...items.values()].filter((i) => i.status === "approved" && i.role === "voice");
  const shown = check.key === "anchor" ? anchors : check.key === "voice" ? voices : [];
  const open = useContext(OpenReference);
  return (
    <li
      data-testid="capsule-check"
      data-key={check.key}
      data-ok={String(check.ok)}
      className="flex flex-col gap-2 border-b border-line pb-3 last:border-b-0"
    >
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {check.ok ? (
          <Check aria-hidden="true" className="size-4 text-approved" />
        ) : (
          <Circle
            aria-hidden="true"
            className={cn("size-4", check.required ? "text-candidate" : "text-ink-faint")}
          />
        )}
        <span className="font-medium">{check.label}</span>
        <span className="text-ink-muted tabular-nums" data-testid="capsule-check-count">
          {coverage(check)}
        </span>
        <span className="text-xs text-ink-muted">
          {check.required ? "obligatoire" : "facultatif"}
        </span>
        {check.key === "voice" && !check.ok && (
          <span className="text-xs text-ink-muted">· à choisir dans Voix</span>
        )}
      </div>
      {check.slots.length > 0 && (
        <ul className="flex flex-wrap gap-2 pl-6">
          {check.slots.map((s) => (
            <Slot
              key={s.key}
              label={s.label}
              item={s.covered_by ? items.get(s.covered_by) : undefined}
              srcOf={srcOf}
            />
          ))}
        </ul>
      )}
      {shown.length > 0 && (
        <ul className="flex flex-wrap gap-2 pl-6">
          {shown.map((i) =>
            i.asset.kind === "audio" ? (
              <li key={i.id} className="w-full max-w-md" data-testid="capsule-voice">
                <AudioPlayer
                  src={srcOf(i.asset, "full")}
                  durationMs={i.asset.duration_ms}
                  label="Voix de la capsule"
                  height={VOICE_HEIGHT}
                  className="p-2"
                />
              </li>
            ) : (
              <li key={i.id}>
                <RefImage
                  asset={i.asset}
                  alt={referenceLabel(i)}
                  height={SLOT_HEIGHT}
                  srcOf={srcOf}
                  onOpen={open ? () => open(i) : undefined}
                />
              </li>
            ),
          )}
        </ul>
      )}
    </li>
  );
}

/** Every approved reference of the capsule, whatever the checklist counts: what the next
 * version's manifest holds (ST-15). Shown before any check, so nothing approved is hidden. */
function ApprovedReferences({
  items,
  outside,
  srcOf,
}: {
  items: readonly CapsuleItem[];
  /** Ids that fill no checklist line; null before the first check. */
  outside: ReadonlySet<string> | null;
  srcOf: AssetSrc;
}) {
  const approved = items.filter((i) => i.status === "approved" && i.role !== "negative");
  const open = useContext(OpenReference);
  return (
    <section
      aria-label="Références approuvées"
      data-testid="capsule-approved"
      data-count={approved.length}
      className="flex flex-col gap-2"
    >
      <h3 className="text-sm font-medium text-ink">
        Ce qui accompagnera chaque scène ({approved.length})
      </h3>
      {approved.length === 0 ? (
        <p className="text-xs text-ink-muted">
          Rien pour l’instant : validez des images de la planche.
        </p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {approved.map((i) => {
            const off = outside?.has(i.id) ?? false;
            return (
              <li
                key={i.id}
                data-testid="capsule-approved-item"
                data-item-id={i.id}
                data-asset-id={i.asset.id}
                data-outside={String(off)}
                className={cn(
                  "flex flex-col items-start gap-1",
                  // The words wrap under the image, at its width.
                  i.asset.kind === "image" && "w-min",
                )}
              >
                {i.asset.kind === "image" ? (
                  <RefImage
                    asset={i.asset}
                    alt={referenceLabel(i)}
                    height={SLOT_HEIGHT}
                    srcOf={srcOf}
                    onOpen={open ? () => open(i) : undefined}
                  />
                ) : (
                  <span className="rounded-chip border border-line px-2 py-1 text-[0.6875rem] text-ink">
                    {i.asset.kind === "audio" ? "Voix" : "Vidéo"}
                  </span>
                )}
                <span className="text-[0.6875rem] leading-tight text-ink-muted">
                  {referenceLabel(i)}
                </span>
                {off && (
                  <span
                    className="rounded-chip border border-line-strong px-1 text-[0.6875rem] text-ink-muted"
                    title="Dans la capsule, mais ne remplit aucune ligne de la liste de contrôle (angle ou expression manquant)"
                  >
                    en plus
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** What the identity check measures, against which images, and its limits (ST-17). */
function Measured({
  build,
  items,
  srcOf,
}: {
  build: CapsuleBuild;
  items: ReadonlyMap<string, CapsuleItem>;
  srcOf: AssetSrc;
}) {
  const compared = build.coherence.compared_with
    .map((id) => items.get(id))
    .filter((i): i is CapsuleItem => Boolean(i));
  const measured = build.coherence.model !== null;
  const open = useContext(OpenReference);
  return (
    <dl
      className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-[0.6875rem] leading-snug"
      data-testid="coherence-explained"
    >
      <dt className="text-ink-muted">{measured ? "Ce qui est mesuré" : "Ce qui serait mesuré"}</dt>
      <dd className="text-ink">
        La ressemblance de l’empreinte visuelle de chaque image (un vecteur calculé par un modèle
        d’image{build.coherence.model ? `, ${build.coherence.model}` : ""}) avec la moyenne de
        celles des images ci-dessous. Sous {formatScore(build.coherence.threshold)}, l’image est
        signalée.
      </dd>
      <dt className="text-ink-muted">{measured ? "Comparée à" : "Serait comparée à"}</dt>
      <dd>
        {compared.length === 0 ? (
          <span className="text-ink-muted">aucune référence officielle : choisissez-en une.</span>
        ) : (
          <ul className="flex flex-wrap items-end gap-2" data-testid="coherence-compared">
            {compared.map((item) => (
              <li key={item.id} data-testid="coherence-compared-item" data-item-id={item.id}>
                <RefImage
                  asset={item.asset}
                  alt={referenceLabel(item)}
                  height={48}
                  srcOf={srcOf}
                  onOpen={open ? () => open(item) : undefined}
                />
              </li>
            ))}
            <li className="text-ink-muted">
              {build.coherence.reference === "candidate_anchors"
                ? "référence officielle encore à valider"
                : compared.length > 1
                  ? "références officielles"
                  : "référence officielle"}
            </li>
          </ul>
        )}
      </dd>
      <dt className="text-ink-muted">Limites</dt>
      <dd className="text-ink">
        Un score ne dit pas ce qui diffère (visage, coiffure, vêtements, style). Il baisse pour un
        profil, un dos, un autre cadrage ou un autre éclairage sans que l’image soit fausse. Il aide
        à trier ; la décision reste la vôtre.
      </dd>
    </dl>
  );
}

const REFERENCE_NAMES = {
  anchors: "aux références officielles",
  candidate_anchors: "aux références officielles encore à valider",
} as const;

/**
 * Step 12, Capsule (docs/plan.md 17.7): the checklist of the character's capsule (anchor,
 * views, expressions, voice) with what covers each cell, the coherence report (references
 * under the identity threshold) and the manifest of the next version, content-addressed.
 */
export function CapsuleCard({
  build,
  items,
  stale,
  measure,
  generate,
  srcOf = storedSrc,
}: {
  build: CapsuleBuild | null;
  items: readonly CapsuleItem[];
  /** Approved references changed since this build. */
  stale: boolean;
  /** The paid check (its estimate shows first). */
  measure: ReactNode;
  /** « Générer les manquants », when the sheet can make them. */
  generate: ReactNode | null;
  srcOf?: AssetSrc;
}) {
  const byId = new Map(items.map((i) => [i.id, i]));
  const missing = build?.checks.filter((c) => c.required && !c.ok).map((c) => c.label) ?? [];
  const low = build ? flagged(build) : [];
  const openRef = useOpenReferences(
    items.filter((i) => i.status === "approved"),
    srcOf,
  );
  return (
    <OpenReference.Provider value={openRef}>
      <section
        aria-label="Capsule"
        data-testid="capsule-card"
        className="flex flex-col gap-5 rounded-card bg-panel p-5"
      >
        <header className="flex flex-wrap items-center gap-3">
          <h2 className="mr-auto text-lg font-semibold">
            Carte d’identité
            {build && build.version > 1 && (
              <span className="font-normal text-ink-muted"> · version {build.version}</span>
            )}
          </h2>
          {measure}
        </header>

        <ApprovedReferences
          items={items}
          outside={build ? outsideChecklist(build, items) : null}
          srcOf={srcOf}
        />

        {!build ? (
          <p className="text-sm text-ink-muted" data-testid="capsule-unchecked">
            Vérifiez pour voir ce qui manque et si toutes les images se ressemblent.
          </p>
        ) : (
          <>
            {stale && (
              <p className="text-xs text-candidate" data-testid="capsule-stale">
                Des références ont changé depuis la vérification : vérifiez de nouveau.
              </p>
            )}
            <div
              data-testid="capsule-checklist"
              data-complete={String(build.complete)}
              className={cn(
                "rounded-chip border px-3 py-2 text-sm",
                build.complete
                  ? "border-approved/40 bg-approved-soft text-approved"
                  : "border-candidate/40 bg-candidate-soft text-candidate",
              )}
            >
              {build.complete
                ? "Tout y est : prêt pour le canon."
                : `Il manque : ${missing.join(", ")}.`}
            </div>
            <ul className="flex flex-col gap-3" aria-label="Liste de contrôle">
              {build.checks.map((c) => (
                <CheckRow key={c.key} check={c} items={byId} srcOf={srcOf} />
              ))}
            </ul>
            {generate}

            <details data-testid="capsule-details" className="group/details" open={low.length > 0}>
              <summary className="flex h-9 cursor-pointer list-none items-center gap-2 text-sm text-ink-muted select-none marker:hidden hover:text-ink">
                <ChevronRight
                  aria-hidden="true"
                  className="size-4 transition-transform group-open/details:rotate-90"
                />
                Ressemblance et détails techniques
              </summary>
              <div className="flex flex-col gap-4 pt-2">
                <section
                  aria-label="Cohérence"
                  data-testid="capsule-coherence"
                  data-measured={String(build.coherence.model !== null)}
                  className="flex flex-col gap-2"
                >
                  <h3 className="text-xs font-medium text-ink-muted">Cohérence de l’identité</h3>
                  <Measured build={build} items={byId} srcOf={srcOf} />
                  {build.coherence.model === null ? (
                    <p className="text-xs text-ink" data-testid="coherence-unmeasured">
                      Aucun service d’empreinte n’est branché ici : aucun score n’est calculé.
                      Comparez chaque référence à la référence officielle, côte à côte dans la
                      planche, ou demandez à Claude de décrire les différences (payant, estimé
                      avant).
                    </p>
                  ) : build.coherence.reference === null ? (
                    <p className="text-xs text-ink-muted">
                      Choisissez une référence officielle pour mesurer la cohérence.
                    </p>
                  ) : (
                    <>
                      <p className="text-xs text-ink-muted">
                        Comparée {REFERENCE_NAMES[build.coherence.reference]}, seuil{" "}
                        {formatScore(build.coherence.threshold)} ({build.coherence.scores.length}{" "}
                        mesurée
                        {build.coherence.scores.length > 1 ? "s" : ""}).
                      </p>
                      {low.length === 0 ? (
                        <p className="text-xs text-approved" data-testid="coherence-ok">
                          Aucune référence sous le seuil.
                        </p>
                      ) : (
                        <ul className="flex flex-wrap gap-3">
                          {low.map((s) => {
                            const item = byId.get(s.item_id);
                            return (
                              <li
                                key={s.item_id}
                                data-testid="flagged-item"
                                data-item-id={s.item_id}
                                className="flex flex-col items-start gap-1"
                              >
                                {item && (
                                  <span className="rounded-chip border-2 border-danger">
                                    <RefImage
                                      asset={item.asset}
                                      alt={referenceLabel(item)}
                                      height={SLOT_HEIGHT}
                                      srcOf={srcOf}
                                      onOpen={() => openRef(item)}
                                    />
                                  </span>
                                )}
                                <span className="flex items-center gap-1 text-[0.6875rem] text-danger">
                                  <AlertTriangle aria-hidden="true" className="size-3" />
                                  {formatScore(s.identity)}
                                  {item && (
                                    <span className="text-ink-muted">· {referenceLabel(item)}</span>
                                  )}
                                </span>
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </>
                  )}
                </section>

                <footer
                  data-testid="capsule-manifest"
                  data-sha={build.manifest_sha256}
                  className="flex flex-wrap items-center gap-2 border-t border-line pt-3 text-xs text-ink-muted"
                >
                  Manifeste v{build.version} · {build.manifest.items.length} référence
                  {build.manifest.items.length > 1 ? "s" : ""} approuvée
                  {build.manifest.items.length > 1 ? "s" : ""} ·{" "}
                  <span className="font-mono" title={build.manifest_sha256}>
                    sha256 {shortSha(build.manifest_sha256)}
                  </span>
                </footer>
              </div>
            </details>
          </>
        )}
      </section>
    </OpenReference.Provider>
  );
}
