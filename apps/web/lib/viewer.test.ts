import { afterEach, describe, expect, it } from "vitest";
import type { MediaItem } from "./media";
import { downloadUrl, useViewerStore } from "./viewer";

const item = (id: string): MediaItem => ({
  id,
  kind: "image",
  label: id,
  src: `/a/${id}`,
  thumbSrc: null,
  width: 1,
  height: 1,
  durationMs: null,
  fps: null,
  mime: null,
  bytes: null,
  sha256: null,
});

afterEach(() => useViewerStore.getState().close());

describe("viewer store", () => {
  it("opens on an item, clamped to the list", () => {
    useViewerStore.getState().open("a", [item("1"), item("2")], 5);
    expect(useViewerStore.getState().index).toBe(1);
    useViewerStore.getState().open("a", [], 0);
    expect(useViewerStore.getState().index).toBe(1); // an empty list opens nothing
  });

  it("only its owner refreshes it, and the item shown stays shown", () => {
    useViewerStore.getState().open("sheet", [item("1"), item("2"), item("3")], 1);
    useViewerStore.getState().refresh("other", [item("9")]);
    expect(useViewerStore.getState().items.map((i) => i.id)).toEqual(["1", "2", "3"]);
    useViewerStore.getState().refresh("sheet", [item("0"), item("1"), item("2")]);
    expect(useViewerStore.getState().index).toBe(2);
    // The item shown is gone (a cell regenerated): the same place is kept.
    useViewerStore.getState().refresh("sheet", [item("0"), item("1"), item("4")]);
    expect(useViewerStore.getState().index).toBe(2);
    useViewerStore.getState().refresh("sheet", []);
    expect(useViewerStore.getState().index).toBeNull();
  });

  it("asks the server for an attachment to download", () => {
    expect(downloadUrl("abc")).toBe("/api/v1/assets/abc/content?download=true");
  });
});
