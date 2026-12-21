"use client";

import type { ReactNode } from "react";
import { ApiMentionSource } from "@/components/prompt/mention-source";
import { SelectionProvider } from "@/components/selection-provider";
import type { FrameState } from "@/lib/frame";
import { useUniverses } from "@/lib/queries";
import { ClaudePanel } from "./claude-panel";
import { CommandPalette } from "./command-palette";
import { FrameProvider, useFrame } from "./frame-provider";
import { GlobalViewer } from "@/components/media/global-viewer";
import { JobsDrawer } from "./jobs-drawer";
import { LiveUpdates } from "./live-updates";
import { ReleaseNotice } from "./release-notice";
import { Rail } from "./rail";
import { SelectionScope } from "./selection-scope";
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
      <SelectionProvider>
        <Mentions>
          <Grid email={email} logout={logout}>
            {children}
          </Grid>
          <CommandPalette />
        </Mentions>
        <Shortcuts />
        <SelectionScope />
        <LiveUpdates />
      </SelectionProvider>
    </FrameProvider>
  );
}

/** Mentions of the frame's universe, for every prompt editor and the palette. */
function Mentions({ children }: { children: ReactNode }) {
  const { universeId } = useFrame();
  const universes = useUniverses();
  return (
    <ApiMentionSource universeId={universeId} pending={universes.isPending}>
      {children}
    </ApiMentionSource>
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
        <ReleaseNotice />
        {children}
      </main>
      <ClaudePanel />
      <JobsDrawer />
      <GlobalViewer />
    </div>
  );
}
