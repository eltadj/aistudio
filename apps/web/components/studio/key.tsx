import type { ReactNode } from "react";

/** The key that does what a button does, shown in it. */
export function Key({ children }: { children: ReactNode }) {
  return (
    <kbd className="rounded border border-current/40 px-1 font-sans text-[0.6875rem] font-normal">
      {children}
    </kbd>
  );
}
