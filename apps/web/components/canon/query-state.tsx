"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

/** Loading and error states of a query, then its data. */
export function QueryState<T>({
  query,
  label,
  children,
}: {
  query: UseQueryResult<T>;
  label: string;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) {
    return <p className="text-sm text-neutral-500">Chargement des {label}…</p>;
  }
  if (query.isError) {
    return (
      <p role="alert" className="text-sm text-red-400">
        Impossible de charger les {label} : {query.error.message}
      </p>
    );
  }
  return <>{children(query.data)}</>;
}
