import { formatScore } from "@/lib/capsule";
import { cn } from "@/lib/utils";

/**
 * How close a reference is to the anchors (cosine to their centroid, L1-08): a bar with the
 * threshold marked; under it the gauge turns red and says the reference is flagged.
 */
export function IdentityGauge({
  identity,
  threshold,
  measured = true,
  className,
}: {
  /** Null: not measured yet (no build, or no embedder). */
  identity: number | null;
  threshold: number;
  /** False: no embedder here, so no score at all (ST-17): the gauge says so instead. */
  measured?: boolean;
  className?: string;
}) {
  if (!measured) {
    return (
      <div
        className={cn("flex flex-col gap-1", className)}
        data-testid="identity-gauge"
        data-measured="false"
      >
        <div className="flex items-baseline justify-between gap-2 text-xs">
          <span className="text-ink-muted">Identité</span>
          <span className="text-ink-muted">pas de score</span>
        </div>
        <p
          className="text-[0.6875rem] leading-snug text-ink-muted"
          data-testid="identity-unmeasured"
        >
          Aucun service d’empreinte n’est branché : aucun score n’est calculé. Comparez l’image à la
          référence officielle à côté, ou demandez à Claude de décrire les différences.
        </p>
      </div>
    );
  }
  const below = identity !== null && identity < threshold;
  const width = identity === null ? 0 : Math.max(0, Math.min(1, identity)) * 100;
  return (
    <div
      className={cn("flex flex-col gap-1", className)}
      data-testid="identity-gauge"
      data-identity={identity ?? undefined}
      data-below={identity === null ? undefined : String(below)}
    >
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="text-ink-muted">Identité</span>
        <span
          className={cn(
            "tabular-nums",
            below ? "text-danger" : identity === null ? "text-ink-muted" : "text-ink",
          )}
        >
          {identity === null ? "non mesurée" : formatScore(identity)}
        </span>
      </div>
      <div
        // Not measured: no value to announce, the text above says so.
        {...(identity === null
          ? { "aria-hidden": true }
          : {
              role: "meter",
              "aria-label": "Ressemblance avec la référence officielle",
              "aria-valuemin": 0,
              "aria-valuemax": 1,
              "aria-valuenow": identity,
              "aria-valuetext": formatScore(identity),
            })}
        className="relative h-1.5 overflow-hidden rounded-full bg-raised"
      >
        <div
          className={cn("h-full rounded-full", below ? "bg-danger" : "bg-approved")}
          style={{ width: `${width}%` }}
        />
        <div
          aria-hidden="true"
          className="absolute inset-y-0 w-px bg-ink"
          style={{ left: `${threshold * 100}%` }}
          title={`Seuil ${formatScore(threshold)}`}
        />
      </div>
      {below && (
        <span className="text-[0.6875rem] text-danger" data-testid="identity-below">
          Sous le seuil ({formatScore(threshold)}) : cette image ressemble peu à la référence
          officielle.
        </span>
      )}
    </div>
  );
}
