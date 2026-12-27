"use client";

import { publicationNotice } from "@/lib/distribution";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useUniverses } from "@/lib/queries";
import {
  type JobUpdateData,
  STREAM_EVENTS,
  STREAM_URL,
  fetchJobs,
  gathered,
  invalidations,
  isHere,
  parseMessage,
  refetchChanged,
  reopenDelayMs,
  resyncKeys,
  stopNotice,
  toJobView,
} from "@/lib/stream";
import { toast } from "@/lib/toast";
import { useFrame } from "./frame-provider";

/**
 * One EventSource on every universe (docs/plan.md 17.13): the job notices of the one on screen
 * update the jobs drawer, and every notice invalidates the queries it concerns.
 *
 * Nothing is lost when the stream is cut (ST-02). The API ends each stream after a few
 * minutes and the browser reconnects; on every `ready` the drawer is read back from
 * `GET /jobs`, and after a reconnection the visible queries are refetched. When the browser
 * gives up (an error status, say while the API restarts), the stream is reopened after a
 * growing delay.
 */
export function LiveUpdates() {
  const { universe, applyJob, syncJobs, resetJobs, setStream } = useFrame();
  const universes = useUniverses();
  const queryClient = useQueryClient();
  const loaded = universes.isSuccess;
  const universeId = universes.data?.find((u) => u.slug === universe)?.id ?? null;

  useEffect(() => {
    if (!loaded) return;
    let source: EventSource | null = null;
    let reopen: ReturnType<typeof setTimeout> | null = null;
    let connections = 0;
    let failures = 0;
    let stopped = false;
    resetJobs();
    const refresh = gathered((queryKey) => refetchChanged(queryClient, queryKey));

    const resync = () => {
      void queryClient
        .fetchQuery({
          queryKey: ["jobs", universeId],
          queryFn: () => fetchJobs(universeId),
          staleTime: 0,
        })
        .then((jobs) => {
          if (!stopped) syncJobs(jobs);
        })
        .catch(() => undefined);
      if (connections > 1) refresh.add(resyncKeys(universeId));
    };

    const open = () => {
      const current = new EventSource(STREAM_URL);
      source = current;
      setStream("connecting");
      current.addEventListener("ready", () => {
        connections += 1;
        failures = 0;
        setStream("open");
        resync();
      });
      current.addEventListener("error", () => {
        if (current.readyState !== EventSource.CLOSED) {
          setStream("connecting");
          return;
        }
        // The browser does not retry after an error status: reopen it ourselves.
        setStream("closed");
        current.close();
        failures += 1;
        if (!stopped) reopen = setTimeout(open, reopenDelayMs(failures));
      });
      for (const type of STREAM_EVENTS) {
        current.addEventListener(type, (event) => {
          const message = parseMessage((event as MessageEvent<string>).data);
          if (!message) return;
          const here = isHere(message, universeId);
          if (here && (type === "generation.updated" || type === "job.progress")) {
            applyJob(toJobView(message.data as unknown as JobUpdateData));
          }
          if (here && type === "autopilot.stopped") {
            const notice = stopNotice(message);
            if (notice) toast(notice, "info");
          }
          if (type === "publication.updated") {
            const notice = publicationNotice(message.data);
            if (notice) toast(notice.text, notice.tone);
          }
          refresh.add(invalidations(type, message));
        });
      }
    };

    open();
    return () => {
      stopped = true;
      if (reopen) clearTimeout(reopen);
      refresh.stop();
      source?.close();
      setStream("closed");
    };
  }, [loaded, universeId, applyJob, syncJobs, resetJobs, setStream, queryClient]);

  return null;
}
