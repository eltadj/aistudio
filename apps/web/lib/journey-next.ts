/**
 * What the bar at the foot of a journey says (ST-21): what is done and what remains, from the
 * state of the exploration. Pure, so unit-tested; the screen adds the button.
 */
import { railEntry } from "./journey";

export interface JourneyFacts {
  step: number;
  kind: string;
  name: string;
  /** The description holds something. */
  described: boolean;
  /** A profile was applied. */
  profiled: boolean;
  images: number;
  kept: number;
  /** Images in the comparison. */
  comparing: number;
  /** A concept was chosen, and whether it is the image on the stage. */
  concept: boolean;
  onConcept: boolean;
  sheet: { total: number; made: number; validated: number; waiting: string[]; running: boolean };
  references: { approved: number; candidates: number };
  voice: boolean;
  /** The last check of the identity card, or null before any. */
  check: { complete: boolean; missing: string[] } | null;
  inCanon: boolean;
}

/** Names listed before « et n autres ». */
const LISTED = 3;

export function listed(names: readonly string[]): string {
  const shown = names.slice(0, LISTED).join(", ");
  const more = names.length - LISTED;
  return more > 0 ? `${shown} et ${more} autre${more > 1 ? "s" : ""}` : shown;
}

const count = (n: number, one: string, many: string) => `${n} ${n > 1 ? many : one}`;

export function journeyFacts(f: JourneyFacts): { done: string; left: string } {
  const place = f.kind === "location";
  switch (railEntry(f.step, f.kind).key) {
    case "describe":
      return {
        done: f.described ? "Votre idée est enregistrée" : "Commencez par une phrase ou un croquis",
        left: "Claude en fait une fiche, que vous corrigez.",
      };
    case "structure":
      return f.profiled
        ? { done: "La fiche est prête", left: "Elle sert de base à toutes les images." }
        : {
            done: "Pas encore de fiche",
            left: "Demandez-la à Claude, corrigez-la, puis appliquez-la.",
          };
    case "concepts":
      if (f.images === 0) {
        return {
          done: "Aucune image pour l’instant",
          left: place
            ? "Demandez des directions à Claude, ou décrivez le lieu dans le prompt."
            : "Lancez les premières images depuis le prompt.",
        };
      }
      if (f.onConcept) {
        return {
          done: "C’est votre concept",
          left: place ? "Les perspectives partent de lui." : "La planche part de lui.",
        };
      }
      return {
        done:
          count(f.images, "image", "images") +
          (f.kept ? `, ${count(f.kept, "gardée", "gardées")}` : ""),
        left: place
          ? "Le concept choisi sert de base à toutes les perspectives."
          : "Le concept choisi sert de base à la planche : vues et expressions.",
      };
    case "compare":
      return {
        done: `${count(f.comparing, "image", "images")} à comparer`,
        left: "Choisissez celle qui servira de base à la suite.",
      };
    case "sheet": {
      const s = f.sheet;
      if (!f.concept) {
        return { done: "Aucun concept choisi", left: "Ces images partent du concept." };
      }
      if (s.total === 0) {
        return { done: "Rien de lancé", left: "Cochez les images à faire, puis lancez-les." };
      }
      if (s.running) {
        return {
          done: `${count(s.made, "image prête", "images prêtes")} sur ${s.total}`,
          left: "Les autres arrivent une par une ; vous pouvez déjà valider.",
        };
      }
      return {
        done: `${count(s.validated, "image validée", "images validées")} sur ${s.total}`,
        left: s.waiting.length
          ? `Reste à valider : ${listed(s.waiting)}.`
          : "Toutes les images sont validées.",
      };
    }
    case "tags":
      return {
        done: "Les étiquettes sont facultatives",
        left: "Elles aident à retrouver une image plus tard.",
      };
    case "references":
      return {
        done: count(f.references.approved, "référence validée", "références validées"),
        left: f.references.candidates
          ? `${count(f.references.candidates, "image attend", "images attendent")} votre avis.`
          : "Elles accompagneront chaque nouvelle image.",
      };
    case "voice":
      return {
        done: f.voice ? "La voix est choisie" : "La voix est facultative",
        left: f.voice ? "Elle fait partie de son identité." : "Vous pourrez la choisir plus tard.",
      };
    case "capsule":
      if (!f.check) {
        return {
          done: count(f.references.approved, "référence validée", "références validées"),
          left: "Vérifiez que rien ne manque avant l’entrée au canon.",
        };
      }
      return f.check.complete
        ? { done: "Tout y est", left: `${f.name} sera reconnaissable dans chaque scène.` }
        : {
            done: `Il manque : ${listed(f.check.missing)}`,
            left: "Complétez, ou continuez ainsi.",
          };
    default:
      return f.inCanon
        ? { done: `${f.name} est au canon`, left: "Il ne change plus sans votre accord." }
        : {
            done: "Dernière étape",
            left: "Au canon, toute modification passera par votre accord.",
          };
  }
}
