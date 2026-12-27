import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import {
  isHere,
  MAX_JOBS,
  STREAM_EVENTS,
  gathered,
  invalidations,
  mergeJobs,
  parseMessage,
  refetchChanged,
  reopenDelayMs,
  resyncKeys,
  toJobView,
  upsertJob,
} from "./stream";

const U = "11111111-1111-4111-8111-111111111111";

describe("a change that lands while its query is first read", () => {
  it("reads it again, so an answer older than the change does not stay", async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    let status = "running";
    let release = () => {};
    const queryFn = vi.fn(async () => {
      const seen = status;
      if (queryFn.mock.calls.length === 1) await new Promise<void>((r) => (release = r));
      return seen;
    });
    const observer = new QueryObserver(queryClient, { queryKey: ["generations", "g"], queryFn });
    const stop = observer.subscribe(() => undefined);
    await vi.waitFor(() => expect(queryFn).toHaveBeenCalledTimes(1));

    // Two notices during the first read: one more read is enough.
    status = "completed";
    refetchChanged(queryClient, ["generations"]);
    refetchChanged(queryClient, ["generations"]);
    release();
    await vi.waitFor(() => expect(observer.getCurrentResult().data).toBe("completed"));
    expect(queryFn).toHaveBeenCalledTimes(2);

    // Once there is data, a change is read at once, as before.
    status = "archived";
    refetchChanged(queryClient, ["generations"]);
    await vi.waitFor(() => expect(observer.getCurrentResult().data).toBe("archived"));
    expect(queryFn).toHaveBeenCalledTimes(3);
    stop();
  });
});

describe("a studio at work", () => {
  it("never drops a read under way, and reads once more after it", async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    let spent = 0;
    const waiting: (() => void)[] = [];
    const queryFn = vi.fn(async ({ signal }: { signal: AbortSignal }) => {
      const seen = spent;
      if (queryFn.mock.calls.length > 1) await new Promise<void>((r) => waiting.push(r));
      return { seen, aborted: signal.aborted };
    });
    const observer = new QueryObserver(queryClient, { queryKey: ["budget"], queryFn });
    const stop = observer.subscribe(() => undefined);
    await vi.waitFor(() => expect(observer.getCurrentResult().data?.seen).toBe(0));

    // Ten notices while the second read is on its way: it lands, then one more read.
    for (spent = 1; spent < 10; spent++) refetchChanged(queryClient, ["budget"]);
    expect(queryFn).toHaveBeenCalledTimes(2);
    waiting.shift()!();
    await vi.waitFor(() =>
      expect(observer.getCurrentResult().data).toEqual({ seen: 1, aborted: false }),
    );
    await vi.waitFor(() => expect(waiting).toHaveLength(1));
    waiting.shift()!();
    await vi.waitFor(() => expect(observer.getCurrentResult().data?.seen).toBe(10));
    expect(queryFn).toHaveBeenCalledTimes(3);
    stop();
  });

  it("reads the first notice at once and those that follow together", () => {
    vi.useFakeTimers();
    const read = vi.fn();
    const refresh = gathered(read, 500);
    for (let i = 0; i < 20; i++) refresh.add([["budget"], ["generations"]]);
    expect(read.mock.calls).toEqual([[["budget"]], [["generations"]]]);
    vi.advanceTimersByTime(500);
    expect(read).toHaveBeenCalledTimes(4);
    vi.advanceTimersByTime(5_000);
    expect(read).toHaveBeenCalledTimes(4);
    refresh.add([["episodes"]]);
    expect(read).toHaveBeenLastCalledWith(["episodes"]);
    refresh.add([["episodes"]]);
    refresh.stop();
    vi.advanceTimersByTime(5_000);
    expect(read).toHaveBeenCalledTimes(5);
    vi.useRealTimers();
  });
});

describe("live updates", () => {
  it("listens to the notices of docs/plan.md 16", () => {
    expect(STREAM_EVENTS).toEqual([
      "generation.updated",
      "output.added",
      "entity.updated",
      "job.progress",
      "autopilot.stopped",
      "workflow.progress",
      "take.updated",
      "publication.updated",
    ]);
  });

  it("keeps the drawer to the universe on screen", () => {
    const from = (universe_id: string | null) => ({ universe_id, data: {} });
    expect([U, null, "other"].map((id) => isHere(from(id), U))).toEqual([true, true, false]);
    expect(isHere(from("other"), null)).toBe(true);
  });

  it("reads the cards of an episode again when a post moves", () => {
    const moved = { universe_id: U, data: { episode_id: "e1", state: "sent" } };
    expect(invalidations("publication.updated", moved)).toEqual([
      ["episodes", "one", "e1", "distribution"],
      ["review"],
      ["distribution"],
    ]);
  });

  it("parses messages and ignores garbage", () => {
    expect(parseMessage(`{"universe_id":"${U}","data":{"a":1}}`)).toEqual({
      universe_id: U,
      data: { a: 1 },
    });
    expect(parseMessage("not json")).toBeNull();
    expect(parseMessage("42")).toBeNull();
  });

  it("turns a job notice into a drawer card", () => {
    const view = toJobView({
      id: "j1",
      label: "Concept",
      status: "completed",
      progress: 1,
      estimate_usd: "0.04",
      settled_usd: "0.035",
      thumbnail_asset_id: "a1",
      created_at: "2026-12-21T18:16:00Z",
    });
    expect(view).toMatchObject({
      id: "j1",
      status: "completed",
      progress: 1,
      estimateUsd: 0.04,
      settledUsd: 0.035,
      thumbnailUrl: "/api/v1/assets/a1/content",
      createdAt: "2026-12-21T18:16:00Z",
      reason: null,
    });
  });

  it("updates a known job in place and puts a new one first", () => {
    const a = toJobView({ id: "a", label: "A", status: "queued" });
    const b = toJobView({ id: "b", label: "B", status: "running", progress: 0.5 });
    let jobs = upsertJob([], a);
    jobs = upsertJob(jobs, b);
    expect(jobs.map((j) => j.id)).toEqual(["b", "a"]);
    jobs = upsertJob(jobs, { ...a, status: "completed" });
    expect(jobs.map((j) => `${j.id}:${j.status}`)).toEqual(["b:running", "a:completed"]);
    const many = Array.from({ length: MAX_JOBS + 5 }, (_, i) =>
      toJobView({ id: `j${i}`, label: "J", status: "queued" }),
    ).reduce((jobs, job) => upsertJob(jobs, job), [] as ReturnType<typeof upsertJob>);
    expect(many).toHaveLength(MAX_JOBS);
    expect(many[0]!.id).toBe(`j${MAX_JOBS + 4}`);
  });

  it("invalidates what each notice concerns", () => {
    expect(invalidations("entity.updated", { universe_id: U, data: { entity_id: "e1" } })).toEqual([
      ["universes", U, "entities"],
      ["entities", "e1"],
      ["mentions"],
      ["review"],
    ]);
    expect(invalidations("output.added", { universe_id: U, data: { entity_id: "e1" } })).toEqual([
      ["entities", "e1", "capsule"],
      ["review"],
      ["universes", U, "entities"],
    ]);
    expect(
      invalidations("output.added", { universe_id: U, data: { generation_id: "g1" } }),
    ).toEqual([["generations"]]);
    expect(
      invalidations("generation.updated", { universe_id: U, data: { status: "queued" } }),
    ).toEqual([["budget"], ["generations"]]);
    expect(
      invalidations("generation.updated", { universe_id: U, data: { status: "running" } }),
    ).toEqual([["generations"]]);
    expect(
      invalidations("generation.updated", { universe_id: U, data: { status: "completed" } }),
    ).toEqual([["budget"], ["generations"], ["explorations"], ["autopilot"], ["episodes"]]);
    expect(invalidations("take.updated", { universe_id: U, data: { status: "stored" } })).toEqual([
      ["episodes"],
      ["review"],
    ]);
    expect(
      invalidations("workflow.progress", { universe_id: U, data: { episode_id: "e" } }),
    ).toEqual([["episodes"], ["budget"], ["review"]]);
    expect(invalidations("generation.updated", { universe_id: U, data: {} })).toEqual([]);
    expect(invalidations("job.progress", { universe_id: U, data: {} })).toEqual([]);
  });

  it("merges the API's jobs without moving an ended job back to running (ST-02)", () => {
    const job = (id: string, status: "queued" | "running" | "completed" | "failed") =>
      toJobView({ id, label: id, status });
    // a ended on the stream after GET /jobs was read; b is a dev job the API does not know.
    const local = [job("b", "running"), job("a", "completed"), job("old", "running")];
    const server = [job("a", "running"), job("old", "failed"), job("c", "completed")];
    expect(mergeJobs(local, server).map((j) => `${j.id}:${j.status}`)).toEqual([
      "b:running",
      "a:completed",
      "old:failed",
      "c:completed",
    ]);
    expect(mergeJobs([], server)).toEqual(server);
    const many = Array.from({ length: MAX_JOBS + 3 }, (_, i) => job(`j${i}`, "completed"));
    expect(mergeJobs([], many)).toHaveLength(MAX_JOBS);
  });

  it("refetches what a reconnection may have missed, and backs off a closed stream", () => {
    expect(resyncKeys(U)).toEqual([
      ["generations"],
      ["explorations"],
      ["autopilot"],
      ["episodes"],
      ["budget"],
      ["mentions"],
      ["review"],
      ["universes", U, "entities"],
    ]);
    expect(resyncKeys(null)).toHaveLength(7);
    expect([1, 2, 3, 4, 5, 9].map(reopenDelayMs)).toEqual([3000, 6000, 12000, 24000, 30000, 30000]);
  });
});
