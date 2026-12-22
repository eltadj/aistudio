/**
 * One sound at a time: whatever starts to play stops what was playing (L2-07). Comparing voices
 * means going from one to the next, never hearing two together.
 */
let stopCurrent: (() => void) | null = null;

/** Called when a sound starts. Returns what to call when it stops by itself. */
export function claimPlayback(stop: () => void): () => void {
  if (stopCurrent && stopCurrent !== stop) stopCurrent();
  stopCurrent = stop;
  return () => {
    if (stopCurrent === stop) stopCurrent = null;
  };
}
