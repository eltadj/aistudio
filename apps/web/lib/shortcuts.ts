/** Global keyboard shortcuts (docs/plan.md 17.11): `G` then a letter goes to a space. */
import { SPACES, type SpaceId } from "./spaces";

/** Time allowed between `G` and the letter. */
export const GO_TIMEOUT_MS = 1500;

/** When `G` was pressed, or null when no sequence is pending. */
export type GoState = number | null;

/**
 * One key of the `G` sequence. Returns the next state and, when the sequence completes,
 * the space to open. Any other key cancels a pending sequence.
 */
export function goStep(
  state: GoState,
  key: string,
  now: number,
): { state: GoState; target: SpaceId | null } {
  const k = key.toLowerCase();
  const pending = state !== null && now - state <= GO_TIMEOUT_MS;
  if (pending) {
    const space = SPACES.find((s) => s.key === k);
    if (space) return { state: null, target: space.id };
  }
  return { state: k === "g" ? now : null, target: null };
}

/** Modifier shortcut (`⌘` on macOS, `Ctrl` elsewhere) with this key. */
export function isModShortcut(
  event: Pick<KeyboardEvent, "key" | "metaKey" | "ctrlKey" | "altKey" | "shiftKey">,
  key: string,
): boolean {
  return (
    (event.metaKey || event.ctrlKey) &&
    !event.altKey &&
    !event.shiftKey &&
    event.key.toLowerCase() === key
  );
}

/** Keys typed into a field belong to the field, not to the global shortcuts. */
export function isTypingTarget(target: EventTarget | null): boolean {
  if (!target || typeof (target as Element).closest !== "function") return false;
  const el = target as HTMLElement;
  if (el.isContentEditable) return true;
  return (
    el.closest("input, textarea, select, [contenteditable=''], [contenteditable='true']") !== null
  );
}
