/**
 * Live updates (docs/plan.md 17.13): the notices of `GET /api/v1/stream`, what each one
 * invalidates in TanStack Query, and how job notices become the jobs drawer's cards.
 */
import type { QueryClient, QueryKey } from "@tanstack/react-query";
import type { JobView } from "@/components/studio/job-progress";
import { assetContentUrl, browserApi, unwrap } from "./browser-api";
import { type JobStatus, jobIsActive } from "./jobs";

export const STREAM_EVENTS = [
  "generation.updated",
  "output.added",
  "entity.updated",
  "job.progress",
  "autopilot.stopped",
  "workflow.progress",
  "take.updated",
  "publication.updated",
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
  created_at?: string | null;
  workflow_id?: string | null;
  group?: string | null;
}

/** Jobs kept in the drawer, newest first. */
export const MAX_JOBS = 50;

/** One stream for every universe: « À valider », an episode or the costs show another one than
 * the frame's. */
export const STREAM_URL = "/api/v1/stream";

/** The drawer and the toasts are about the universe on screen. */
export function isHere(message: StreamMessage, universeId: string | null): boolean {
  return universeId === null || !message.universe_id || message.universe_id === universeId;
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
    createdAt: update.created_at ?? null,
    workflowId: update.workflow_id ?? null,
    group: update.group ?? null,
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
        ["review"],
      ];
    case "output.added":
      // A new reference changes the entity's card in the library too.
      return entityId
        ? [
            ["entities", entityId, "capsule"],
            ["review"],
            ...(message.universe_id ? [["universes", message.universe_id, "entities"]] : []),
          ]
        : [["generations"]];
    case "generation.updated": {
      // The gallery card follows every status. Spending changes when a launch reserves
      // (queued) and when a job settles or stops, which also moves the exploration's count,
      // cost and cover.
      const status = message.data.status as JobStatus | undefined;
      if (!status) return [];
      // An Autopilot run counts them on its envelope; an episode shows its images and voices.
      if (TERMINAL.has(status))
        return [["budget"], ["generations"], ["explorations"], ["autopilot"], ["episodes"]];
      return status === "queued" ? [["budget"], ["generations"]] : [["generations"]];
    }
    case "workflow.progress":
      // A step of the Autopilot, or an episode that moved (M5-03).
      return text(message.data.episode_id)
        ? [["episodes"], ["budget"], ["review"]]
        : [["autopilot"]];
    case "take.updated":
      return [["episodes"], ["review"]];
    case "publication.updated": {
      // A post moved, or what the studio knows of an account did (D-07).
      const episodeId = text(message.data.episode_id);
      return [
        episodeId ? ["episodes", "one", episodeId, "distribution"] : ["episodes"],
        ["review"],
        ["distribution"],
      ];
    }
    case "autopilot.stopped":
      // It may have stopped after Claude's own work: the profile, the chosen concept.
      return [["autopilot"], ["explorations"], ["entities"], ["chat"], ["budget"], ["review"]];
    case "job.progress":
      return [];
  }
}

/**
 * The drawer after `GET /jobs` (ST-02): the API's cards replace the ones it knows, except
 * that a job seen ending on the stream never goes back to running (the list may have been
 * read just before). Jobs the list does not have (newer, or not generations) stay first.
 */
export function mergeJobs(
  local: readonly JobView[],
  server: readonly JobView[],
  max = MAX_JOBS,
): JobView[] {
  const mine = new Map(local.map((j) => [j.id, j]));
  const known = new Set(server.map((j) => j.id));
  const merged = server.map((job) => {
    const seen = mine.get(job.id);
    return seen && !jobIsActive(seen.status) && jobIsActive(job.status) ? seen : job;
  });
  return [...local.filter((j) => !known.has(j.id)), ...merged].slice(0, max);
}

/** What a notice of the Autopilot says in a toast: whose journey, and why it stopped. */
export function stopNotice(message: StreamMessage): string | null {
  const title = text(message.data.title);
  if (!title) return null;
  const name = text(message.data.name);
  return name ? `${name} : ${title.charAt(0).toLowerCase()}${title.slice(1)}` : title;
}

/** The drawer's cards as the API has them: running jobs and recent ones, newest first. */
export async function fetchJobs(universeId: string | null): Promise<JobView[]> {
  const list = unwrap(
    await browserApi.GET("/api/v1/jobs", {
      params: { query: universeId ? { universe_id: universeId } : {} },
    }),
  );
  return list.map((job) => toJobView(job as unknown as JobUpdateData));
}

/** Refetched after a reconnection: whatever a notice missed during the gap may concern. */
export function resyncKeys(universeId: string | null): QueryKey[] {
  return [
    ["generations"],
    ["explorations"],
    ["autopilot"],
    ["episodes"],
    ["budget"],
    ["mentions"],
    ["review"],
    ...(universeId ? [["universes", universeId, "entities"]] : []),
  ];
}

const rereading = new WeakSet<object>();

/**
 * Reads again what an event changed, without ever dropping a read under way: under a stream of
 * notices each would cancel the one before, and nothing would arrive. Such a read may have left
 * before the change, and its answer would stay on screen, « en cours » for a generation that is
 * done: it is read once more after it lands.
 */
export function refetchChanged(queryClient: QueryClient, queryKey: QueryKey): void {
  const underWay = queryClient
    .getQueryCache()
    .findAll({ queryKey, fetchStatus: "fetching" })
    .filter((query) => !rereading.has(query));
  void queryClient.invalidateQueries({ queryKey }, { cancelRefetch: false });
  for (const query of underWay) {
    rereading.add(query);
    const again = () =>
      // After the answer is stored, not before.
      setTimeout(() => {
        rereading.delete(query);
        void queryClient.invalidateQueries({ queryKey: query.queryKey, exact: true });
      }, 0);
    query.promise?.then(again, again);
  }
}

/** A studio at work sends dozens of notices a second: the screen reads again this often. */
export const REFRESH_EVERY_MS = 500;

/**
 * The first notice is read at once, those that follow it together a little later: a page that is
 * being opened is never kept waiting by the ones that refresh behind it.
 */
export function gathered(
  read: (queryKey: QueryKey) => void,
  everyMs = REFRESH_EVERY_MS,
): { add: (keys: readonly QueryKey[]) => void; stop: () => void } {
  const waiting = new Map<string, QueryKey>();
  let timer: ReturnType<typeof setTimeout> | null = null;
  const flush = () => {
    timer = null;
    if (waiting.size === 0) return;
    const keys = [...waiting.values()];
    waiting.clear();
    timer = setTimeout(flush, everyMs);
    for (const key of keys) read(key);
  };
  return {
    add: (keys) => {
      for (const key of keys) waiting.set(JSON.stringify(key), key);
      if (timer === null) flush();
    },
    stop: () => {
      if (timer !== null) clearTimeout(timer);
      timer = null;
      waiting.clear();
    },
  };
}

/** Wait before reopening a stream the browser gave up on (an error status): 3 s, doubling,
 * at most 30 s. */
export function reopenDelayMs(failures: number): number {
  return Math.min(30_000, 3_000 * 2 ** Math.max(0, failures - 1));
}
