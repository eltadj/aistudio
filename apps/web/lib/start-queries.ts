/** Hooks of S2 Start and S1 Home (ticket L2-10). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, browserApi, unwrap } from "./browser-api";
import { useAutopilotRuns } from "./autopilot-queries";
import { useInboxReferences } from "./capsule-queries";
import { key } from "./lab-queries";
import { type UniverseForm, nextSlug, universeBody, universeSlug } from "./start";

/** Tries the name's slug, then name-2, name-3… while the slug is taken (422 on `slug`). */
const SLUG_TRIES = 5;

function slugTaken(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 422) return false;
  const problem = error.problem as { field?: string; detail?: string } | null;
  return problem?.field === "slug" || /slug/i.test(problem?.detail ?? "");
}

export function useCreateUniverse() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (form: UniverseForm) => {
      let slug = universeSlug(form.name);
      for (let attempt = 1; ; attempt++) {
        try {
          return unwrap(
            await browserApi.POST("/api/v1/universes", {
              params: { header: key() },
              body: universeBody(form, slug),
            }),
          );
        } catch (error) {
          if (attempt >= SLUG_TRIES || !slugTaken(error)) throw error;
          slug = nextSlug(slug);
        }
      }
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["universes"] }),
  });
}

export function useImportDemo() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await browserApi.POST("/api/v1/universes/demo")),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["universes"] }),
  });
}

const RECENT = 12; // generations on the home page

/** The universe's latest generations, each with its outputs (the gallery feed). */
export function useRecentGenerations(universeId: string | null | undefined) {
  return useQuery({
    queryKey: ["generations", "recent", universeId],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/generations", {
          params: { query: { universe_id: universeId!, limit: RECENT } },
        }),
      ).items,
  });
}

/** Change sets of the universe waiting for a person's approval (canon entries). Those of an
 * episode's branch are decided with its script, on the episode (gate 1). */
export function usePendingChangeSets(universeId: string | null | undefined) {
  return useQuery({
    queryKey: ["change-sets", "awaiting", universeId],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/change-sets", {
          params: {
            query: { universe_id: universeId!, status: ["awaiting_approval"], limit: 50 },
          },
        }),
      ).items.filter((c) => c.branch === "main"),
  });
}

/** What waits for a person in a universe: references to approve, canon entries, and the
 * journeys the Autopilot stopped in (L2-09). */
export function useInboxCount(universeId: string | null): { count: number; more: boolean } {
  const references = useInboxReferences(universeId ?? undefined, Boolean(universeId));
  const changeSets = usePendingChangeSets(universeId);
  const stops = useAutopilotRuns(universeId, ["stopped"], Boolean(universeId));
  const page = references.data?.pages[0];
  return {
    count: (page?.items.length ?? 0) + (changeSets.data?.length ?? 0) + (stops.data?.length ?? 0),
    more: Boolean(page?.next_cursor),
  };
}
