"use client";

import {
  type ComponentProps,
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";

interface Slot {
  /** Where the bar shows the step's own action; null until the bar is on screen. */
  node: HTMLElement | null;
  setNode: (node: HTMLElement | null) => void;
  /** The step fills the slot: the bar's own action steps back. Returns the release. */
  claim: () => () => void;
  claimed: boolean;
}

const SlotContext = createContext<Slot | null>(null);
/** True inside the bar: its buttons are the large ones. */
const InBar = createContext(false);

export function NextSlotProvider({ children }: { children: ReactNode }) {
  const [node, setNode] = useState<HTMLElement | null>(null);
  const [claims, setClaims] = useState(0);
  const claim = useCallback(() => {
    setClaims((n) => n + 1);
    return () => setClaims((n) => n - 1);
  }, []);
  const slot = useMemo(
    () => ({ node, setNode, claim, claimed: claims > 0 }),
    [node, claim, claims],
  );
  return <SlotContext.Provider value={slot}>{children}</SlotContext.Provider>;
}

export function useNextSlot(): Slot | null {
  return useContext(SlotContext);
}

/**
 * The action a step waits for (ST-23), shown in the bar at the foot of the journey rather than
 * inside the step: one main button per screen, always at the same place, with its price. The
 * step keeps the state and the handlers. Outside a journey (`/dev/ui`) it stays where it is.
 */
export function NextSlot({ when = true, children }: { when?: boolean; children: ReactNode }) {
  const slot = useNextSlot();
  const claim = slot?.claim;
  useEffect(() => (when ? claim?.() : undefined), [when, claim]);
  if (!slot || !when) return children;
  return slot.node
    ? createPortal(<InBar.Provider value={true}>{children}</InBar.Provider>, slot.node)
    : null;
}

/** A button that is large in the bar and normal elsewhere. */
export function NextButton(props: ComponentProps<typeof Button>) {
  return <Button {...props} size={useContext(InBar) ? "lg" : props.size} />;
}
