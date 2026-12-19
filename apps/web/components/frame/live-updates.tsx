"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useUniverses } from "@/lib/queries";
import {
  type JobUpdateData,
  STREAM_EVENTS,
  invalidations,
  parseMessage,
  streamUrl,
  toJobView,
} from "@/lib/stream";
import { useFrame } from "./frame-provider";

/**
 * One EventSource on the current universe (docs/plan.md 17.13): job notices update the jobs
 * drawer, and every notice invalidates the queries it concerns. The browser reconnects by
 * itself after an error; the stream's `ready` message marks it live again.
 */
export function LiveUpdates() {
  const { universe, applyJob, setStream } = useFrame();
  const universes = useUniverses();
  const queryClient = useQueryClient();
  const loaded = universes.isSuccess;
  const universeId = universes.data?.find((u) => u.slug === universe)?.id ?? null;

  useEffect(() => {
    if (!loaded) return;
    const source = new EventSource(streamUrl(universeId));
    setStream("connecting");
    source.addEventListener("ready", () => setStream("open"));
    source.addEventListener("error", () =>
      setStream(source.readyState === EventSource.CLOSED ? "closed" : "connecting"),
    );
    for (const type of STREAM_EVENTS) {
      source.addEventListener(type, (event) => {
        const message = parseMessage((event as MessageEvent<string>).data);
        if (!message) return;
        if (type === "generation.updated" || type === "job.progress") {
          applyJob(toJobView(message.data as unknown as JobUpdateData));
        }
        for (const queryKey of invalidations(type, message)) {
          void queryClient.invalidateQueries({ queryKey });
        }
      });
    }
    return () => {
      source.close();
      setStream("closed");
    };
  }, [loaded, universeId, applyJob, setStream, queryClient]);

  return null;
}
