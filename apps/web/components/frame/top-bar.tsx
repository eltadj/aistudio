"use client";

import { Command, LoaderCircle, Search } from "lucide-react";
import { jobIsActive } from "@/lib/jobs";
import { cn } from "@/lib/utils";
import { BudgetPill } from "./budget-pill";
import { useFrame } from "./frame-provider";
import { ModeSwitcher } from "./mode-switcher";
import { UniverseSwitcher } from "./universe-switcher";
import { UserMenu } from "./user-menu";

/** Top bar (docs/plan.md 17.3): universe, ⌘K, mode, budget, jobs, account. */
export function TopBar({ email, logout }: { email: string; logout: () => Promise<void> }) {
  const { setPaletteOpen, jobs, frame, toggleDrawer } = useFrame();
  const active = jobs.filter((j) => jobIsActive(j.status)).length;
  return (
    <header className="col-span-3 flex h-12 items-center gap-3 border-b border-line bg-panel px-3">
      <UniverseSwitcher />
      <button
        type="button"
        onClick={() => setPaletteOpen(true)}
        aria-keyshortcuts="Control+K Meta+K"
        data-testid="palette-trigger"
        className="flex h-8 max-w-md flex-1 items-center gap-2 rounded-chip border border-line bg-raised px-2.5 text-sm text-ink-muted hover:border-line-strong"
      >
        <Search aria-hidden="true" className="size-4" />
        <span className="flex-1 truncate text-left">Rechercher, aller à, @mentionner…</span>
        {/* ⌘ drawn as an icon: the embedded font has no glyph for it. */}
        <kbd
          aria-hidden="true"
          className="flex items-center rounded border border-line-strong px-1 font-sans text-xs"
        >
          <Command className="size-3" />K
        </kbd>
      </button>
      <div className="ml-auto flex items-center gap-2">
        <ModeSwitcher />
        <BudgetPill />
        <button
          type="button"
          onClick={toggleDrawer}
          aria-expanded={frame.drawerOpen}
          aria-controls="jobs-drawer"
          data-testid="jobs-indicator"
          className="flex h-8 items-center gap-1.5 rounded-chip px-2 text-xs text-ink-muted hover:bg-raised hover:text-ink"
        >
          <LoaderCircle
            aria-hidden="true"
            className={cn("size-4", active > 0 && "motion-safe:animate-spin")}
          />
          {active === 0 ? "Aucun job" : `${active} job${active > 1 ? "s" : ""}`}
        </button>
        <UserMenu email={email} logout={logout} />
      </div>
    </header>
  );
}
