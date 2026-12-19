"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { useSelection } from "@/components/selection-provider";
import { type GoState, goStep, isModShortcut, isTypingTarget } from "@/lib/shortcuts";
import { spaceById, spaceHref } from "@/lib/spaces";
import { useFrame } from "./frame-provider";

/**
 * Global shortcuts (docs/plan.md 17.11): ⌘K palette, ⌘J Claude panel, `G` + letter, and
 * `Échap` to empty the selection when no dialog or field takes it first.
 */
export function Shortcuts() {
  const { setPaletteOpen, paletteOpen, toggleClaude, universe } = useFrame();
  const clearSelection = useSelection((s) => s.clear);
  const router = useRouter();
  const go = useRef<GoState>(null);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        // A dialog or a popover closing on this key marks it as handled (Radix).
        if (!event.defaultPrevented && !paletteOpen && !isTypingTarget(event.target)) {
          clearSelection();
        }
        return;
      }
      if (isModShortcut(event, "k")) {
        event.preventDefault();
        setPaletteOpen((open) => !open);
        return;
      }
      if (isModShortcut(event, "j")) {
        event.preventDefault();
        toggleClaude();
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
      if (paletteOpen || isTypingTarget(event.target)) return;
      const step = goStep(go.current, event.key, event.timeStamp);
      go.current = step.state;
      if (!step.target) return;
      const href = spaceHref(spaceById(step.target), universe);
      if (href) {
        event.preventDefault();
        router.push(href);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setPaletteOpen, paletteOpen, toggleClaude, universe, router, clearSelection]);

  return null;
}
