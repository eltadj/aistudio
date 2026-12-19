/**
 * Live updates (docs/plan.md 17.13): the notices of `GET /api/v1/stream`, what each one
 * invalidates in TanStack Query, and how job notices become the jobs drawer's cards.
 */
import type { QueryKey } from "@tanstack/react-query";
import type { JobView } from "@/components/studio/job-progress";
import { assetContentUrl } from "./browser-api";
import type { JobStatus } from "./jobs";

export const STREAM_EVENTS = [
  "generation.updated",
  "output.added",
  "entity.updated",
  "job.progress",
  "autopilot.stopped",
] as const;
export type StreamEventType = (typeof STREAM_EVENTS)[number];

/** `data` of an SSE message (studio_core.realtime.sse_message). */
export interface StreamMessage {
  universe_id: string | null;
  data: Record<string, unknown>;
}

/** Mirrors studio_core.realtime.JobUpdate (decimals arrive as strings). */
export interface JobUpdateData {
  id: string;
  label: string;
  status: JobStatus;
  progress?: number | null;
  done?: number | null;
  total?: number | null;
  estimate_usd?: string | null;
  settled_usd?: string | null;
  reason?: string | null;
  thumbnail_asset_id?: string | null;
}

/** Jobs kept in the drawer, newest first. */
export const MAX_JOBS = 50;

export function streamUrl(universeId: string | null): string {
  return universeId
    ? `/api/v1/stream?universe_id=${encodeURIComponent(universeId)}`
    : "/api/v1/stream";
}

export function parseMessage(raw: string): StreamMessage | null {
  try {
    const value = JSON.parse(raw) as unknown;
    if (typeof value !== "object" || value === null || !("data" in value)) return null;
    return value as StreamMessage;
  } catch {
    return null;
  }
}

function money(value: string | null | undefined): number | null {
  if (value === null || value === undefined) return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function toJobView(update: JobUpdateData): JobView {
  return {
    id: update.id,
    label: update.label,
    status: update.status,
    progress: update.progress ?? null,
    done: update.done ?? null,
    total: update.total ?? null,
    estimateUsd: money(update.estimate_usd),
    settledUsd: money(update.settled_usd),
    reason: update.reason ?? null,
    thumbnailUrl: update.thumbnail_asset_id ? assetContentUrl(update.thumbnail_asset_id) : null,
  };
}

/** Replace the job in place when known, else put it first; keep the newest `max`. */
export function upsertJob(jobs: readonly JobView[], job: JobView, max = MAX_JOBS): JobView[] {
  const at = jobs.findIndex((j) => j.id === job.id);
  if (at >= 0) return jobs.map((j, i) => (i === at ? job : j));
  return [job, ...jobs].slice(0, max);
}

const TERMINAL = new Set<JobStatus>(["completed", "failed", "cancelled", "budget_blocked"]);

function text(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

/** Query keys to refetch after a notice: what it says has changed. */
export function invalidations(type: StreamEventType, message: StreamMessage): QueryKey[] {
  const entityId = text(message.data.entity_id);
  switch (type) {
    case "entity.updated":
      // A rename shows in every pill: mentions are read by id, under ["mentions"].
      return [
        ...(message.universe_id ? [["universes", message.universe_id, "entities"]] : []),
        ...(entityId ? [["entities", entityId]] : []),
        ["mentions"],
      ];
    case "output.added":
      // A new reference changes the entity's card in the library too.
      return entityId
        ? [
            ["entities", entityId, "capsule"],
            ...(message.universe_id ? [["universes", message.universe_id, "entities"]] : []),
          ]
        : [["generations"]];
    case "generation.updated": {
      // The gallery card follows every status. Spending changes when a launch reserves
      // (queued) and when a job settles or stops, which also moves the exploration's count,
      // cost and cover.
      const status = message.data.status as JobStatus | undefined;
      if (!status) return [];
      if (TERMINAL.has(status)) return [["budget"], ["generations"], ["explorations"]];
      return status === "queued" ? [["budget"], ["generations"]] : [["generations"]];
    }
    case "autopilot.stopped":
      return [["explorations"], ["budget"]];
    case "job.progress":
      return [];
  }
}
