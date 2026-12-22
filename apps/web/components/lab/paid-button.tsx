"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import { useState } from "react";
import { type Estimate, LaunchButton } from "./launch-button";

/**
 * A `LaunchButton` over its estimate query: the price first, and the amount confirmed when the
 * server asks for it (rule 12). `onLaunch` gets the amount agreed to, or null when none is asked.
 */
export function PaidButton({
  label,
  testId,
  estimate,
  blocked = null,
  pending,
  quiet = false,
  onLaunch,
}: {
  label: string;
  testId: string;
  estimate: Pick<UseQueryResult<Estimate>, "data" | "isFetching" | "isError" | "error">;
  /** Why it cannot start yet, or null. */
  blocked?: string | null;
  pending: boolean;
  quiet?: boolean;
  onLaunch: (usd: number | null) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <LaunchButton
      label={label}
      testId={testId}
      quiet={quiet}
      estimate={blocked ? undefined : estimate.data}
      estimating={!blocked && estimate.isFetching}
      disabledReason={blocked ?? (estimate.isError ? (estimate.error?.message ?? null) : null)}
      launching={pending}
      confirming={confirming}
      onRequest={() =>
        estimate.data?.requires_confirmation ? setConfirming(true) : onLaunch(null)
      }
      onConfirm={(usd) => {
        setConfirming(false);
        onLaunch(usd);
      }}
      onCancel={() => setConfirming(false)}
    />
  );
}
