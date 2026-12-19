"use client";

import type { ReactNode } from "react";
import type { FrameState } from "@/lib/frame";
import { ClaudePanel } from "./claude-panel";
import { CommandPalette } from "./command-palette";
import { FrameProvider, useFrame } from "./frame-provider";
import { JobsDrawer } from "./jobs-drawer";
import { Rail } from "./rail";
import { Shortcuts } from "./shortcuts";
import { TopBar } from "./top-bar";

/** The permanent frame (docs/plan.md 17.3) around every console page. */
export function Shell({
  email,
  logout,
  initialFrame,
  initialUniverse,
  children,
}: {
  email: string;
  logout: () => Promise<void>;
  initialFrame: FrameState;
  initialUniverse: string | null;
  children: ReactNode;
}) {
  return (
    <FrameProvider initialFrame={initialFrame} initialUniverse={initialUniverse}>
      <Grid email={email} logout={logout}>
        {children}
      </Grid>
      <CommandPalette />
      <Shortcuts />
    </FrameProvider>
  );
}

function Grid({
  email,
  logout,
  children,
}: {
  email: string;
  logout: () => Promise<void>;
  children: ReactNode;
}) {
  const { frame } = useFrame();
  const rail = frame.railCollapsed ? "3.5rem" : "13rem";
  const claude = frame.claudeOpen ? `${frame.claudeWidth}px` : "3rem";
  return (
    <div
      data-testid="frame"
      className="grid h-screen grid-rows-[auto_minmax(0,1fr)_auto]"
      style={{ gridTemplateColumns: `${rail} minmax(0,1fr) ${claude}` }}
    >
      <TopBar email={email} logout={logout} />
      <Rail />
      <main id="main" className="min-h-0 overflow-y-auto">
        {children}
      </main>
      <ClaudePanel />
      <JobsDrawer />
    </div>
  );
}
