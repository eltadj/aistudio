import { Check, CircleAlert, CircleHelp, OctagonAlert } from "lucide-react";
import type { Take } from "@/lib/episode";
import {
  type Defect,
  defectTitle,
  defectWhere,
  doubts,
  repairStory,
  setAside,
  sureDefects,
  takeVerdict,
} from "@/lib/quality";
import { adoptedStory } from "@/lib/reading";
import { cn } from "@/lib/utils";

const TONES = {
  good: { icon: Check, className: "text-approved" },
  bad: { icon: OctagonAlert, className: "text-danger" },
  unknown: { icon: CircleHelp, className: "text-ink-muted" },
} as const;

/** `onJudge`: a person says that a defect is none, or that it counts again. */
type Judge = (defect: Defect, status: "open" | "wontfix") => void;

function DefectRow({ defect, onJudge }: { defect: Defect; onJudge?: Judge }) {
  const aside = defect.status === "wontfix";
  return (
    <li
      data-testid="defect"
      data-code={defect.code}
      data-status={defect.status}
      data-origin={defect.origin}
      className="flex items-start gap-2 text-sm"
    >
      <CircleAlert
        aria-hidden="true"
        className={cn(
          "mt-0.5 size-4 shrink-0",
          aside ? "text-ink-muted" : defect.sure ? "text-danger" : "text-cost",
        )}
      />
      <span>
        <span className="font-medium">{defectTitle(defect)}</span>
        <span className="text-ink-muted"> · {defectWhere(defect)}</span>
        {defect.description && <span className="block">{defect.description}</span>}
        {onJudge && (defect.status === "open" || aside) && (
          <button
            type="button"
            data-testid="judge-defect"
            onClick={() => onJudge(defect, aside ? "open" : "wontfix")}
            className="mt-0.5 text-xs text-ink-muted underline-offset-2 hover:text-ink hover:underline"
          >
            {aside
              ? "Le compter de nouveau"
              : defect.origin === "human"
                ? "Retirer cette note"
                : "Ce n’est pas un défaut"}
          </button>
        )}
      </span>
    </li>
  );
}

/** What the studio found in a take: its defects first, then its doubts and what it did not see. */
export function TakeVerdict({ take, onJudge }: { take: Take; onJudge?: Judge }) {
  const verdict = takeVerdict(take);
  const story = repairStory(take) ?? adoptedStory(take);
  if (!verdict && !story) return null;
  const sure = sureDefects(take);
  const maybe = doubts(take);
  const aside = setAside(take);
  const Icon = verdict ? TONES[verdict.tone].icon : null;
  return (
    <div className="flex flex-col gap-2">
      {story && (
        <p
          data-testid={take.adopted_from ? "adopted-story" : "repair-story"}
          className="text-sm text-ink-muted"
        >
          {story}
        </p>
      )}
      {verdict && Icon && (
        <p
          data-testid="take-verdict"
          data-tone={verdict.tone}
          className={cn(
            "flex items-center gap-1.5 text-sm font-medium",
            TONES[verdict.tone].className,
          )}
        >
          <Icon aria-hidden="true" className="size-4 shrink-0" />
          {verdict.text}
        </p>
      )}
      {sure.length > 0 && (
        <ul aria-label="Défauts trouvés" className="flex flex-col gap-1.5">
          {sure.map((d) => (
            <DefectRow key={d.id} defect={d} onJudge={onJudge} />
          ))}
        </ul>
      )}
      {(maybe.length > 0 || take.unseen.length > 0 || aside.length > 0) && (
        <details className="text-sm">
          <summary className="cursor-pointer text-ink-muted hover:text-ink">
            {maybe.length > 0
              ? `${maybe.length} ${maybe.length > 1 ? "doutes" : "doute"} à regarder`
              : take.unseen.length > 0
                ? "Ce qui n’a pas été vérifié"
                : "Ce qui ne compte pas"}
          </summary>
          <ul className="mt-2 flex flex-col gap-1.5">
            {[...maybe, ...aside].map((d) => (
              <DefectRow key={d.id} defect={d} onJudge={onJudge} />
            ))}
            {take.unseen.map((why) => (
              <li key={why} data-testid="unseen" className="text-ink-muted">
                {why}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
