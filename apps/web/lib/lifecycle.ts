/** Lifecycle of a creative object (docs/plan.md 2 and 17.4): one look per state, everywhere. */

export const LIFECYCLES = ["draft", "candidate", "approved", "canonical", "archived"] as const;
export type Lifecycle = (typeof LIFECYCLES)[number];

export function isLifecycle(value: string): value is Lifecycle {
  return (LIFECYCLES as readonly string[]).includes(value);
}

export const LIFECYCLE_LABELS: Record<Lifecycle, string> = {
  draft: "Brouillon",
  candidate: "Candidat",
  approved: "Approuvé",
  canonical: "Canon",
  archived: "Archivé",
};

/**
 * Accessible name of a badge. Only the canonical state shows the capsule version ("Canon v2"):
 * a draft has no capsule, and an approved version is not yet the one the story uses.
 */
export function lifecycleName(lifecycle: Lifecycle, capsuleVersion?: number | null): string {
  const label = LIFECYCLE_LABELS[lifecycle];
  if (lifecycle === "canonical" && capsuleVersion != null) {
    if (!Number.isInteger(capsuleVersion) || capsuleVersion < 1) {
      throw new RangeError(`capsule version must be a positive integer: ${capsuleVersion}`);
    }
    return `${label} v${capsuleVersion}`;
  }
  return label;
}
