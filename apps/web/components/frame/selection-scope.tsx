"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";
import { useSelection } from "@/components/selection-provider";
import { useUniverses } from "@/lib/queries";
import { workspaceOf } from "@/lib/selection";
import { activeSpace } from "@/lib/spaces";
import { useFrame } from "./frame-provider";

/** Keeps the selection's workspace and universe in step with the space on screen. */
export function SelectionScope() {
  const { universe } = useFrame();
  const pathname = usePathname();
  const universeId = useUniverses().data?.find((u) => u.slug === universe)?.id ?? null;
  const workspace = workspaceOf(activeSpace(pathname));
  const setScope = useSelection((s) => s.setScope);
  useEffect(() => {
    setScope({ universeId, workspace });
  }, [universeId, workspace, setScope]);
  return null;
}
