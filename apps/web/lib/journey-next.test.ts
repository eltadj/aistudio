import { describe, expect, it } from "vitest";
import { type JourneyFacts, journeyFacts, listed } from "./journey-next";

const facts = (patch: Partial<JourneyFacts>): JourneyFacts => ({
  step: 4,
  kind: "character",
  name: "Arthur Penn",
  described: true,
  profiled: true,
  images: 4,
  coming: 0,
  kept: 1,
  comparing: 0,
  concept: true,
  onConcept: false,
  sheet: { total: 12, made: 12, validated: 7, waiting: [], running: false },
  references: { approved: 7, candidates: 0 },
  voice: false,
  voiceModel: true,
  voices: 0,
  check: null,
  inCanon: false,
  ...patch,
});
const said = (patch: Partial<JourneyFacts>) => {
  const { done, left } = journeyFacts(facts(patch));
  return `${done} | ${left}`;
};

describe("the bar at the foot of a journey", () => {
  it("counts the concepts, then points at the one chosen", () => {
    expect(said({ images: 0 })).toMatch(/^Aucune image pour l’instant/);
    expect(said({ images: 0, coming: 2 })).toMatch(/^2 images en cours \| Elles apparaissent/);
    expect(said({ coming: 1 })).toMatch(/^4 images, 1 gardée, 1 en cours \|/);
    expect(said({})).toMatch(/^4 images, 1 gardée \| Le concept choisi/);
    expect(said({ images: 1, kept: 0 })).toMatch(/^1 image \|/);
    expect(said({ onConcept: true })).toBe("C’est votre concept | La planche part de lui.");
    expect(said({ kind: "location", images: 0 })).toContain("directions");
  });

  it("says how many sheet images are validated and names those that wait", () => {
    const sheet = {
      total: 12,
      made: 12,
      validated: 7,
      waiting: ["profil droit", "surprise", "peur", "colère", "dos"],
      running: false,
    };
    expect(said({ step: 7, sheet })).toBe(
      "7 images validées sur 12 | Reste à valider : profil droit, surprise, peur et 2 autres.",
    );
    expect(said({ step: 7, sheet: { ...sheet, waiting: [] } })).toContain("Toutes les images");
    expect(said({ step: 7, sheet: { ...sheet, made: 4, running: true } })).toContain(
      "4 images prêtes sur 12",
    );
    expect(said({ step: 7, concept: false })).toContain("Aucun concept choisi");
  });

  it("says what the identity card lacks, then that it is complete", () => {
    expect(said({ step: 12 })).toContain("Vérifiez que rien ne manque");
    expect(
      said({ step: 12, check: { complete: false, missing: ["Référence officielle", "Vues"] } }),
    ).toContain("Il manque : Référence officielle, Vues");
    expect(said({ step: 12, check: { complete: true, missing: [] } })).toBe(
      "Tout y est | Arthur Penn sera reconnaissable dans chaque scène.",
    );
    expect(said({ step: 14, inCanon: true })).toContain("Arthur Penn est au canon");
  });

  it("lists three names, then counts", () => {
    expect(listed(["a", "b", "c"])).toBe("a, b, c");
    expect(listed(["a", "b", "c", "d"])).toBe("a, b, c et 1 autre");
  });

  it("says at every step what Claude offers", () => {
    for (const kind of ["character", "location", "prop"])
      for (let step = 2; step <= 14; step++)
        expect(journeyFacts(facts({ kind, step })).claude).toMatch(/^(Claude|Chaque image)/);
    expect(journeyFacts(facts({ kind: "location", images: 0 })).claude).toContain("directions");
  });

  it("does not ask for a voice where nothing can make one", () => {
    const without = journeyFacts(facts({ step: 11, voiceModel: false }));
    expect(without.done).toBe("La voix viendra plus tard");
    expect(without.claude).toBeUndefined();
    expect(said({ step: 11 })).toContain("La voix est facultative");
    expect(said({ step: 11, voice: true, voiceModel: false })).toContain("La voix est choisie");
  });
});
