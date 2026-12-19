import type { ReactNode } from "react";

/** A space whose screen arrives with a later ticket: says what it will hold, and when. */
export function Placeholder({
  title,
  milestone,
  children,
}: {
  title: string;
  milestone: string;
  children?: ReactNode;
}) {
  return (
    <div className="space-y-2 p-8">
      <h1 className="text-2xl font-semibold">{title}</h1>
      {children && <div className="max-w-2xl text-sm text-ink-muted">{children}</div>}
      <p className="text-sm text-ink-muted">Cet écran arrive avec {milestone}.</p>
    </div>
  );
}
