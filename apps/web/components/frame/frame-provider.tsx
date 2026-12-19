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
import { useUniverses } from "@/lib/queries";
import {
  FRAME_COOKIE,
  type FrameState,
  UNIVERSE_COOKIE,
  clampClaudeWidth,
  serializeFrame,
} from "@/lib/frame";

/** Mode of the context on screen (an exploration or an episode), when there is one. */
export interface ModeContext {
  kind: "exploration" | "episode";
  name: string;
  mode: "director" | "copilot" | "autopilot";
  onChange: (mode: ModeContext["mode"]) => void;
}

interface FrameContextValue {
  frame: FrameState;
  toggleRail: () => void;
  toggleClaude: () => void;
  toggleDrawer: () => void;
  setClaudeWidth: (width: number) => void;
  /** Universe of the universe spaces: the URL's, else the last one visited. */
  universe: string | null;
  chooseUniverse: (slug: string) => void;
  paletteOpen: boolean;
  setPaletteOpen: (open: boolean | ((open: boolean) => boolean)) => void;
  modeContext: ModeContext | null;
  /** Jobs of the drawer; fed by the event stream (U1-05). */
  jobs: JobView[];
}

const FrameContext = createContext<FrameContextValue | null>(null);

const YEAR = 60 * 60 * 24 * 365;

function writeCookie(name: string, value: string) {
  document.cookie = `${name}=${value}; path=/; max-age=${YEAR}; samesite=lax`;
}

/**
 * State of the permanent frame (docs/plan.md 17.3). The server reads the same cookies, so a
 * reload renders the rail, the Claude panel and the jobs drawer as they were left.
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
  const params = useParams<{ universe?: string }>();
  const fromUrl = typeof params.universe === "string" ? decodeURIComponent(params.universe) : null;
  // Before any visit, the rail leads to the first universe.
  const first = useUniverses().data?.[0]?.slug ?? null;
  const universe = fromUrl ?? lastUniverse ?? first;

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
      toggleRail: () => update((f) => ({ railCollapsed: !f.railCollapsed })),
      toggleClaude: () => update((f) => ({ claudeOpen: !f.claudeOpen })),
      toggleDrawer: () => update((f) => ({ drawerOpen: !f.drawerOpen })),
      setClaudeWidth: (width) => update(() => ({ claudeWidth: clampClaudeWidth(width) })),
      universe,
      chooseUniverse,
      paletteOpen,
      setPaletteOpen,
      modeContext: null,
      jobs: [],
    }),
    [frame, update, universe, chooseUniverse, paletteOpen],
  );
  return <FrameContext.Provider value={value}>{children}</FrameContext.Provider>;
}

export function useFrame(): FrameContextValue {
  const value = useContext(FrameContext);
  if (!value) throw new Error("useFrame outside FrameProvider");
  return value;
}
