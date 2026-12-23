import { CircleAlert, OctagonAlert } from "lucide-react";
import { type Finding, isSerious } from "@/lib/episode";
import { cn } from "@/lib/utils";

/** What the rules of the canon say of a script or of a shot, the serious ones first. */
export function Findings({
  findings,
  label = "Points d’attention",
}: {
  findings: readonly Finding[];
  label?: string;
}) {
  if (findings.length === 0) return null;
  const sorted = [...findings].sort((a, b) => Number(isSerious(b)) - Number(isSerious(a)));
  return (
    <ul aria-label={label} data-testid="findings" className="flex flex-col gap-1.5">
      {sorted.map((f, i) => {
        const serious = isSerious(f);
        const Icon = serious ? OctagonAlert : CircleAlert;
        return (
          <li
            key={`${f.rule_id}-${i}`}
            data-severity={f.severity}
            className={cn("flex items-start gap-2 text-sm", serious ? "text-danger" : "text-cost")}
          >
            <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            <span>
              {f.message}
              {f.evidence && <span className="block text-ink-muted">« {f.evidence} »</span>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
