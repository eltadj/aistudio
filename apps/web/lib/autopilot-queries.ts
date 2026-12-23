/** Queries of the Autopilot and of what interrupts a job (docs/plan.md 12 and 17.10; L2-09). */
import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { AutopilotRun, Envelope } from "./autopilot";
import { browserApi, unwrap } from "./browser-api";
import type { JobView } from "@/components/studio/job-progress";
import type { components } from "@studio/ts-types/api";

const key = () => ({ "Idempotency-Key": crypto.randomUUID() });
const RUNS = ["autopilot"] as const;

type SignalBody = components["schemas"]["WorkflowSignalIn"];
/** `overrides` and `shots` only mean something to an episode. */
export type WorkflowSignal = Omit<SignalBody, "overrides" | "shots"> &
  Partial<Pick<SignalBody, "overrides" | "shots">>;

export function useAutopilot(explorationId: string, enabled = true) {
  return useQuery({
    queryKey: [...RUNS, "exploration", explorationId],
    enabled,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/explorations/{exploration_id}/autopilot", {
          params: { path: { exploration_id: explorationId } },
        }),
      ),
  });
}

/** One run, as a card of Claude's panel shows it. */
export function useAutopilotRun(runId: string) {
  return useQuery({
    queryKey: [...RUNS, "run", runId],
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/autopilot-runs/{run_id}", {
          params: { path: { run_id: runId } },
        }),
      ),
  });
}

/** Runs to follow (running, paused) or to handle (stopped), latest first. */
export function useAutopilotRuns(
  universeId: string | null,
  statuses: AutopilotRun["status"][],
  enabled = true,
) {
  return useQuery({
    queryKey: [...RUNS, "list", universeId, statuses],
    enabled,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/autopilot-runs", {
          params: { query: { universe_id: universeId, status: statuses } },
        }),
      ).items,
  });
}

export function useAutopilotEstimate(explorationId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["budget", "autopilot", explorationId],
    enabled,
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/explorations/{exploration_id}/autopilot/estimate", {
          params: { path: { exploration_id: explorationId } },
        }),
      ),
  });
}

function show(queryClient: QueryClient, run: AutopilotRun): void {
  queryClient.setQueryData([...RUNS, "exploration", run.exploration_id], run);
  queryClient.setQueryData([...RUNS, "run", run.id], run);
  void queryClient.invalidateQueries({ queryKey: [...RUNS, "list"] });
}

export function useStartAutopilot(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (envelope: Envelope) =>
      unwrap(
        await browserApi.POST("/api/v1/explorations/{exploration_id}/autopilot", {
          params: { path: { exploration_id: explorationId }, header: key() },
          body: envelope,
        }),
      ),
    onSuccess: (run) => {
      show(queryClient, run);
      void queryClient.invalidateQueries({ queryKey: ["explorations"] });
    },
  });
}

export function useContinueAutopilot() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      runId,
      ...body
    }: { runId: string } & components["schemas"]["AutopilotContinueIn"]) =>
      unwrap(
        await browserApi.POST("/api/v1/autopilot-runs/{run_id}/continue", {
          params: { path: { run_id: runId }, header: key() },
          body,
        }),
      ),
    onSuccess: (run) => show(queryClient, run),
  });
}

/** Pause, resume, amend, cancel or take back a workflow, by the id its job card carries. */
export function useWorkflowSignal() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ workflowId, ...body }: { workflowId: string } & WorkflowSignal) =>
      unwrap(
        await browserApi.POST("/api/v1/workflows/{workflow_id}/signal", {
          params: { path: { workflow_id: workflowId } },
          body: { overrides: [], shots: [], ...body },
        }),
      ),
    onSuccess: (state, { workflowId }) => {
      queryClient.setQueryData(["workflows", workflowId], state);
      void queryClient.invalidateQueries({ queryKey: [...RUNS] });
      void queryClient.invalidateQueries({ queryKey: ["explorations"] });
      void queryClient.invalidateQueries({ queryKey: ["generations"] });
    },
  });
}

/** Whether a set under way is paused: read once its card shows, again until it has started. */
export function useWorkflow(workflowId: string, enabled = true) {
  return useQuery({
    queryKey: ["workflows", workflowId],
    enabled,
    retry: false,
    refetchInterval: (query) => (query.state.data?.running ? false : 1000),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/workflows/{workflow_id}", {
          params: { path: { workflow_id: workflowId } },
        }),
      ),
  });
}

export function useCancelJob() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (job: JobView) =>
      unwrap(
        await browserApi.POST("/api/v1/generations/{generation_id}/cancel", {
          params: { path: { generation_id: job.id }, header: key() },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["generations"] });
      void queryClient.invalidateQueries({ queryKey: ["budget"] });
    },
  });
}
