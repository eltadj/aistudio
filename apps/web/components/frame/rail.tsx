"use client";

import {
  CircleCheck,
  CircleDollarSign,
  Clapperboard,
  FlaskConical,
  House,
  LayoutGrid,
  type LucideIcon,
  Orbit,
  PanelLeftClose,
  PanelLeftOpen,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { SPACES, type SpaceId, activeSpace, spaceHref } from "@/lib/spaces";
import { cn } from "@/lib/utils";
import { useFrame } from "./frame-provider";

const ICONS: Record<SpaceId, LucideIcon> = {
  home: House,
  lab: FlaskConical,
  library: LayoutGrid,
  world: Orbit,
  production: Clapperboard,
  inbox: CircleCheck,
  costs: CircleDollarSign,
};

/** Left rail: the seven spaces (docs/plan.md 17.3); `G` then the letter goes there too. */
export function Rail({ inboxCount = 0 }: { inboxCount?: number }) {
  const { frame, toggleRail, universe } = useFrame();
  const pathname = usePathname();
  const active = activeSpace(pathname);
  const collapsed = frame.railCollapsed;
  return (
    <nav
      aria-label="Navigation principale"
      data-collapsed={collapsed}
      className="flex min-h-0 flex-col border-r border-line bg-panel py-2"
    >
      <ul className="flex-1 space-y-0.5 px-2">
        {SPACES.map((space) => {
          const Icon = ICONS[space.id];
          const href = spaceHref(space, universe);
          const hint = `G puis ${space.key.toUpperCase()}`;
          const body = (
            <>
              <Icon aria-hidden="true" className="size-4 shrink-0" />
              <span className={cn("flex-1 truncate", collapsed && "sr-only")}>{space.label}</span>
              {space.id === "inbox" && inboxCount > 0 && (
                <span
                  className={cn(
                    "rounded-full bg-candidate-soft px-1.5 text-xs leading-5 text-candidate",
                    collapsed && "absolute top-0.5 right-0.5 px-1 text-[0.625rem] leading-4",
                  )}
                >
                  {inboxCount}
                  <span className="sr-only"> en attente</span>
                </span>
              )}
            </>
          );
          const item = cn(
            "relative flex h-9 items-center gap-2.5 rounded-chip px-2.5 text-sm",
            collapsed && "justify-center px-0",
          );
          return (
            <li key={space.id}>
              {href ? (
                <Link
                  href={href}
                  data-space={space.id}
                  aria-current={active === space.id ? "page" : undefined}
                  title={collapsed ? `${space.label} (${hint})` : hint}
                  className={cn(
                    item,
                    active === space.id
                      ? "bg-overlay font-medium text-ink"
                      : "text-ink-muted hover:bg-raised hover:text-ink",
                  )}
                >
                  {body}
                </Link>
              ) : (
                <span
                  aria-disabled="true"
                  data-space={space.id}
                  title="Choisissez d'abord un univers"
                  className={cn(item, "cursor-not-allowed text-ink-faint")}
                >
                  {body}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <div className={cn("px-2", collapsed && "flex justify-center")}>
        <button
          type="button"
          onClick={toggleRail}
          aria-expanded={!collapsed}
          aria-label={collapsed ? "Déplier la navigation" : "Replier la navigation"}
          className="flex h-8 items-center gap-2 rounded-chip px-2.5 text-xs text-ink-muted hover:bg-raised hover:text-ink"
        >
          {collapsed ? (
            <PanelLeftOpen aria-hidden="true" className="size-4" />
          ) : (
            <>
              <PanelLeftClose aria-hidden="true" className="size-4" />
              Replier
            </>
          )}
        </button>
      </div>
    </nav>
  );
}
