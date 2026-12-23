import { describe, expect, it } from "vitest";
import {
  CLAUDE_WIDTH,
  DEFAULT_FRAME,
  STAGE_WIDTH,
  capLevel,
  clampClaudeWidth,
  parseFrame,
  parseUniverseCookie,
  serializeFrame,
} from "./frame";
import { GO_TIMEOUT_MS, goStep, isModShortcut } from "./shortcuts";
import {
  SPACES,
  activeSpace,
  spaceById,
  spaceHref,
  switchUniverseHref,
  universeFromPath,
} from "./spaces";

describe("spaces", () => {
  it("are the eight spaces of the rail, each with its own letter", () => {
    expect(SPACES.map((s) => s.label)).toEqual([
      "Accueil",
      "Creative Lab",
      "World Engine",
      "Bibliothèque",
      "Production",
      "À valider",
      "Qualité",
      "Coûts",
    ]);
    expect(new Set(SPACES.map((s) => s.key)).size).toBe(8);
    expect(SPACES.map((s) => s.key).join("")).toBe("alwbpvqc");
  });

  it("link universe spaces under /u/[universe]/ and global ones at the root", () => {
    expect(spaceHref(spaceById("lab"), "moon-laundromat")).toBe("/u/moon-laundromat/lab");
    expect(spaceHref(spaceById("library"), null)).toBeNull();
    expect(spaceHref(spaceById("inbox"), null)).toBe("/inbox");
    expect(spaceHref(spaceById("home"), "x")).toBe("/");
  });

  it("know which space a path belongs to", () => {
    expect(activeSpace("/")).toBe("home");
    expect(activeSpace("/u/moon/library/mira")).toBe("library");
    expect(activeSpace("/u/moon/world")).toBe("world");
    expect(activeSpace("/e/ep14/shot/sh04")).toBe("production");
    expect(activeSpace("/inbox")).toBe("inbox");
    expect(activeSpace("/costs")).toBe("costs");
    expect(activeSpace("/quality")).toBe("quality");
    expect(activeSpace("/welcome")).toBeNull();
    expect(activeSpace("/u/moon/unknown")).toBeNull();
    expect(universeFromPath("/u/moon-laundromat/lab")).toBe("moon-laundromat");
    expect(universeFromPath("/inbox")).toBeNull();
  });

  it("keep the space when switching universe", () => {
    expect(switchUniverseHref("/u/a/library/mira", "b")).toBe("/u/b/library");
    expect(switchUniverseHref("/u/a/lab", "b")).toBe("/u/b/lab");
    expect(switchUniverseHref("/inbox", "b")).toBe("/u/b/library");
    expect(switchUniverseHref("/", "b")).toBe("/");
  });
});

describe("G sequence", () => {
  it("goes to the space of the letter typed after G", () => {
    const g = goStep(null, "g", 1000);
    expect(g).toEqual({ state: 1000, target: null });
    expect(goStep(g.state, "b", 1500)).toEqual({ state: null, target: "library" });
    expect(goStep(g.state, "A", 1500)).toEqual({ state: null, target: "home" });
  });

  it("forgets G after the timeout or another key", () => {
    expect(goStep(1000, "l", 1000 + GO_TIMEOUT_MS + 1).target).toBeNull();
    expect(goStep(1000, "x", 1100)).toEqual({ state: null, target: null });
    expect(goStep(null, "l", 1000).target).toBeNull();
  });

  it("recognises ⌘ and Ctrl shortcuts alone", () => {
    const key = (k: string, mods: Partial<KeyboardEvent> = {}) => ({
      key: k,
      metaKey: false,
      ctrlKey: false,
      altKey: false,
      shiftKey: false,
      ...mods,
    });
    expect(isModShortcut(key("k", { metaKey: true }), "k")).toBe(true);
    expect(isModShortcut(key("K", { ctrlKey: true }), "k")).toBe(true);
    expect(isModShortcut(key("k"), "k")).toBe(false);
    expect(isModShortcut(key("k", { ctrlKey: true, shiftKey: true }), "k")).toBe(false);
  });
});

describe("frame cookie", () => {
  it("round-trips and clamps the Claude panel width", () => {
    const state = { claudeOpen: false, claudeWidth: 400, drawerOpen: true, stageWidth: 50 };
    expect(parseFrame(serializeFrame(state))).toEqual(state);
    expect(parseFrame(serializeFrame({ ...state, claudeWidth: 9999 })).claudeWidth).toBe(
      CLAUDE_WIDTH.max,
    );
    expect(clampClaudeWidth(10)).toBe(CLAUDE_WIDTH.min);
    expect(parseFrame(serializeFrame({ ...state, stageWidth: 5 })).stageWidth).toBe(
      STAGE_WIDTH.min,
    );
  });

  it("falls back to the defaults on anything malformed", () => {
    expect(parseFrame(undefined)).toEqual(DEFAULT_FRAME);
    expect(parseFrame("not json")).toEqual(DEFAULT_FRAME);
    expect(parseFrame(encodeURIComponent('{"claudeOpen":"yes"}'))).toEqual(DEFAULT_FRAME);
  });

  it("accepts only slug-shaped universes", () => {
    expect(parseUniverseCookie("moon-laundromat")).toBe("moon-laundromat");
    expect(parseUniverseCookie("../etc")).toBeNull();
    expect(parseUniverseCookie("")).toBeNull();
  });
});

describe("capLevel", () => {
  it("turns amber from 80 % and red when nothing is left", () => {
    expect(capLevel(4.2, 30)).toBe("ok");
    expect(capLevel(24, 30)).toBe("warn");
    expect(capLevel(30, 30)).toBe("full");
    expect(capLevel(0, 0)).toBe("full");
  });
});
