/** The stage of a place (docs/plan.md 17.12, M9-01): its words and its geometry. The projection is
 * that of `studio_core/stages/geometry.py`; both read `tests/fixtures/stage-views.json`. */
import type { components } from "@studio/ts-types/api";

type Schemas = components["schemas"];
/** What the server answers is always whole: its defaults are written. */
type Whole<T> = T extends (infer U)[]
  ? Whole<U>[]
  : T extends object
    ? { [K in keyof T]-?: Whole<Exclude<T[K], undefined>> }
    : T;
export type StageView = Whole<Schemas["StageViewOut"]>;
export type Stage = Whole<Schemas["StageOut"]>;
export type StageCamera = Whole<Schemas["StageCamera"]>;
export type StageMark = Whole<Schemas["Mark"]>;
export type StageBlock = Whole<Schemas["Block"]>;
export type StageRoom = Whole<Schemas["Room"]>;
export type StageBody = Whole<Schemas["StageBodyOut"]>;
export type StageShot = Whole<Schemas["StageShotOut"]>;
export type StageFigure = Whole<Schemas["StageFigureOut"]>;
/** What a person edits; the server answers with the same, plates included. */
export type StageContent = Pick<Stage, "scenery" | "marks" | "cameras">;
export type Point = [number, number, number];
/** Something of the stage a person takes, moves or changes. */
export type Part = { kind: "block" | "mark" | "camera"; id: string };
export const samePart = (a: Part | null, b: Part | null) =>
  a !== null && b !== null && a.kind === b.kind && a.id === b.id;

const SENSOR_LONG_SIDE_MM = 36;
/** Positions and sizes move by 5 cm. */
export const STEP_M = 0.05;
export const LENSES = [18, 24, 35, 50, 85] as const;

export const snap = (value: number) => Math.round(value / STEP_M) * STEP_M;
/** To the centimetre, without the noise of floating point. */
export const tidy = (value: number) => Number(value.toFixed(2));
export const metres = (value: number) =>
  `${value.toLocaleString("fr-FR", { maximumFractionDigits: 2 })} m`;

/** « 9:16 » as a number, width over height. */
export function ratioOf(aspect: string): number {
  const [w = 1, h = 1] = aspect.split(":").map(Number);
  return w / h;
}

/** Tangent of half the angle a lens sees, across and up. */
export function halfAngles(lensMm: number, aspect: string): [number, number] {
  const ratio = ratioOf(aspect);
  const long = SENSOR_LONG_SIDE_MM / 2 / lensMm;
  return ratio >= 1 ? [long, long / ratio] : [long * ratio, long];
}

/** Vertical field of view in degrees, as three.js wants it. */
export const fieldOfView = (lensMm: number, aspect: string) =>
  (Math.atan(halfAngles(lensMm, aspect)[1]) * 360) / Math.PI;

function axes(camera: Pick<StageCamera, "position" | "target">): [Point, Point, Point] {
  const d = camera.target.map((t, i) => t - camera.position[i]!) as Point;
  const length = Math.hypot(...d);
  const f = d.map((v) => v / length) as Point;
  const flat = Math.hypot(f[0], f[2]);
  const r: Point = flat > 1e-6 ? [-f[2] / flat, 0, f[0] / flat] : [1, 0, 0];
  const u: Point = [
    r[1] * f[2] - r[2] * f[1],
    r[2] * f[0] - r[0] * f[2],
    r[0] * f[1] - r[1] * f[0],
  ];
  return [f, r, u];
}

const dot = (a: Point, b: Point) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

/** Where a point falls in the picture (0, 0: top left), null behind the camera. */
export function project(
  camera: Pick<StageCamera, "position" | "target" | "lens_mm">,
  aspect: string,
  point: Point,
): { x: number; y: number; depth: number } | null {
  const [f, r, u] = axes(camera);
  const v = point.map((p, i) => p - camera.position[i]!) as Point;
  const depth = dot(v, f);
  if (depth < 0.05) return null;
  const [across, up] = halfAngles(camera.lens_mm, aspect);
  return {
    x: 0.5 + dot(v, r) / (2 * across * depth),
    y: 0.5 - dot(v, u) / (2 * up * depth),
    depth,
  };
}

/** Where somebody looks in the frame, as the side of them the camera sees. */
const FACING: Record<StageFigure["facing"], number> = {
  camera: 0,
  left: -90,
  right: 90,
  away: 180,
  other: 0,
};

/** How far somebody turns around the vertical to show the camera the side the shot wants. */
export function turnOf(
  at: Pick<StageMark, "x" | "z">,
  camera: Pick<StageCamera, "position"> | null,
  facing: StageFigure["facing"] = "camera",
): number {
  const towards = camera ? Math.atan2(camera.position[0]! - at.x, camera.position[2]! - at.z) : 0;
  return towards - (FACING[facing] * Math.PI) / 180;
}

/** Where its people stand, once they have a mark this stage knows. */
export function standing(
  shot: Pick<StageShot, "figures">,
  marks: readonly StageMark[],
): { figure: StageFigure; mark: StageMark }[] {
  return shot.figures.flatMap((figure) => {
    const mark = markOf(marks, figure.mark);
    return mark ? [{ figure, mark }] : [];
  });
}

export function markOf(marks: readonly StageMark[], name: string | null | undefined) {
  const wanted = (name ?? "").trim().toLowerCase();
  return wanted ? (marks.find((m) => m.name.toLowerCase() === wanted) ?? null) : null;
}

/** How much of a body a framing holds, as its height over that of the picture. */
const BODY_SHARE: Record<string, number> = {
  wide: 0.75,
  medium_wide: 1.35,
  medium: 2,
  medium_close_up: 3,
  close_up: 5,
  extreme_close_up: 9,
  insert: 5,
};
/** Air over a head, as a part of the picture. */
const HEADROOM = 0.08;

/** A first camera for a shot: its people in the framing its shot list asks for, seen from the
 * open side of the room. */
export function firstCamera(
  shot: StageShot,
  content: Pick<StageContent, "marks" | "scenery">,
): StageCamera {
  const people = standing(shot, content.marks);
  const lens = shot.lens_mm;
  const up = halfAngles(lens, shot.aspect)[1];
  const across = halfAngles(lens, shot.aspect)[0];
  const tall = Math.max(...people.map((p) => p.figure.height_m), 0) || 1.6;
  const xs = people.map((p) => p.mark.x);
  const x = people.length ? (Math.min(...xs) + Math.max(...xs)) / 2 : 0;
  const z = people.length ? people.reduce((sum, p) => sum + p.mark.z, 0) / people.length : 0;
  const floor = people.length ? Math.min(...people.map((p) => p.mark.y)) : 0;
  const seen = tall / (BODY_SHARE[shot.framing] ?? 1) / (2 * up);
  // Everybody fits across the picture, with a shoulder of room on each side.
  const wide = people.length > 1 ? (Math.max(...xs) - Math.min(...xs) + 0.6) / (2 * across) : 0;
  const away = Math.max(seen, wide, 0.4);
  // The head stays under the top of the picture; a wide shot looks at the middle of the body.
  const held = 2 * up * away;
  const y =
    floor +
    (shot.framing === "insert" ? tall / 2 : Math.max(tall - (0.5 - HEADROOM) * held, tall * 0.45));
  const pitch = (Math.max(-60, Math.min(60, shot.pitch_deg)) * Math.PI) / 180;
  return {
    id: shot.key,
    name: shotName(shot),
    shot_id: shot.id,
    lens_mm: lens,
    position: [
      tidy(x),
      tidy(Math.max(0.1, y - Math.sin(pitch) * away)),
      tidy(z + Math.cos(pitch) * away),
    ],
    target: [tidy(x), tidy(y), tidy(z)],
    plate: null,
  };
}

/** The camera of a shot: the one placed, else the one offered. */
export function cameraOf(
  shot: StageShot,
  content: StageContent,
): { camera: StageCamera; placed: boolean } {
  const found = content.cameras.find((c) => c.shot_id === shot.id);
  return found
    ? { camera: found, placed: true }
    : { camera: firstCamera(shot, content), placed: false };
}

export const shotName = (shot: Pick<StageShot, "episode_number" | "ordinal">) =>
  `Épisode ${shot.episode_number}, plan ${shot.ordinal}`;

/** The stage of a place, with this shot on it. */
export const stageHref = (universeSlug: string, placeSlug: string, shotId: string) =>
  `/u/${universeSlug}/library/${placeSlug}?tab=stage&shot=${shotId}`;

/** « Repère 3 », « Table 2 »: a name nobody has yet. */
export function freeName(wanted: string, taken: readonly string[]): string {
  const known = new Set(taken.map((n) => n.toLowerCase()));
  if (!known.has(wanted.toLowerCase())) return wanted;
  for (let n = 2; ; n++) {
    if (!known.has(`${wanted} ${n}`.toLowerCase())) return `${wanted} ${n}`;
  }
}

/** A name as an id: « Machine à laver 2 » → machine-a-laver-2. */
export const idOf = (name: string) =>
  name
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 60) || "element";

type Size = Pick<StageBlock, "width" | "height" | "depth"> & Partial<StageBlock>;
/** Volumes a place is built from, at their usual size. */
export const BLOCKS: { name: string; size: Size }[] = [
  { name: "Table", size: { width: 1.6, height: 0.75, depth: 0.8 } },
  { name: "Comptoir", size: { width: 2, height: 1.05, depth: 0.6 } },
  { name: "Siège", size: { width: 0.5, height: 0.45, depth: 0.5 } },
  { name: "Banc", size: { width: 1.6, height: 0.45, depth: 0.4 } },
  { name: "Armoire", size: { width: 1, height: 2, depth: 0.6 } },
  { name: "Machine", size: { width: 0.65, height: 0.9, depth: 0.65 } },
  { name: "Lit", size: { width: 1.4, height: 0.5, depth: 2 } },
  { name: "Porte", size: { width: 0.9, height: 2.05, depth: 0.1 } },
  { name: "Arbre", size: { width: 0.5, height: 4, depth: 0.5, shape: "cylinder" } },
  { name: "Bloc", size: { width: 1, height: 1, depth: 1 } },
];

export function newBlock(preset: (typeof BLOCKS)[number], content: StageContent): StageBlock {
  const name = freeName(
    preset.name,
    content.scenery.blocks.map((b) => b.name),
  );
  const taken = new Set(content.scenery.blocks.map((b) => b.id));
  let id = idOf(name);
  for (let n = 2; taken.has(id); n++) id = `${idOf(name)}-${n}`;
  return { id, name, shape: "box", x: 0, y: 0, z: 0, turn_deg: 0, ...preset.size };
}

/** What a saved view says of its shot: « Vue utilisée », or that the stage has moved since. */
export function viewState(shot: StageShot | null): "none" | "used" | "stale" {
  if (!shot?.view) return "none";
  return shot.view.fresh ? "used" : "stale";
}

// ------------------------------------------------------------------ what a person changes
type Edit = (content: StageContent) => StageContent;

export const editRoom =
  (changes: Partial<StageRoom>): Edit =>
  (c) => ({ ...c, scenery: { ...c.scenery, room: { ...c.scenery.room, ...changes } } });

export const editBlock =
  (id: string, changes: Partial<StageBlock>): Edit =>
  (c) => ({
    ...c,
    scenery: {
      ...c.scenery,
      blocks: c.scenery.blocks.map((b) => (b.id === id ? { ...b, ...changes } : b)),
    },
  });

export const editMark =
  (name: string, changes: Partial<StageMark>): Edit =>
  (c) => ({ ...c, marks: c.marks.map((m) => (m.name === name ? { ...m, ...changes } : m)) });

/** `offered`: the camera proposed for a shot, which becomes its own at the first change. */
export const editCamera =
  (id: string, changes: Partial<StageCamera>, offered: StageCamera | null = null): Edit =>
  (c) => {
    const known = c.cameras.some((k) => k.id === id);
    const cameras = known || offered?.id !== id ? c.cameras : [...c.cameras, offered];
    return { ...c, cameras: cameras.map((k) => (k.id === id ? { ...k, ...changes } : k)) };
  };

/** Slides something over the floor, at the height it has. */
export const movePart =
  (part: Part, x: number, z: number, offered: StageCamera | null = null): Edit =>
  (c) => {
    if (part.kind === "block") return editBlock(part.id, { x, z })(c);
    if (part.kind === "mark") return editMark(part.id, { x, z })(c);
    const camera = c.cameras.find((k) => k.id === part.id) ?? offered;
    if (!camera) return c;
    // A camera looks at a point away from itself.
    if (Math.hypot(x - camera.target[0]!, z - camera.target[2]!) < 0.1) return c;
    return editCamera(part.id, { position: [x, camera.position[1]!, z] }, offered)(c);
  };

export const removePart =
  (part: Part): Edit =>
  (c) => ({
    scenery: {
      ...c.scenery,
      blocks: c.scenery.blocks.filter((b) => part.kind !== "block" || b.id !== part.id),
    },
    marks: c.marks.filter((m) => part.kind !== "mark" || m.name !== part.id),
    cameras: c.cameras.filter((k) => part.kind !== "camera" || k.id !== part.id),
  });

/** A new mark, in front of the last one rather than on it. */
export function newMark(content: StageContent): StageMark {
  const { width, depth } = content.scenery.room;
  const name = freeName(
    "Repère",
    content.marks.map((m) => m.name),
  );
  const n = content.marks.length;
  return {
    name,
    x: tidy(snap((((n % 4) - 1.5) * width) / 6)),
    y: 0,
    z: tidy(snap(((Math.floor(n / 4) % 3) * depth) / 8)),
  };
}

/** How high somebody's stand is: on the furniture when the mark is over it. */
export const heightUnder = (content: StageContent, x: number, z: number) =>
  Math.max(
    0,
    ...content.scenery.blocks
      .filter((b) => Math.abs(b.x - x) <= b.width / 2 && Math.abs(b.z - z) <= b.depth / 2)
      .map((b) => b.y + b.height),
  );
