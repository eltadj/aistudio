"use client";

import { ConfidenceSection, QualityTiles } from "@/components/learning/quality-screen";
import type { Learning } from "@/lib/learning";

const NOW = Date.parse("2026-12-24T09:00:00Z");

const FIRST: Learning = {
  decisions: 7,
  needed: 30,
  calibration: null,
  first_pass: { right: 5, clips: 7 },
  first_pass_days: 90,
  audits: { right: 0, clips: 0 },
  audit_share: 0.1,
  accept_at: 0.85,
};

const LEARNED: Learning = {
  ...FIRST,
  decisions: 84,
  first_pass: { right: 51, clips: 73 },
  audits: { right: 8, clips: 9 },
  calibration: {
    learned_at: "2026-12-24T03:17:00Z",
    decisions: 84,
    error_before: 0.17,
    error_after: 0.05,
    active: true,
    before: [
      { said: 0.35, kept: 0.1, clips: 10 },
      { said: 0.55, kept: 0.28, clips: 14 },
      { said: 0.75, kept: 0.52, clips: 21 },
      { said: 0.9, kept: 0.79, clips: 24 },
      { said: 0.97, kept: 0.93, clips: 15 },
    ],
    after: [
      { said: 0.12, kept: 0.1, clips: 10 },
      { said: 0.3, kept: 0.28, clips: 14 },
      { said: 0.55, kept: 0.52, clips: 21 },
      { said: 0.84, kept: 0.84, clips: 39 },
    ],
  },
};

/** « Qualité » before the first lessons, then once the studio corrects itself (M9-05). */
export function LearningDemo() {
  return (
    <div className="max-w-5xl space-y-10">
      <div className="space-y-6">
        <QualityTiles learning={FIRST} />
        <ConfidenceSection learning={FIRST} now={NOW} id="first" />
      </div>
      <div className="space-y-6">
        <QualityTiles learning={LEARNED} />
        <ConfidenceSection learning={LEARNED} now={NOW} id="learned" />
      </div>
    </div>
  );
}
