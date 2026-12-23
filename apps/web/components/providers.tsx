"use client";

import { MutationCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Toaster } from "@/components/ui/toaster";

/** Server data lives in TanStack Query; one client per browser session. */
export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => {
    const made: QueryClient = new QueryClient({
      defaultOptions: { queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false } },
      // Any change may leave a decision to take, or settle one (« À valider », M7-01).
      mutationCache: new MutationCache({
        onSuccess: () => void made.invalidateQueries({ queryKey: ["review"] }),
      }),
    });
    return made;
  });
  return (
    <QueryClientProvider client={client}>
      {children}
      <Toaster />
    </QueryClientProvider>
  );
}
