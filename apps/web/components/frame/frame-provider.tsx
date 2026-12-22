"use client";

import { useParams } from "next/navigation";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { JobView } from "@/components/studio/job-progress";
import type { MentionEntity } from "@/components/studio/mention-pill";
import type { StreamState } from "@/components/studio/stream-status";
import type { SubjectKind } from "@/lib/copilot";
import { useUniverses } from "@/lib/queries";
import { mergeJobs, upsertJob } from "@/lib/stream";
import {
  FRAME_COOKIE,
  type FrameState,
  UNIVERSE_COOKIE,
  clampClaudeWidth,
  clampStageWidth,
  serializeFrame,
} from "@/lib/frame";

/** Mode of the context on screen (an exploration or an episode), when there is one. */
export interface ModeContext {
  kind: "exploration" | "episode";
  /** Id of the exploration or the episode: Claude's conversation belongs to it. */
  id: string;
  name: string;
  /** What it is about, known to Claude without a mention (ST-22). */
  subject?: { name: string; kind: SubjectKind } | null;
  /** The step of a journey on screen (`railEntry(step).key`), for what to ask there (ST-23). */
  view?: string;
  mode: "director" | "copilot" | "autopilot";
  /** « Auto » conducts something here: a guided journey (L2-09). */
  conducts: boolean;
  onChange: (mode: ModeContext["mode"]) => void;
}

interface FrameContextValue {
  frame: FrameState;
  toggleClaude: () => void;
  toggleDrawer: () => void;
  setClaudeWidth: (width: number) => void;
  /** Share of the Lab the chosen image takes, in %. */
  setStageWidth: (width: number) => void;
  /** Universe of the universe spaces: the URL's, else the last one visited. */
  universe: string | null;
  /** Id of `universe`, once the universes are loaded. */
  universeId: string | null;
  chooseUniverse: (slug: string) => void;
  paletteOpen: boolean;
  setPaletteOpen: (open: boolean | ((open: boolean) => boolean)) => void;
  modeContext: ModeContext | null;
  /** Set by the screen that shows an exploration or an episode; null when it closes. */
  setModeContext: (context: ModeContext | null) => void;
  /** Jobs of the drawer, newest first; fed by the event stream and by `GET /jobs`. */
  jobs: JobView[];
  applyJob: (job: JobView) => void;
  /** Merge the API's cards in (on every stream connection, ST-02). */
  syncJobs: (server: JobView[]) => void;
  /** Empty the drawer (another universe). */
  resetJobs: () => void;
  /** State of the event stream: the drawer says when updates are live. */
  stream: StreamState;
  setStream: (state: StreamState) => void;
  /** An entity chosen in the palette, waiting to be mentioned in Claude's message box. */
  pendingMention: MentionEntity | null;
  mentionInClaude: (entity: MentionEntity) => void;
  clearPendingMention: () => void;
}

const FrameContext = createContext<FrameContextValue | null>(null);

const YEAR = 60 * 60 * 24 * 365;

function writeCookie(name: string, value: string) {
  document.cookie = `${name}=${value}; path=/; max-age=${YEAR}; samesite=lax`;
}

/**
 * State of the permanent frame (docs/plan.md 17.3). The server reads the same cookies, so a
 * reload renders the Claude panel and the activity drawer as they were left.
 */
export function FrameProvider({
  initialFrame,
  initialUniverse,
  children,
}: {
  initialFrame: FrameState;
  initialUniverse: string | null;
  children: ReactNode;
}) {
  const [frame, setFrame] = useState(initialFrame);
  const [lastUniverse, setLastUniverse] = useState(initialUniverse);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [jobs, setJobs] = useState<JobView[]>([]);
  const [stream, setStream] = useState<StreamState>("connecting");
  const [pendingMention, setPendingMention] = useState<MentionEntity | null>(null);
  const [modeContext, setModeContext] = useState<ModeContext | null>(null);
  const applyJob = useCallback((job: JobView) => setJobs((all) => upsertJob(all, job)), []);
  const syncJobs = useCallback((server: JobView[]) => setJobs((all) => mergeJobs(all, server)), []);
  const resetJobs = useCallback(() => setJobs([]), []);
  const params = useParams<{ universe?: string }>();
  const fromUrl = typeof params.universe === "string" ? decodeURIComponent(params.universe) : null;
  // Before any visit, the rail leads to the first universe.
  const universes = useUniverses().data;
  const first = universes?.[0]?.slug ?? null;
  const universe = fromUrl ?? lastUniverse ?? first;
  const universeId = universes?.find((u) => u.slug === universe)?.id ?? null;

  const update = useCallback((patch: (f: FrameState) => Partial<FrameState>) => {
    setFrame((current) => {
      const next = { ...current, ...patch(current) };
      writeCookie(FRAME_COOKIE, serializeFrame(next));
      return next;
    });
  }, []);

  const chooseUniverse = useCallback((slug: string) => {
    setLastUniverse(slug);
    writeCookie(UNIVERSE_COOKIE, encodeURIComponent(slug));
  }, []);

  // Visiting a universe makes it the one the rail links to.
  useEffect(() => {
    if (fromUrl) writeCookie(UNIVERSE_COOKIE, encodeURIComponent(fromUrl));
  }, [fromUrl]);

  const value = useMemo<FrameContextValue>(
    () => ({
      frame,
      toggleClaude: () => update((f) => ({ claudeOpen: !f.claudeOpen })),
      toggleDrawer: () => update((f) => ({ drawerOpen: !f.drawerOpen })),
      setClaudeWidth: (width) => update(() => ({ claudeWidth: clampClaudeWidth(width) })),
      setStageWidth: (width) => update(() => ({ stageWidth: clampStageWidth(width) })),
      universe,
      universeId,
      chooseUniverse,
      paletteOpen,
      setPaletteOpen,
      modeContext,
      setModeContext,
      jobs,
      applyJob,
      syncJobs,
      resetJobs,
      stream,
      setStream,
      pendingMention,
      mentionInClaude: (entity) => {
        setPendingMention(entity);
        update(() => ({ claudeOpen: true }));
      },
      clearPendingMention: () => setPendingMention(null),
    }),
    [
      frame,
      update,
      universe,
      universeId,
      chooseUniverse,
      paletteOpen,
      modeContext,
      jobs,
      applyJob,
      syncJobs,
      resetJobs,
      stream,
      pendingMention,
    ],
  );
  return <FrameContext.Provider value={value}>{children}</FrameContext.Provider>;
}

export function useFrame(): FrameContextValue {
  const value = useContext(FrameContext);
  if (!value) throw new Error("useFrame outside FrameProvider");
  return value;
}
