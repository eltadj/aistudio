/**
 * Sounds read one after the other (L2-07): the lines of a dialogue, in order. The next one is
 * loaded while the current one plays, so the exchange has no hole.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { claimPlayback } from "./now-playing";

type Sound = Pick<
  HTMLAudioElement,
  "play" | "pause" | "currentTime" | "preload" | "src" | "onended" | "onerror"
>;

export class Sequence {
  private sounds: (Sound | null)[];
  private current: number | null = null;
  private release: (() => void) | null = null;

  constructor(
    private readonly sources: readonly string[],
    private readonly onChange: (index: number | null, error: string | null) => void,
    private readonly create: () => Sound = () => new Audio(),
  ) {
    this.sounds = sources.map(() => null);
  }

  private load(index: number): Sound | null {
    const src = this.sources[index];
    if (src === undefined) return null;
    const held = this.sounds[index];
    if (held) return held;
    const sound = this.create();
    sound.preload = "auto";
    sound.src = src;
    this.sounds[index] = sound;
    return sound;
  }

  /** Plays from a line to the last. */
  play(from = 0): void {
    this.silence();
    this.release = claimPlayback(this.stop);
    this.go(from);
  }

  private go(index: number): void {
    const sound = this.load(index);
    if (!sound) return this.stop();
    this.current = index;
    this.load(index + 1);
    sound.currentTime = 0;
    sound.onended = () => {
      if (this.current === index) this.go(index + 1);
    };
    const failed = () => {
      if (this.current === index) this.end("Une réplique ne se lit pas.");
    };
    sound.onerror = failed;
    this.onChange(index, null);
    // `play` is refused when the sound was stopped before it started: nothing to say then.
    sound.play().catch(failed);
  }

  private silence(): void {
    const index = this.current;
    this.current = null;
    if (index !== null) this.sounds[index]?.pause();
  }

  private end(error: string | null): void {
    this.silence();
    this.release?.();
    this.release = null;
    this.onChange(null, error);
  }

  readonly stop = (): void => {
    if (this.current !== null || this.release) this.end(null);
  };
}

/** The sequence of `sources` for a component: which one plays, start and stop. */
export function useSequence(sources: readonly string[]) {
  const [playing, setPlaying] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const held = useRef<Sequence | null>(null);
  const stop = useCallback(() => held.current?.stop(), []);
  const play = (from = 0) => {
    held.current?.stop();
    held.current = new Sequence(sources, (index, problem) => {
      setPlaying(index);
      setError(problem);
    });
    held.current.play(from);
  };
  useEffect(() => stop, [stop]);
  return { playing, error, play, stop };
}
