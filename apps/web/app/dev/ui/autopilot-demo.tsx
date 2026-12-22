"use client";

import { useState } from "react";
import { AutopilotCardBody } from "@/components/claude/autopilot-card";
import { ControlCard } from "@/components/frame/job-controls";
import { EnvelopeBox } from "@/components/lab/autopilot/envelope-box";
import { InboxStopsView } from "@/components/lab/autopilot/inbox-stops";
import { RunBar } from "@/components/lab/autopilot/run-bar";
import type { AutopilotEstimate, AutopilotRun, StopReason } from "@/lib/autopilot";

const noop = () => {};
const AT = "2026-12-22T10:00:00Z";
const NOW = Date.parse("2026-12-22T10:20:00Z");

const ESTIMATE: AutopilotEstimate = {
  steps: [
    { key: "profile", needed: false, actions: 0, usd: 0 },
    { key: "concepts", needed: true, actions: 2, usd: 0.34 },
    { key: "sheet", needed: true, actions: 6, usd: 0.41 },
    { key: "voices", needed: true, actions: 1, usd: 0.04 },
  ],
  usd: 0.79,
  suggested_budget_usd: 2,
  max_steps: 20,
  stop_at: 0.8,
};

type Step = AutopilotRun["steps"][number];
const step = (key: Step["key"], status: Step["status"], estimated: number, cost = 0): Step => ({
  key,
  status,
  estimated_usd: estimated,
  cost_usd: cost,
  actions: 0,
  note: "",
  generation_ids: [],
});

const RUN: AutopilotRun = {
  id: "demo-run",
  workflow_id: "lab-autopilot-demo",
  universe_id: "u",
  exploration_id: "x",
  exploration_title: "Arthur Penn",
  status: "running",
  envelope: { budget_usd: "2", max_steps: 20, steps: [], stop_on: ["doubt"] },
  steps: [
    step("profile", "done", 0.05, 0.04),
    step("concepts", "done", 0.34, 0.31),
    step("sheet", "running", 0.41, 0.14),
    step("voices", "planned", 0.04),
  ],
  stop: null,
  ready: false,
  instruction: "",
  actions: 6,
  budget: {
    scope: "envelope",
    cap_usd: 2,
    spent_usd: 0.49,
    reserved_usd: 0.07,
    remaining_usd: 1.44,
  },
  created_at: AT,
  updated_at: AT,
  ended_at: null,
};

const stopped = (
  reason: StopReason,
  title: string,
  detail: string,
  patch: Partial<AutopilotRun> = {},
): AutopilotRun => ({
  ...RUN,
  id: `demo-${reason}`,
  status: "stopped",
  stop: { reason, step: "sheet", title, detail, output_ids: [], at: AT },
  ...patch,
});

const RUNS: [string, AutopilotRun][] = [
  ["Au travail", RUN],
  ["En pause, avec une consigne", { ...RUN, status: "paused", instruction: "une casquette rouge" }],
  [
    "Arrêt : à valider",
    stopped(
      "references",
      "La planche est prête : à vous de valider les images.",
      "Validez celles qui sont justes, puis continuez.",
    ),
  ],
  [
    "Arrêt : enveloppe",
    stopped(
      "envelope",
      "L’enveloppe est presque utilisée.",
      "Augmentez-la pour continuer la planche, ou reprenez la main.",
      {
        envelope: { ...RUN.envelope, budget_usd: "0.6" },
        budget: { ...RUN.budget, cap_usd: 0.6, reserved_usd: 0 },
      },
    ),
  ],
  [
    "Arrêt : refus du modèle",
    stopped(
      "content_policy",
      "Le modèle a refusé une image de la planche.",
      "Changez la consigne, puis réessayez.",
    ),
  ],
  [
    "Tout est fait",
    stopped(
      "canon",
      "Tout ce qui peut se faire sans vous est fait.",
      "Vérifiez les références, choisissez la voix, puis faites entrer au canon.",
      {
        status: "completed",
        ready: true,
        steps: RUN.steps.map((s) => ({ ...s, status: "done", cost_usd: s.estimated_usd })),
      },
    ),
  ],
];

/** The Autopilot (docs/plan.md 17.10; L2-09): its envelope, its work, its stops. */
export function AutopilotDemo() {
  const [paused, setPaused] = useState(false);
  return (
    <div className="flex flex-col gap-6">
      <div className="overflow-hidden rounded-card border border-line">
        <EnvelopeBox
          estimate={ESTIMATE}
          error={null}
          described
          starting={false}
          onStart={noop}
          onLeave={noop}
        />
      </div>
      {RUNS.map(([label, run]) => (
        <div key={run.id + label} className="flex flex-col gap-1.5">
          <p className="text-xs text-ink-muted">{label}</p>
          <div className="overflow-hidden rounded-card border border-line">
            <RunBar
              run={run}
              view={4}
              pending={false}
              error={null}
              onStep={noop}
              onPause={noop}
              onAmend={noop}
              onContinue={noop}
              onTakeBack={noop}
            />
          </div>
        </div>
      ))}
      <div className="grid gap-4 lg:grid-cols-[18rem_18rem_minmax(0,1fr)]">
        <ControlCard
          title="Série : Vues, Expressions"
          detail="4 sur 12"
          paused={paused}
          pending={false}
          canAmend
          cancelLabel="Annuler ce qui n’est pas parti"
          onPause={setPaused}
          onAmend={noop}
          onCancel={noop}
        />
        <AutopilotCardBody run={RUNS[2]![1]} reason="references" />
      </div>
      <InboxStopsView
        runs={[RUNS[2]![1], { ...RUNS[2]![1], id: "demo-ready", ready: true }]}
        now={NOW}
        hrefOf={() => "/dev/ui"}
      />
    </div>
  );
}
