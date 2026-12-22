import { describe, expect, it } from "vitest";
import {
  loglineOf,
  EMPTY_FORM,
  formErrors,
  greeting,
  nextSlug,
  styleMedia,
  universeBody,
  universeSlug,
  universeStyle,
} from "./start";

describe("universeSlug", () => {
  it("keeps letters and digits, drops accents, joins words with dashes", () => {
    expect(universeSlug("La Laverie de la Lune")).toBe("la-laverie-de-la-lune");
    expect(universeSlug("  Été 1987 : l’île ! ")).toBe("ete-1987-l-ile");
    expect(universeSlug("Moon Laundromat")).toBe("moon-laundromat");
  });

  it("always gives a slug the API accepts", () => {
    for (const name of ["", "!!!", "日本", "-x-", "a".repeat(200)]) {
      const slug = universeSlug(name);
      expect(slug).toMatch(/^[a-z0-9][a-z0-9-]*$/);
      expect(slug.length).toBeLessThanOrEqual(60);
      expect(slug.endsWith("-")).toBe(false);
    }
    expect(universeSlug("日本")).toBe("univers");
  });
});

describe("nextSlug", () => {
  it("numbers a taken slug from 2", () => {
    expect(nextSlug("moon")).toBe("moon-2");
    expect(nextSlug("moon-2")).toBe("moon-3");
    expect(nextSlug("apollo-11")).toBe("apollo-12");
    expect(nextSlug("ep-1")).toBe("ep-1-2");
  });
});

describe("the universe form", () => {
  it("asks for a name and a reasonable episode length", () => {
    expect(formErrors(EMPTY_FORM).name).toBeTruthy();
    expect(formErrors({ ...EMPTY_FORM, name: "Lune" })).toEqual({});
    expect(formErrors({ ...EMPTY_FORM, name: "Lune", episodeSeconds: 5 }).episodeSeconds).toBe(
      "Entre 10 et 600 secondes.",
    );
    expect(formErrors({ ...EMPTY_FORM, name: "Lune", episodeSeconds: 12.5 }).episodeSeconds).toBe(
      "Entre 10 et 600 secondes.",
    );
  });

  it("puts the format, the length, the art direction and the style images in the style", () => {
    const image = { asset_id: "a1", sha256: "f".repeat(64), width: 832, height: 1216 };
    expect(universeStyle({ ...EMPTY_FORM, name: "Lune" })).toEqual({
      format: "9:16",
      episode_s: 45,
    });
    expect(
      universeStyle({
        ...EMPTY_FORM,
        format: "16:9",
        episodeSeconds: 90,
        artDirection: "  gouache, néons verts  ",
        styleImages: [image],
      }),
    ).toEqual({
      format: "16:9",
      episode_s: 90,
      guide: "gouache, néons verts",
      anchors: [image],
    });
  });

  it("shows the style images of a universe again, at their frame when it is known", () => {
    const image = { asset_id: "a1", sha256: "f".repeat(64), width: 832, height: 1216 };
    const style = universeStyle({ ...EMPTY_FORM, styleImages: [image] });
    expect(styleMedia(style, (id) => `/m/${id}`)).toMatchObject([
      { id: "a1", src: "/m/a1", label: "Image de style 1", width: 832, height: 1216 },
    ]);
    // A universe made before ST-24 kept no size.
    const old = { anchors: [{ asset_id: "a1", sha256: image.sha256 }] };
    expect(styleMedia(old, String)).toMatchObject([{ id: "a1", width: null, height: null }]);
    expect(styleMedia({ format: "9:16" }, String)).toEqual([]);
  });

  it("sends the slug, the trimmed name and the logline as the bible's first line", () => {
    expect(
      universeBody({ ...EMPTY_FORM, name: " La Lune ", logline: "Une laverie la nuit." }),
    ).toEqual({
      slug: "la-lune",
      name: "La Lune",
      bible_md: "Une laverie la nuit.\n",
      style: { format: "9:16", episode_s: 45 },
    });
    expect(universeBody({ ...EMPTY_FORM, name: "Lune" }, "lune-2").slug).toBe("lune-2");
  });
});

describe("loglineOf", () => {
  it("is the logline the form wrote", () => {
    expect(loglineOf("Une laverie la nuit.\n")).toBe("Une laverie la nuit.");
    expect(loglineOf("")).toBe("");
  });

  it("joins the first paragraph and drops a heading mark", () => {
    expect(loglineOf("# A laundromat\non the moon.\n\nMore.")).toBe("A laundromat on the moon.");
  });

  it("cuts a long paragraph at a word", () => {
    const text = "Mira does the family washing every night, and solves small mysteries with Gus.";
    expect(loglineOf(text, 40)).toBe("Mira does the family washing every…");
  });
});

describe("greeting", () => {
  it("says bonjour by day and bonsoir in the evening", () => {
    expect(greeting(new Date(2026, 11, 20, 9))).toBe("Bonjour");
    expect(greeting(new Date(2026, 11, 20, 17, 59))).toBe("Bonjour");
    expect(greeting(new Date(2026, 11, 20, 18))).toBe("Bonsoir");
    expect(greeting(new Date(2026, 11, 20, 2))).toBe("Bonsoir");
  });
});
