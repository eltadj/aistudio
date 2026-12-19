import { describe, expect, it } from "vitest";
import {
  AUDIO_RATIO,
  ZOOM,
  fitBox,
  formatBytes,
  formatDuration,
  frameAt,
  galleryColumns,
  mediaRatio,
  nextZoom,
  stepFrame,
} from "./media";

describe("media helpers", () => {
  it("draws media at their real ratio", () => {
    expect(mediaRatio({ kind: "image", width: 768, height: 1024 })).toBe(0.75);
    expect(mediaRatio({ kind: "video", width: 720, height: 1280 })).toBe(0.5625);
    expect(mediaRatio({ kind: "image", width: null, height: null })).toBe(1);
    expect(mediaRatio({ kind: "audio", width: null, height: null })).toBe(AUDIO_RATIO);
  });

  it("fits a box in a cell without cropping", () => {
    expect(fitBox(0.5625, 200, 200)).toEqual({ width: 112.5, height: 200 });
    expect(fitBox(16 / 9, 160, 160)).toEqual({ width: 160, height: 90 });
    expect(fitBox(1, 100, 50)).toEqual({ width: 50, height: 50 });
  });

  it("formats durations and sizes", () => {
    expect(formatDuration(4200)).toBe("0:04");
    expect(formatDuration(62_000)).toBe("1:02");
    expect(formatDuration(3_723_000)).toBe("1:02:03");
    expect(formatDuration(null)).toBe("—");
    expect(formatBytes(512)).toBe("512\u202fo");
    expect(formatBytes(1536)).toBe("1,5\u202fKo");
    expect(formatBytes(3 * 1024 * 1024)).toBe("3,0\u202fMo");
  });

  it("steps frame by frame to the middle of each frame", () => {
    expect(frameAt(0, 24)).toBe(0);
    expect(frameAt(1 / 24, 24)).toBe(1);
    expect(frameAt(0.99, 24)).toBe(23);
    // Frame start times as the container stores them, in whole milliseconds.
    expect(frameAt(0.083, 12)).toBe(1);
    expect(frameAt(0.041, 24)).toBe(1);
    expect(frameAt(0.016, 60)).toBe(1);
    expect(frameAt(0.033, 30)).toBe(1);
    expect(frameAt(0.082, 12)).toBe(0);
    // From frame 0, one step forward lands in the middle of frame 1.
    expect(stepFrame(0, 24, 1, 1)).toBeCloseTo(1.5 / 24);
    expect(frameAt(stepFrame(0, 24, 1, 1), 24)).toBe(1);
    expect(frameAt(stepFrame(1.5 / 24, 24, -1, 1), 24)).toBe(0);
    // Clamped to the first and last frames.
    expect(stepFrame(0, 24, -1, 1)).toBeCloseTo(0.5 / 24);
    expect(frameAt(stepFrame(0.98, 12, 5, 1), 12)).toBe(11);
  });

  it("zooms by steps between fit and the maximum", () => {
    expect(nextZoom(1, 1)).toBe(ZOOM.step);
    expect(nextZoom(ZOOM.step, -1)).toBe(1);
    expect(nextZoom(1, -1)).toBe(1);
    let zoom = 1;
    for (let i = 0; i < 20; i += 1) zoom = nextZoom(zoom, 1);
    expect(zoom).toBe(ZOOM.max);
  });

  it("fits as many columns as the width allows", () => {
    expect(galleryColumns(0, 160, 12)).toBe(1);
    expect(galleryColumns(100, 160, 12)).toBe(1);
    expect(galleryColumns(332, 160, 12)).toBe(2);
    expect(galleryColumns(1000, 160, 12)).toBe(5);
  });
});
