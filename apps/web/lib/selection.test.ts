import { describe, expect, it } from "vitest";
import {
  type SelectedItem,
  clickIntent,
  createSelectionStore,
  mediaSelection,
  rangeBetween,
  contextItems,
  selectionSummary,
  toChatSelection,
  workspaceOf,
} from "./selection";

function item(id: string, kind: SelectedItem["kind"] = "reference"): SelectedItem {
  return { kind, id, label: id, thumbUrl: `/thumb/${id}`, ratio: 0.75 };
}

const grid = ["a", "b", "c", "d", "e"].map((id) => item(id));
const ids = (store: ReturnType<typeof createSelectionStore>) =>
  store.getState().items.map((i) => i.id);

describe("selection store", () => {
  it("starts empty", () => {
    const store = createSelectionStore();
    expect(store.getState().items).toEqual([]);
    expect(store.getState().anchorId).toBeNull();
  });

  it("a plain click keeps only the clicked item", () => {
    const store = createSelectionStore();
    store.getState().select(grid[0]!);
    store.getState().select(grid[2]!);
    expect(ids(store)).toEqual(["c"]);
    expect(store.getState().anchorId).toBe("c");
  });

  it("⌘ click adds, then removes, in picking order", () => {
    const store = createSelectionStore();
    const { toggle } = store.getState();
    toggle(grid[3]!);
    toggle(grid[1]!);
    expect(ids(store)).toEqual(["d", "b"]);
    toggle(grid[3]!);
    expect(ids(store)).toEqual(["b"]);
  });

  it("⇧ click selects the range from the anchor, both ways", () => {
    const store = createSelectionStore();
    store.getState().select(grid[1]!);
    store.getState().extend(grid[3]!, grid);
    expect(ids(store)).toEqual(["b", "c", "d"]);
    // The anchor stays: a second ⇧ click redraws the range from it.
    store.getState().extend(grid[0]!, grid);
    expect(ids(store)).toEqual(["a", "b"]);
    expect(store.getState().anchorId).toBe("b");
  });

  it("⇧ click without an anchor in the grid behaves like a click", () => {
    const store = createSelectionStore();
    store.getState().extend(grid[2]!, grid);
    expect(ids(store)).toEqual(["c"]);
    store.getState().select(item("elsewhere"));
    store.getState().extend(grid[4]!, grid);
    expect(ids(store)).toEqual(["e"]);
  });

  it("select all, then clear (Escape)", () => {
    const store = createSelectionStore();
    store.getState().selectAll(grid);
    expect(ids(store)).toEqual(["a", "b", "c", "d", "e"]);
    store.getState().setRegion({ box: [0.1, 0.1, 0.2, 0.2] });
    store.getState().clear();
    expect(store.getState().items).toEqual([]);
    expect(store.getState().region).toBeNull();
    expect(store.getState().anchorId).toBeNull();
  });

  it("a new pick drops the region drawn on the previous one", () => {
    const store = createSelectionStore();
    store.getState().select(grid[0]!);
    store.getState().setRegion({ box: [0, 0, 0.5, 0.5] });
    store.getState().toggle(grid[1]!);
    expect(store.getState().region).toBeNull();
  });

  it("changing universe empties the selection; changing workspace keeps it", () => {
    const store = createSelectionStore();
    store.getState().setScope({ universeId: "u1", workspace: "lab" });
    store.getState().toggle(grid[0]!);
    store.getState().setScope({ workspace: "production" });
    expect(ids(store)).toEqual(["a"]);
    store.getState().setScope({ universeId: "u1" });
    expect(ids(store)).toEqual(["a"]);
    store.getState().setScope({ universeId: "u2" });
    expect(store.getState().items).toEqual([]);
    expect(store.getState().universeId).toBe("u2");
    expect(store.getState().workspace).toBe("production");
  });

  it("two stores never share state", () => {
    const one = createSelectionStore();
    const two = createSelectionStore();
    one.getState().select(grid[0]!);
    expect(two.getState().items).toEqual([]);
  });
});

describe("selection helpers", () => {
  it("reads the click's modifiers", () => {
    expect(clickIntent({ shiftKey: false, metaKey: false, ctrlKey: false })).toBe("select");
    expect(clickIntent({ shiftKey: false, metaKey: true, ctrlKey: false })).toBe("toggle");
    expect(clickIntent({ shiftKey: false, metaKey: false, ctrlKey: true })).toBe("toggle");
    expect(clickIntent({ shiftKey: true, metaKey: true, ctrlKey: false })).toBe("extend");
  });

  it("ranges are inclusive and null outside the grid", () => {
    expect(rangeBetween(grid, "d", "b")?.map((i) => i.id)).toEqual(["b", "c", "d"]);
    expect(rangeBetween(grid, "c", "c")?.map((i) => i.id)).toEqual(["c"]);
    expect(rangeBetween(grid, "a", "zz")).toBeNull();
  });

  it("maps the space to the chat workspace", () => {
    expect(workspaceOf("lab")).toBe("lab");
    expect(workspaceOf("library")).toBe("lab");
    expect(workspaceOf("world")).toBe("world");
    expect(workspaceOf("production")).toBe("production");
    expect(workspaceOf("inbox")).toBeNull();
    expect(workspaceOf(null)).toBeNull();
  });

  it("builds the chat payload of docs/plan.md 17.13", () => {
    const store = createSelectionStore();
    store.getState().setScope({ universeId: "u1", workspace: "lab", explorationId: "x1" });
    store.getState().toggle(item("e1", "entity"));
    store.getState().toggle(item("o1", "output"));
    store.getState().toggle(item("r1", "reference"));
    store.getState().toggle(item("o2", "output"));
    expect(toChatSelection(store.getState())).toEqual({
      workspace: "lab",
      universeId: "u1",
      explorationId: "x1",
      episodeId: null,
      shotId: null,
      takeId: null,
      entityIds: ["e1"],
      outputIds: ["o1", "o2"],
      referenceIds: ["r1"],
      region: null,
    });
  });

  it("summarises the selection in French", () => {
    expect(selectionSummary([])).toBe("aucune sélection");
    expect(selectionSummary([{ ...item("a"), label: "Profil gauche" }])).toBe("Profil gauche");
    expect(selectionSummary([item("a"), item("b")])).toBe("2 références");
    expect(selectionSummary([item("o", "output"), item("e", "entity"), item("p", "output")])).toBe(
      "1 entité, 2 images",
    );
  });
});

describe("what Claude is shown (ST-22)", () => {
  const [a, b] = [item("a", "output"), item("b", "output")];
  it("is what is on screen until something is picked, then what is picked", () => {
    const store = createSelectionStore();
    store.getState().setFocus([a]);
    expect(contextItems(store.getState())).toEqual([a]);
    store.getState().select(b);
    expect(contextItems(store.getState())).toEqual([b]);
    store.getState().unpick();
    expect(contextItems(store.getState())).toEqual([a]);
  });
  it("is nothing once emptied, until the screen shows something else", () => {
    const store = createSelectionStore();
    store.getState().setFocus([a]);
    store.getState().clear();
    expect(contextItems(store.getState())).toEqual([]);
    store.getState().setFocus([b]);
    expect(contextItems(store.getState())).toEqual([b]);
  });
});

describe("media as a selected item", () => {
  const media = { id: "o1", label: "Image 1/4", width: 1280, height: 720 };
  it("an image is its own thumbnail, at its real ratio", () => {
    expect(
      mediaSelection("output", { ...media, kind: "image", src: "/img", thumbSrc: null }),
    ).toEqual({
      kind: "output",
      id: "o1",
      label: "Image 1/4",
      thumbUrl: "/img",
      ratio: 1280 / 720,
      media: "image",
    });
  });
  it("a video shows its poster; without one, no thumbnail", () => {
    const video = { ...media, kind: "video" as const, src: "/mp4" };
    expect(mediaSelection("output", { ...video, thumbSrc: "/poster" }).thumbUrl).toBe("/poster");
    expect(mediaSelection("output", { ...video, thumbSrc: null }).thumbUrl).toBeNull();
    expect(mediaSelection("output", { ...video, thumbSrc: null, width: null }).ratio).toBeNull();
  });
});
