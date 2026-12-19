/**
 * State of the permanent frame (docs/plan.md 17.3): rail, Claude panel, jobs drawer. Kept in
 * a cookie so the server renders the frame as it was left (no flash, no hydration mismatch).
 */

export const FRAME_COOKIE = "studio.frame";
export const UNIVERSE_COOKIE = "studio.universe";

export const CLAUDE_WIDTH = { min: 288, max: 560, default: 352 } as const;

export interface FrameState {
  railCollapsed: boolean;
  claudeOpen: boolean;
  claudeWidth: number;
  drawerOpen: boolean;
}

export const DEFAULT_FRAME: FrameState = {
  railCollapsed: false,
  claudeOpen: true,
  claudeWidth: CLAUDE_WIDTH.default,
  drawerOpen: false,
};

export function clampClaudeWidth(width: number): number {
  if (!Number.isFinite(width)) return CLAUDE_WIDTH.default;
  return Math.round(Math.min(CLAUDE_WIDTH.max, Math.max(CLAUDE_WIDTH.min, width)));
}

/** Reads the cookie; anything missing or malformed falls back to the defaults. */
export function parseFrame(raw: string | undefined | null): FrameState {
  if (!raw) return DEFAULT_FRAME;
  let value: unknown;
  try {
    value = JSON.parse(decodeURIComponent(raw));
  } catch {
    return DEFAULT_FRAME;
  }
  if (!value || typeof value !== "object") return DEFAULT_FRAME;
  const v = value as Record<string, unknown>;
  const bool = (x: unknown, fallback: boolean) => (typeof x === "boolean" ? x : fallback);
  return {
    railCollapsed: bool(v.railCollapsed, DEFAULT_FRAME.railCollapsed),
    claudeOpen: bool(v.claudeOpen, DEFAULT_FRAME.claudeOpen),
    claudeWidth:
      typeof v.claudeWidth === "number" ? clampClaudeWidth(v.claudeWidth) : CLAUDE_WIDTH.default,
    drawerOpen: bool(v.drawerOpen, DEFAULT_FRAME.drawerOpen),
  };
}

export function serializeFrame(state: FrameState): string {
  return encodeURIComponent(JSON.stringify(state));
}

/** A universe slug as the cookie may hold it (the URL wins when it names one). */
export function parseUniverseCookie(raw: string | undefined | null): string | null {
  if (!raw) return null;
  const slug = decodeURIComponent(raw);
  return /^[a-z0-9][a-z0-9-]{0,62}$/.test(slug) ? slug : null;
}

/** How full a daily cap is: neutral, amber from 80 %, red once nothing is left. */
export function capLevel(used: number, cap: number): "ok" | "warn" | "full" {
  if (cap <= 0 || used >= cap) return "full";
  return used / cap >= 0.8 ? "warn" : "ok";
}
