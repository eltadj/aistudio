"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

/** Size of an element, kept up to date. */
export function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, size] as const;
}

/** An icon of the viewer, named, with its key. */
export function IconButton({
  label,
  shortcut,
  onClick,
  disabled,
  pressed,
  children,
  ...rest
}: {
  label: string;
  shortcut?: string;
  onClick?: () => void;
  disabled?: boolean;
  pressed?: boolean;
  children: ReactNode;
  "data-testid"?: string;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-keyshortcuts={shortcut}
      aria-pressed={pressed}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className="flex size-8 shrink-0 items-center justify-center rounded-chip text-ink-muted hover:bg-raised hover:text-ink disabled:opacity-40 aria-pressed:bg-raised aria-pressed:text-ink [&_svg]:pointer-events-none"
      {...rest}
    >
      {children}
    </button>
  );
}

/** Space plays or pauses, « , » and « . » move by one image, wherever the focus is in the
 * viewer, except in a text and, for Space, on a button (it presses it). */
export function useVideoKeys(player: { toggle: () => void; step: (n: number) => void } | null) {
  const latest = useRef(player);
  useEffect(() => {
    latest.current = player;
  });
  const active = player !== null;
  useEffect(() => {
    if (!active) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.metaKey || event.ctrlKey || event.altKey || event.defaultPrevented) return;
      if (target?.closest?.("input, select, textarea, [contenteditable='true']")) return;
      if (event.key === " " && target?.closest?.("button, a, summary")) return;
      if (event.key === " ") latest.current?.toggle();
      else if (event.key === ",") latest.current?.step(-1);
      else if (event.key === ".") latest.current?.step(1);
      else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active]);
}
