"use client";
import { useEffect, useState } from "react";

/** The time, refreshed every half minute: for « il y a 5 min » on a screen that stays open. */
export function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}
