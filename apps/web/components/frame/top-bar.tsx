"use client";

import { Activity, Command, LoaderCircle, Search } from "lucide-react";
import { ImageModelButton, VideoModelButton } from "@/components/lab/studio-model";
import { StreamStatus } from "@/components/studio/stream-status";
import { jobIsActive } from "@/lib/jobs";
import { cn } from "@/lib/utils";
import { BudgetPill } from "./budget-pill";
import { useFrame } from "./frame-provider";
import { UniverseSwitcher } from "./universe-switcher";
import { UserMenu } from "./user-menu";

/** Top bar (docs/plan.md 17.3, ST-21): universe, ⌘K, what is being made,
 * the model of the images, budget, account. */
export function TopBar({ email, logout }: { email: string; logout: () => Promise<void> }) {
  const { setPaletteOpen, jobs, frame, toggleDrawer, stream } = useFrame();
  const running = jobs.filter((j) => jobIsActive(j.status));
  const active = running.length;
  return (
    <header className="col-span-3 flex h-13 items-center gap-3 border-b border-line bg-panel px-3">
      <UniverseSwitcher />
      <button
        type="button"
        onClick={() => setPaletteOpen(true)}
        aria-keyshortcuts="Control+K Meta+K"
        data-testid="palette-trigger"
        className="flex h-9 max-w-80 flex-1 items-center gap-2 rounded-chip border border-line bg-canvas px-3 text-sm text-ink-muted hover:border-line-strong"
      >
        <Search aria-hidden="true" className="size-4" />
        <span className="flex-1 truncate text-left">Rechercher ou créer</span>
        {/* ⌘ drawn as an icon: the embedded font has no glyph for it. */}
        <kbd aria-hidden="true" className="flex items-center font-sans text-xs">
          <Command className="size-3" />K
        </kbd>
      </button>
      <div className="ml-auto flex min-w-0 items-center gap-2">
        {/* Said only when it matters: the pages no longer update by themselves. */}
        {stream === "closed" && <StreamStatus state={stream} />}
        <button
          type="button"
          onClick={toggleDrawer}
          aria-expanded={frame.drawerOpen}
          aria-controls="jobs-drawer"
          data-testid="jobs-indicator"
          data-active={active}
          className={cn(
            "flex h-9 shrink-0 items-center gap-2 rounded-chip px-3 text-xs hover:bg-raised hover:text-ink",
            active > 0 || frame.drawerOpen ? "bg-raised text-ink" : "text-ink-muted",
          )}
        >
          {active > 0 ? (
            <LoaderCircle aria-hidden="true" className="size-4 motion-safe:animate-spin" />
          ) : (
            <Activity aria-hidden="true" className="size-4" />
          )}
          {active > 0 ? (
            <span className="max-w-52 truncate">
              {active === 1 ? `1 en cours · ${running[0]!.label}` : `${active} en cours`}
            </span>
          ) : (
            "Activité"
          )}
        </button>
        {/* Every screen can change them: what makes the next image and the next video of the
            studio (ST-35, ST-51). */}
        <ImageModelButton look="bar" />
        <VideoModelButton look="bar" />
        <BudgetPill />
        <UserMenu email={email} logout={logout} />
      </div>
    </header>
  );
}
