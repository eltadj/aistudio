import { describe, expect, it } from "vitest";
import {
  type ContinuityNote,
  type Look,
  answeredLabel,
  filmedAgain,
  imagesToRedo,
  intendedLabel,
  outfitChoices,
  outfitOf,
  plansLabel,
  redoOf,
  sheetSummary,
  sortNotes,
} from "./continuity";
import type { StoryboardShot } from "./episode";

const MIRA = { ir_version: "1" as const, entity_id: "mira", slug: "mira" };
const look = (over: Partial<Look> = {}): Look => ({
  ir_version: "1",
  look_id: "mira-work",
  entity: MIRA,
  name: "au travail",
  outfit: null,
  pictured: true,
  clothes: "robe bleue",
  shoes: "",
  hair: "",
  jewellery: "",
  ...over,
});
const note = (id: string, over: Partial<ContinuityNote> = {}, look_id: string | null = null) =>
  ({
    note: { note_id: id, topic: "clothes", shots: [], said: id, look_id },
    blocking: false,
    intended: false,
    ...over,
  }) as unknown as ContinuityNote;

describe("the shots a remark is about", () => {
  it("names them as one reads them", () => {
    const keys = (...n: number[]) => n.map((x) => `ep1.sh${String(x).padStart(2, "0")}`);
    expect(plansLabel([])).toBe("Tout l’épisode");
    expect(plansLabel(keys(4))).toBe("Plan 4");
    expect(plansLabel(keys(4, 3))).toBe("Plans 3 et 4");
    expect(plansLabel(keys(1, 2, 5))).toBe("Plans 1, 2 et 5");
    expect(plansLabel(keys(3, 4, 5, 6))).toBe("Plans 3 à 6");
  });
});

describe("the remarks", () => {
  it("puts first what stops the episode, last what was answered", () => {
    const given = [
      note("answered", { intended: true }),
      note("doubt"),
      note("stops", { blocking: true }),
    ];
    expect(sortNotes(given).map((n) => n.note.note_id)).toEqual(["stops", "doubt", "answered"]);
  });

  it("offers words alone for clothes nobody has an image of, not « c’est voulu »", () => {
    expect(intendedLabel(note("a"))).toBe("C’est voulu");
    expect(intendedLabel(note("a", {}, "mira-night"))).toBe("Dessiner d’après les mots");
    expect(answeredLabel(note("a", {}, "mira-night"))).toMatch(/les mots/);
  });
});

describe("the images to draw again", () => {
  const wrong = (id: string, redo: string | null, blocking = true) => {
    const n = note(id, { blocking });
    return { ...n, note: { ...n.note, redo } } as ContinuityNote;
  };

  it("counts each image once, and leaves out what was answered or is not theirs", () => {
    const notes = [
      wrong("shoes", "ep1.sh02"),
      wrong("dress", "ep1.sh02"),
      wrong("sofa", "ep1.sh04"),
      wrong("meant", "ep1.sh05", false),
      wrong("script", null),
    ];
    expect(imagesToRedo(notes)).toEqual(["ep1.sh02", "ep1.sh04"]);
  });

  it("finds the shot a remark is about, or nobody's when the script is wrong", () => {
    const shots = [{ key: "ep1.sh01" }, { key: "ep1.sh02" }] as StoryboardShot[];
    expect(redoOf(wrong("shoes", "ep1.sh02"), shots)).toBe(shots[1]);
    expect(redoOf(wrong("script", null), shots)).toBeNull();
  });

  it("films again the shot said to be wrong, else the last one a serious remark is about", () => {
    const about = (n: ContinuityNote, ...shots: string[]) =>
      ({ ...n, note: { ...n.note, shots } }) as ContinuityNote;
    expect(filmedAgain(about(wrong("room", "ep1.sh02"), "ep1.sh01", "ep1.sh03"))).toBe("ep1.sh02");
    expect(filmedAgain(about(wrong("room", null), "ep1.sh01", "ep1.sh03"))).toBe("ep1.sh03");
    expect(filmedAgain(about(wrong("sound", null, false), "ep1.sh01"))).toBeNull();
    expect(filmedAgain(wrong("light", null))).toBeNull();
  });
});

describe("what a look may be", () => {
  const people = [
    { entity_id: "mira", slug: "mira", name: "Mira", outfits: [{ slug: "party", name: "Fête" }] },
  ];

  it("is the usual clothes, an approved outfit, or words alone", () => {
    expect(outfitOf(look())).toBe("usual");
    expect(outfitOf(look({ pictured: false }))).toBe("missing");
    expect(outfitOf(look({ outfit: "party" }))).toBe("party");
    expect(outfitChoices(look(), people).map((c) => c.value)).toEqual([
      "usual",
      "party",
      "missing",
    ]);
  });

  it("keeps showing an outfit that is no longer offered", () => {
    expect(outfitChoices(look({ outfit: "old" }), people).at(-1)).toEqual({
      value: "old",
      label: "old",
    });
  });

  it("sums the sheet up", () => {
    expect(sheetSummary({ ir_version: "1", looks: [look(), look()], rooms: [], shots: [] })).toBe(
      "2 tenues, 0 lieu",
    );
  });
});
