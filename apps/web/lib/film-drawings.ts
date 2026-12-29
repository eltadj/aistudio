/**
 * What the timeline draws of a file (TM-03): small images all along a clip, and how loud a sound
 * is. Made in the browser from the files the player reads, one after the other, once each.
 */
import { useEffect, useState } from "react";
import type { FilmFiles } from "./film-player";
import { SAMPLE_RATE } from "./film-player";
import { peaks } from "./stretch";

/** Images a second, and their height in pixels. */
export const STILLS_PER_S = 2;
const HEIGHT = 96;
/** Points a second of a drawn sound. */
export const WAVE_PER_S = 50;

export class FilmDrawings {
  private readonly stills = new Map<string, Promise<string[]>>();
  private readonly waves = new Map<string, Promise<number[]>>();
  private last: Promise<unknown> = Promise.resolve();

  constructor(private readonly files: FilmFiles) {}

  /** The n-th is at `n / STILLS_PER_S` seconds. */
  clip(assetId: string): Promise<string[]> {
    let found = this.stills.get(assetId);
    if (!found) {
      found = this.last.then(() => this.draw(assetId));
      this.last = found.catch(() => undefined);
      found.catch(() => this.stills.delete(assetId));
      this.stills.set(assetId, found);
    }
    return found;
  }

  private async draw(assetId: string): Promise<string[]> {
    const url = await this.files.url(assetId);
    const video = document.createElement("video");
    video.muted = true;
    video.preload = "auto";
    const reach = (event: "loadeddata" | "seeked", act: () => void) =>
      new Promise<void>((done, fail) => {
        video.addEventListener(event, () => done(), { once: true });
        video.addEventListener("error", () => fail(new Error("unreadable video")), { once: true });
        act();
      });
    try {
      await reach("loadeddata", () => (video.src = url));
      const canvas = document.createElement("canvas");
      canvas.height = HEIGHT;
      canvas.width = Math.max(Math.round((HEIGHT * video.videoWidth) / video.videoHeight), 1);
      const pen = canvas.getContext("2d")!;
      const images: string[] = [];
      for (let n = 0; n / STILLS_PER_S < video.duration; n++) {
        const at = Math.min(n / STILLS_PER_S + 0.02, Math.max(video.duration - 0.05, 0));
        await reach("seeked", () => (video.currentTime = at));
        pen.drawImage(video, 0, 0, canvas.width, canvas.height);
        images.push(canvas.toDataURL("image/jpeg", 0.7));
      }
      return images;
    } finally {
      video.removeAttribute("src");
    }
  }

  /** From 0 to 1, `WAVE_PER_S` a second; empty: no sound. */
  wave(assetId: string): Promise<number[]> {
    let found = this.waves.get(assetId);
    if (!found) {
      found = this.files.sound(assetId).then((sound) =>
        sound
          ? peaks(
              Array.from({ length: sound.numberOfChannels }, (_, n) => sound.getChannelData(n)),
              SAMPLE_RATE,
              WAVE_PER_S,
            )
          : [],
      );
      found.catch(() => this.waves.delete(assetId));
      this.waves.set(assetId, found);
    }
    return found;
  }
}

/** The drawing once it is made; null until then. */
export function useDrawing<T>(
  drawings: FilmDrawings | null,
  kind: "clip" | "wave",
  assetId: string | null | undefined,
): T | null {
  const [made, setMade] = useState<{ of: string; value: T } | null>(null);
  useEffect(() => {
    if (!drawings || !assetId) return;
    let here = true;
    drawings[kind](assetId).then(
      (value) => here && setMade({ of: assetId, value: value as T }),
      () => undefined,
    );
    return () => {
      here = false;
    };
  }, [drawings, kind, assetId]);
  return made && made.of === assetId ? made.value : null;
}
