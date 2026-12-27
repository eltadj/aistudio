import { describe, expect, it } from "vitest";
import {
  type FilmModel,
  type ModelTrials,
  type TrialShot,
  modelNote,
  nightProblem,
  toTry,
  trialText,
  whoFilms,
} from "./model-trials";

const MUSE: FilmModel = {
  id: "muse",
  name: "Muse Video 2",
  first: true,
  usd_per_s: 0.08,
  trials: { right: 0, clips: 0 },
  clips: { right: 0, clips: 0 },
  known: 0,
  dear: false,
  round_usd: 2,
};
const NEW: FilmModel = { ...MUSE, id: "new", name: "Nouveau venu", first: false, usd_per_s: 0.09 };

function shot(label: string, chosen: string): TrialShot {
  return { label, chosen, says: "", last: [] };
}

function trials(models: FilmModel[], shots: TrialShot[]): ModelTrials {
  return {
    ready: true,
    needed: 6,
    every_days: 30,
    seconds: 4,
    running: 0,
    night_usd: null,
    max_night_usd: 20,
    models,
    shots,
  };
}

describe("whoFilms", () => {
  it("says when there is nothing to compare", () => {
    expect(whoFilms(trials([], []))).toBe("Aucun modèle de vidéo n’est configuré.");
    expect(whoFilms(trials([MUSE], [shot("Un visage", "Muse Video 2")]))).toBe(
      "Muse Video 2 filme tous vos plans : c’est le seul modèle de vidéo configuré.",
    );
    expect(whoFilms(trials([MUSE, NEW], [shot("Un visage", "Muse Video 2")]))).toContain(
      "Muse Video 2 filme tous vos plans. Un autre modèle prend sa place",
    );
  });

  it("says that a person's choice comes first", () => {
    const told = whoFilms(trials([MUSE, NEW], [shot("Un visage", "Muse Video 2")]), "Nouveau venu");
    expect(told).toContain("Vous avez choisi Nouveau venu : il filme tous vos prochains plans.");
  });

  it("names who films what", () => {
    const told = whoFilms(
      trials(
        [MUSE, NEW],
        [
          shot("Un visage", "Nouveau venu"),
          shot("Un geste", "Muse Video 2"),
          shot("Un lieu vide", "Nouveau venu"),
        ],
      ),
    );
    expect(told).toBe(
      "Muse Video 2 filme vos plans, sauf ceux qu’un autre réussit nettement mieux : Nouveau venu pour «\u00a0un visage\u00a0» et «\u00a0un lieu vide\u00a0».",
    );
  });
});

describe("a model", () => {
  it("is tried first when nothing is known of it", () => {
    const known = { ...MUSE, trials: { right: 5, clips: 6 } };
    expect(toTry([known, NEW])).toEqual(["new"]);
    expect(toTry([known, { ...NEW, trials: known.trials }])).toEqual(["muse", "new"]);
    expect(toTry([MUSE, { ...NEW, dear: true }])).toEqual(["muse"]);
  });

  it("says what its price means", () => {
    expect(modelNote(MUSE, MUSE)).toBe("Il filme par défaut");
    expect(modelNote(NEW, MUSE)).toBeNull();
    expect(modelNote({ ...NEW, usd_per_s: 0.47, dear: true }, MUSE)).toBe(
      "6 fois plus cher : jamais choisi tout seul",
    );
    expect(modelNote({ ...NEW, usd_per_s: 0.11, dear: true }, MUSE)).toBe(
      "Plus cher : jamais choisi tout seul",
    );
    expect(modelNote({ ...NEW, dear: true }, { ...MUSE, usd_per_s: 0 })).toBeNull();
  });
});

describe("a trial", () => {
  const trial = { id: "t", model: "Muse Video 2", wrong: [], clip: null, at: "" };
  it("says where it is", () => {
    expect(trialText({ ...trial, status: "filming", right: null })).toBe("En cours");
    expect(trialText({ ...trial, status: "failed", right: null })).toBe("Pas jugé");
    expect(trialText({ ...trial, status: "judged", right: true })).toBe("Réussi");
    expect(trialText({ ...trial, status: "judged", right: false })).toBe("Raté");
  });
});

describe("the budget of a night", () => {
  it("is a positive amount under the most", () => {
    expect(nightProblem("3,5", 20)).toBeNull();
    expect(nightProblem("", 20)).toBe("Indiquez un montant.");
    expect(nightProblem("abc", 20)).toBe("Indiquez un montant.");
    expect(nightProblem("0", 20)).toBe("Indiquez un montant.");
    expect(nightProblem("25", 20)).toContain("par nuit au plus");
  });
});
