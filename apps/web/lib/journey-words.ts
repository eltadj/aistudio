/**
 * What each guided journey calls things (L2-01, L2-02): a character, a place, a prop
 * and an outfit take the same steps, with their own words, frame and extras. One table, so a screen never tests a
 * kind to choose a sentence. Pure, so unit-tested.
 */

export const JOURNEY_KINDS = ["character", "location", "prop", "outfit"] as const;
export type JourneyKind = (typeof JOURNEY_KINDS)[number];

export interface JourneyWords {
  /** « le lieu », « l’accessoire »: after « Décrivez ». */
  the: string;
  /** « ce lieu »: after « de », « à ». */
  this: string;
  /** « Il » or « Elle », and the ending of a participle (« prête »). */
  pronoun: "Il" | "Elle";
  placeholder: string;
  /** The names of the two phases that differ, and of the first view of the sheet. */
  concepts: string;
  sheet: string;
  sheetView: string;
  /** The sets ticked when the sheet opens (`sheets` in `config/lab_presets.yaml`). */
  sets: readonly string[];
  /** Above the sets to make. */
  sheetTitle: string;
  /** « La planche part de lui. »: what the concept is for, once chosen and before. */
  fromConcept: string;
  conceptUse: string;
  /** What to do when there is no image yet. */
  firstImages: string;
  /** What Claude proposes for the profile, and for the first images. */
  structureOffer: string;
  imagesOffer: string;
  /** The two headings of the profile card. */
  permanent: string;
  variable: string;
  personality: boolean;
  voice: boolean;
  /** Claude proposes directions before any image (ST-20). */
  directions: boolean;
  /** The frame of its images; null leaves the model's own. */
  frame: { width: number; height: number } | null;
  /** After the canon: a scene with it, or a test video of it. */
  then: "scene" | "video";
  /** The title of that scene, before its name. */
  sceneWith: string;
  /** Suggestions about its image on screen (ST-22). */
  asks: readonly string[];
}

const WORDS: Record<JourneyKind, JourneyWords> = {
  character: {
    the: "le personnage",
    this: "ce personnage",
    pronoun: "Il",
    placeholder:
      "Qui est-il ? Silhouette, âge, tenue, caractère… En français ou en anglais ; @ mentionne une entité (« le frère de @Mira »).",
    concepts: "Concepts",
    sheet: "Planche",
    sheetView: "Images",
    sets: ["views", "expressions"],
    sheetTitle: "Vues et expressions, à partir du concept",
    fromConcept: "La planche part de lui.",
    conceptUse: "Le concept choisi sert de base à la planche : vues et expressions.",
    firstImages: "Lancez les premières images depuis le prompt.",
    structureOffer: "Claude propose un nom, des traits permanents, des couleurs et des interdits.",
    imagesOffer: "Claude a préparé le prompt à partir de la fiche.",
    permanent: "Ce qui ne change jamais",
    variable: "Ce qui peut changer",
    personality: true,
    voice: true,
    directions: false,
    frame: null,
    then: "video",
    sceneWith: "Une scène avec",
    asks: ["Change sa veste", "Montre-le de profil", "Anime cette image"],
  },
  location: {
    the: "le lieu",
    this: "ce lieu",
    pronoun: "Il",
    placeholder:
      "Quel est ce lieu ? Architecture, matières, lumière, ce qui ne bouge jamais (portes, fenêtres, mobilier)… En français ou en anglais ; @ mentionne une entité.",
    concepts: "Directions",
    sheet: "Perspectives",
    sheetView: "Perspectives",
    sets: ["perspectives", "lights", "elements"],
    sheetTitle: "Perspectives, éclairages et éléments fixes, à partir du concept",
    fromConcept: "Les perspectives partent de lui.",
    conceptUse: "Le concept choisi sert de base à toutes les perspectives.",
    firstImages: "Demandez des directions à Claude, ou décrivez le lieu dans le prompt.",
    structureOffer: "Claude propose un nom, une architecture, des matières et des interdits.",
    imagesOffer: "Claude propose des directions vraiment différentes.",
    permanent: "Caractéristiques permanentes",
    variable: "Peut changer",
    personality: false,
    voice: false,
    directions: true,
    frame: { width: 16, height: 9 },
    then: "scene",
    sceneWith: "Une scène à",
    asks: ["Crée une autre version de ce lieu", "Montre ce lieu la nuit", "Anime cette image"],
  },
  prop: {
    the: "l’accessoire",
    this: "cet accessoire",
    pronoun: "Il",
    placeholder:
      "Quel est cet objet ? Forme, matières, taille réelle, ce qui le rend unique… En français ou en anglais ; @ mentionne une entité (« la clé de @Mira »).",
    concepts: "Concepts",
    sheet: "Planche",
    sheetView: "Images",
    sets: ["views", "details", "scale"],
    sheetTitle: "Vues, détails et échelle, à partir du concept",
    fromConcept: "La planche part de lui.",
    conceptUse: "Le concept choisi sert de base à la planche : vues, détails et échelle.",
    firstImages: "Lancez les premières images depuis le prompt.",
    structureOffer:
      "Claude propose un nom, une forme, des matières, une taille et un signe distinctif.",
    imagesOffer: "Claude a préparé le prompt à partir de la fiche.",
    permanent: "Ce qui ne change jamais",
    variable: "Peut changer",
    personality: false,
    voice: false,
    directions: false,
    frame: { width: 1, height: 1 },
    then: "scene",
    sceneWith: "Une scène avec",
    asks: ["Change sa couleur", "Montre-le usé", "Crée une autre version"],
  },
  outfit: {
    the: "la tenue",
    this: "cette tenue",
    pronoun: "Elle",
    placeholder:
      "Quelle est cette tenue ? Pièces, coupe, matières, couleurs, occasion… En français ou en anglais.",
    concepts: "Essayages",
    sheet: "Planche",
    sheetView: "Images",
    sets: ["views", "details"],
    sheetTitle: "Vues et détails de la tenue, à partir de l’essayage",
    fromConcept: "La planche part de lui.",
    conceptUse: "L’essayage choisi sert de base à la planche : vues et détails.",
    firstImages: "Lancez les premiers essayages depuis le prompt.",
    structureOffer: "Claude propose un nom, des pièces, une coupe, des matières et des interdits.",
    imagesOffer: "Claude a préparé le prompt à partir de la fiche.",
    permanent: "Ce qui ne change jamais",
    variable: "Peut changer",
    personality: false,
    voice: false,
    directions: false,
    frame: null,
    then: "scene",
    sceneWith: "Une scène avec",
    asks: ["Change la couleur de la veste", "Montre-la de dos", "Crée une autre version"],
  },
};

export function isJourneyKind(kind: string | null | undefined): kind is JourneyKind {
  return (JOURNEY_KINDS as readonly string[]).includes(kind ?? "");
}

/** The words of a kind; an unknown kind speaks as a character does. */
export function journeyWords(kind: string | null | undefined): JourneyWords {
  return WORDS[isJourneyKind(kind) ? kind : "character"];
}

export interface Field {
  key: string;
  label: string;
}

/** Rows of the profile, by kind: what never changes, what may. The keys are the ones
 * Claude is asked for in `agents/prompts/assist/structure_profile.md`. */
const FIELDS: Record<JourneyKind, { core: Field[]; surface: Field[] }> = {
  character: {
    core: [
      { key: "silhouette", label: "Silhouette" },
      { key: "face", label: "Visage" },
      { key: "proportions", label: "Proportions" },
    ],
    surface: [
      { key: "outfit", label: "Tenue" },
      { key: "hair", label: "Cheveux" },
      { key: "accessories", label: "Accessoires" },
    ],
  },
  location: {
    core: [
      { key: "architecture", label: "Architecture" },
      { key: "layout", label: "Plan" },
      { key: "materials", label: "Matières" },
      { key: "light", label: "Lumière" },
      { key: "elements", label: "Éléments fixes" },
    ],
    surface: [
      { key: "time", label: "Moment" },
      { key: "weather", label: "Météo" },
      { key: "objects", label: "Objets mobiles" },
    ],
  },
  prop: {
    core: [
      { key: "shape", label: "Forme" },
      { key: "materials", label: "Matières" },
      { key: "size", label: "Taille" },
      { key: "signature", label: "Signe distinctif" },
      { key: "function", label: "Fonction" },
    ],
    surface: [
      { key: "condition", label: "État" },
      { key: "content", label: "Contenu" },
    ],
  },
  outfit: {
    core: [
      { key: "pieces", label: "Pièces" },
      { key: "cut", label: "Coupe" },
      { key: "materials", label: "Matières" },
      { key: "signature", label: "Signe distinctif" },
    ],
    surface: [
      { key: "condition", label: "État" },
      { key: "accessories", label: "Accessoires" },
    ],
  },
};

/** The rows a profile card shows for a kind. */
export function profileFields(kind: string): { core: Field[]; surface: Field[] } {
  return FIELDS[isJourneyKind(kind) ? kind : "character"];
}

/** Every known row, for a label read without its kind (one line of a change set). */
export const ALL_FIELDS: readonly Field[] = Object.values(FIELDS).flatMap((f) => [
  ...f.surface,
  ...f.core,
]);
