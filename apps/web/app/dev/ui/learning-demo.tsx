"use client";

import {
  ConfidenceSection,
  FacesSection,
  ReferencesSection,
  QualityTiles,
} from "@/components/learning/quality-screen";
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
  faces: { measured: false, needed: 200, every_days: 7, universes: [] },
  references: {
    stage: "waiting",
    decided: 7,
    needed: 20,
    trial: 50,
    learned: { right: 0, clips: 0 },
    rules: { right: 5, clips: 7 },
    ways: [{ label: null, share: { right: 5, clips: 7 } }],
  },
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
  faces: {
    measured: true,
    needed: 200,
    every_days: 7,
    universes: [
      {
        name: "Moon Laundromat",
        slug: "moon-laundromat",
        people: [
          { name: "Mira", figures: 400 },
          { name: "Gus", figures: 312 },
        ],
        lesson: {
          learned_at: "2026-12-21T03:18:00Z",
          figures: 540,
          mistakes_before: 0.11,
          mistakes_after: 0.03,
          active: true,
        },
      },
      {
        name: "Le Phare",
        slug: "le-phare",
        people: [
          { name: "Lila", figures: 96 },
          { name: "Nour", figures: 1 },
        ],
        lesson: null,
      },
    ],
  },
  references: {
    stage: "kept",
    decided: 84,
    needed: 20,
    trial: 50,
    learned: { right: 26, clips: 33 },
    rules: { right: 34, clips: 51 },
    ways: [
      { label: null, share: { right: 40, clips: 60 } },
      { label: "L’angle de la caméra d’abord", share: { right: 14, clips: 16 } },
      { label: "Moins d’images", share: { right: 2, clips: 4 } },
      { label: "Plus d’images des personnages", share: { right: 4, clips: 4 } },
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
        <FacesSection faces={FIRST.faces} id="first" />
        <ReferencesSection choice={FIRST.references} id="first" />
      </div>
      <div className="space-y-6">
        <QualityTiles learning={LEARNED} />
        <ConfidenceSection learning={LEARNED} now={NOW} id="learned" />
        <FacesSection faces={LEARNED.faces} id="learned" />
        <ReferencesSection choice={LEARNED.references} id="learned" />
      </div>
    </div>
  );
}
