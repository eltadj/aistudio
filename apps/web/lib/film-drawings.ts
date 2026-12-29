/**
 * What the timeline draws of a file (TM-03): small images all along a clip, and how loud a sound
 * is. Made in the browser from the files the player reads, one after the other, once each.
 */
import { useEffect, useState } from "react";
import type { Piece } from "./film";
import type { FilmFiles } from "./film-player";
import { SAMPLE_RATE } from "./film-player";
import { peaks } from "./stretch";

/** Images a second, and their height in pixels. */
export const STILLS_PER_S = 2;
const HEIGHT = 96;
/** Images looked at to know the colours of a piece, and their size in pixels. */
const LOOKED_AT = 12;
const SMALL = 48;
/** Points a second of a drawn sound. */
export const WAVE_PER_S = 50;

/** Which of the `count` drawings of its clip a piece shows, a few of them all along. */
export function stillsOf(piece: Piece, fps: number, count: number): number[] {
  const at = (frame: number) => Math.min(Math.round((frame / fps) * STILLS_PER_S), count - 1);
  const from = at(piece.start);
  const seen = Math.max(at(piece.start + piece.frames * piece.speed) - from, 0) + 1;
  const wanted = Math.min(seen, LOOKED_AT);
  return Array.from({ length: wanted }, (_, n) => from + Math.floor((n * seen) / wanted));
}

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

  /** A few images of a piece as its file has them, small: red, green, blue and alpha. */
  async pixels(piece: Piece, fps: number): Promise<Uint8ClampedArray[]> {
    if (!piece.asset_id || piece.kind === "colour") return [];
    let seen = [""];
    if (piece.kind === "image") seen = [await this.files.url(piece.asset_id)];
    else {
      const stills = await this.clip(piece.asset_id);
      if (stills.length === 0) return [];
      seen = stillsOf(piece, fps, stills.length).map((n) => stills[n]!);
    }
    return Promise.all(
      seen.map(async (src) => {
        const image = new Image();
        image.src = src;
        await image.decode();
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = SMALL;
        const pen = canvas.getContext("2d", { willReadFrequently: true })!;
        pen.drawImage(image, 0, 0, SMALL, SMALL);
        return pen.getImageData(0, 0, SMALL, SMALL).data;
      }),
    );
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
