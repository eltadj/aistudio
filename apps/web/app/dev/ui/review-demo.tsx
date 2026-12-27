"use client";
/**
 * S16 « À valider » in /dev/ui (M7-01): the tabs, one decision of each kind with the questions it
 * may ask, the queue under them, and an empty one. Frozen data; the keys are off.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Wrench } from "lucide-react";
import { useState } from "react";
import { CanonReview } from "@/components/review/canon-review";
import type { Walk } from "@/components/review/decision";
import { GateReview } from "@/components/review/gate-review";
import { ReviewEmpty, ReviewStrip, ReviewTabs } from "@/components/review/review-screen";
import { StopReview } from "@/components/review/stop-review";
import { TakeReview } from "@/components/review/take-review";
import { Key } from "@/components/studio/key";
import { Button } from "@/components/ui/button";
import { NO_CHANGE } from "@/lib/canon-diff";
import type { Asset } from "@/lib/lab";
import { type ReviewItem, type ReviewOf, reviewTab } from "@/lib/review";
import { NOW, RUNS } from "./autopilot-demo";
import { OPS } from "./canon-demo";
import { DRAWN, EPISODE, FINDINGS, HAND, NAMES, defect, srcOf, take } from "./production-demo";
import { ENTRY_DIFF, MIRA_DIFF, SCRIPT_DIFF, versionImages } from "./world-demo";

const noop = () => {};
const CLIENT = new QueryClient();
const SINCE = "2026-12-22T09:00:00Z";
const WALK: Walk = { keyboard: false, onNext: noop, onPrevious: null };
const BUSY = { busy: false, error: null };
const COMMON = { universe_id: "u", since: SINCE, thumbnail_asset_id: null };
const FILM: Asset = {
  ...DRAWN[0]!.image!,
  id: "still-1",
  kind: "video",
  mime: "video/mp4",
  duration_ms: 30000,
};

const CLIP: ReviewOf<"take"> = {
  ...COMMON,
  kind: "take",
  id: "take-demo",
  thumbnail_asset_id: "still-0",
  episode: { id: "ep-demo", number: 14, title: "La lettre tiède" },
  unit_key: "ep14.uA",
  aspect: "9:16",
  shots: DRAWN.map((s) => ({ key: s.key, description: s.shot.description, image: s.image! })),
  lines: [],
  take: take("needs_review", { checked: true, confidence: 0.4, defects: [defect(), HAND] }),
  number: 2,
  total: 2,
};
const gate = (over: Partial<ReviewOf<"gate">>): ReviewOf<"gate"> => ({
  ...COMMON,
  kind: "gate",
  id: "ep-demo",
  gate: "script",
  episode: {
    ...EPISODE,
    status: "script_review",
    waits: "script_gate",
    findings: FINDINGS,
    change_set_id: "changes",
  },
  film: null,
  ...over,
});
const STOPS = [RUNS[3]![1], RUNS[2]![1]].map((run): ReviewOf<"autopilot"> => ({
  ...COMMON,
  kind: "autopilot",
  id: run.id,
  run,
}));
const ENTRY = {
  ...COMMON,
  kind: "canon",
  id: "entry",
  thumbnail_asset_id: "still-2",
  change_set: { id: "entry", ops: OPS, author_kind: "agent", branch: "main" },
} as unknown as ReviewOf<"canon">;
const VERSION = {
  ...COMMON,
  kind: "canon",
  id: "version",
  change_set: { id: "version", ops: OPS.slice(1), author_kind: "agent", branch: "main" },
} as unknown as ReviewOf<"canon">;
const QUEUE: ReviewItem[] = [gate({}), ...STOPS, CLIP, ENTRY];

export function ReviewDemo() {
  const [current, setCurrent] = useState(CLIP.id);
  const clip = {
    item: CLIP,
    now: NOW,
    walk: WALK,
    srcOf,
    onKeep: noop,
    onRefuse: noop,
    ...BUSY,
  };
  const step = { names: NAMES, now: NOW, walk: WALK, srcOf, onApprove: noop, ...BUSY };
  return (
    <QueryClientProvider client={CLIENT}>
      <div className="flex flex-col gap-6">
        <ReviewTabs
          current={reviewTab("takes")}
          counts={{ gate: 1, autopilot: 2, publication: 0, take: 1, canon: 1, reference: 0 }}
          hrefOf={() => "/dev/ui"}
        />
        <TakeReview
          {...clip}
          position={{ at: 4, total: 5 }}
          onNote={noop}
          onJudge={noop}
          fix={
            <Button variant="outline">
              <Wrench aria-hidden="true" />
              Réparer <Key>F</Key>
            </Button>
          }
        />
        <ReviewStrip items={QUEUE} current={current} more srcOf={srcOf} onPick={setCurrent} />
        <TakeReview
          {...clip}
          item={{ ...CLIP, total: 1, number: 1, take: take("needs_review", { checked: true }) }}
          initial="refuse"
        />
        <GateReview
          {...step}
          item={gate({})}
          changes={SCRIPT_DIFF}
          estimate={{ estimated_usd: 0.12, blocking: null, requires_confirmation: false }}
        />
        <GateReview
          {...step}
          item={gate({ gate: "animatic", episode: EPISODE, film: FILM })}
          changes={NO_CHANGE}
          estimate={null}
        />
        <GateReview
          {...step}
          item={gate({
            gate: "final",
            episode: { ...EPISODE, status: "final_review", waits: "final_gate" },
            film: FILM,
          })}
          changes={NO_CHANGE}
          estimate={null}
          initial="confirm"
        />
        <div className="grid gap-6 xl:grid-cols-2">
          {STOPS.map((item) => (
            <StopReview
              key={item.id}
              item={item}
              universe="u"
              now={NOW}
              walk={WALK}
              onAnswer={noop}
              {...BUSY}
            />
          ))}
        </div>
        <CanonReview
          item={ENTRY}
          universe="u"
          images={["still-0", "still-1", "still-2"].map(srcOf)}
          diff={ENTRY_DIFF}
          now={NOW}
          walk={WALK}
          onApprove={noop}
          onRefuse={noop}
          {...BUSY}
        />
        <CanonReview
          item={VERSION}
          universe="u"
          images={[]}
          diff={MIRA_DIFF}
          changes={versionImages}
          now={NOW}
          walk={WALK}
          onApprove={noop}
          onRefuse={noop}
          {...BUSY}
        />
        <ReviewEmpty tab={reviewTab("all")} />
      </div>
    </QueryClientProvider>
  );
}
