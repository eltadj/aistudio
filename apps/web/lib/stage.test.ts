import { readFileSync } from "node:fs";
import { join } from "node:path";
import { PerspectiveCamera, Vector3 } from "three";
import { describe, expect, it } from "vitest";
import {
  type StageContent,
  type StageFigure,
  type StageShot,
  BLOCKS,
  cameraOf,
  editCamera,
  editMark,
  firstCamera,
  freeName,
  heightUnder,
  idOf,
  markOf,
  movePart,
  newBlock,
  newMark,
  project,
  removePart,
  standing,
  turnOf,
  viewState,
} from "./stage";
import { aim, viewSize } from "./stage-3d";

/** The cases of `tests/unit/test_stage.py`: the server and the browser agree. */
const VIEWS = JSON.parse(
  readFileSync(join(__dirname, "../../../tests/fixtures/stage-views.json"), "utf8"),
) as {
  name: string;
  camera: { position: number[]; target: number[]; lens_mm: number };
  aspect: string;
  point: [number, number, number];
  seen: [number, number, number] | null;
}[];

const content: StageContent = {
  scenery: {
    room: { width: 6, depth: 4, height: 2.8, walls: true },
    blocks: [
      {
        id: "table",
        name: "Table",
        shape: "box",
        x: 1,
        y: 0,
        z: 0,
        width: 1.6,
        height: 0.75,
        depth: 0.8,
        turn_deg: 0,
      },
    ],
  },
  marks: [
    { name: "Bac", x: 0.6, y: 0, z: 0.2 },
    { name: "Porte", x: -1.5, y: 0, z: -1 },
  ],
  cameras: [],
};

const figure = (name: string, mark: string | null, more: Partial<StageFigure> = {}) => ({
  entity_id: name,
  slug: name.toLowerCase(),
  name,
  kind: "character",
  height_m: 1.45,
  colour: null,
  mark,
  facing: "camera" as const,
  ...more,
});

const shot = (more: Partial<StageShot> = {}): StageShot => ({
  id: "s1",
  key: "ep13.sh01",
  episode_id: "e",
  episode_number: 13,
  ordinal: 1,
  aspect: "9:16",
  description: "",
  framing: "medium",
  pitch_deg: 0,
  lens_mm: 35,
  editable: true,
  figures: [figure("Mira", "bac")],
  view: null,
  ...more,
});

describe("the geometry of the stage", () => {
  it.each(VIEWS)("puts a point where the server does: $name", ({ camera, aspect, point, seen }) => {
    const found = project(camera, aspect, point);
    if (!seen) return expect(found).toBeNull();
    expect(found!.x).toBeCloseTo(seen[0], 4);
    expect(found!.y).toBeCloseTo(seen[1], 4);
    expect(found!.depth).toBeCloseTo(seen[2], 4);
  });

  it.each(VIEWS.filter((v) => v.seen && v.name !== "straight down"))(
    "and so does the drawing: $name",
    ({ camera, aspect, point, seen }) => {
      const eye = new PerspectiveCamera();
      aim(eye, { ...camera, id: "c", name: "c", shot_id: null, plate: null } as never, aspect);
      eye.updateMatrixWorld();
      const at = new Vector3(...point).project(eye);
      expect((at.x + 1) / 2).toBeCloseTo(seen![0], 4);
      expect((1 - at.y) / 2).toBeCloseTo(seen![1], 4);
    },
  );

  it("draws a view at the size of the model", () => {
    expect([viewSize("9:16"), viewSize("16:9"), viewSize("1:1"), viewSize("4:5")]).toEqual([
      [720, 1280],
      [1280, 720],
      [1280, 1280],
      [1024, 1280],
    ]);
  });

  it("turns somebody so that the camera sees the side the shot wants", () => {
    const camera = { position: [0, 1, 3] };
    expect(turnOf({ x: 0, z: 0 }, camera)).toBeCloseTo(0);
    expect(turnOf({ x: 0, z: 0 }, camera, "away")).toBeCloseTo(-Math.PI);
    // Looking to the right of the picture is turning towards +x.
    expect(turnOf({ x: 0, z: 0 }, camera, "right")).toBeCloseTo(-Math.PI / 2);
  });
});

describe("a first camera", () => {
  it("holds whoever stands there in the framing of the shot", () => {
    const heights = (["wide", "medium", "close_up"] as const).map((framing) => {
      const asked = shot({ framing });
      const camera = firstCamera(asked, content);
      const head = project(camera, "9:16", [0.6, 1.45, 0.2])!;
      const feet = project(camera, "9:16", [0.6, 0, 0.2])!;
      expect(head.x).toBeCloseTo(0.5, 2);
      expect(head.y).toBeGreaterThan(0); // the head is always in the picture
      return feet.y - head.y;
    });
    expect(heights[0]).toBeLessThan(1);
    expect(heights[1]).toBeGreaterThan(heights[0]!);
    expect(heights[2]).toBeGreaterThan(heights[1]!);
  });

  it("holds everybody across the picture", () => {
    const both = shot({
      framing: "close_up",
      figures: [figure("Mira", "Bac"), figure("Gus", "Porte")],
    });
    const camera = firstCamera(both, content);
    for (const mark of content.marks) {
      const at = project(camera, "9:16", [mark.x, 1, mark.z])!;
      expect(at.x).toBeGreaterThan(0);
      expect(at.x).toBeLessThan(1);
    }
  });

  it("is only offered until somebody touches it", () => {
    const { camera, placed } = cameraOf(shot(), content);
    expect(placed).toBe(false);
    const moved = movePart({ kind: "camera", id: camera.id }, 2, 3, camera)(content);
    expect(moved.cameras).toHaveLength(1);
    expect(moved.cameras[0]!.position).toEqual([2, camera.position[1], 3]);
    expect(moved.cameras[0]!.target).toEqual(camera.target);
    expect(cameraOf(shot(), moved).placed).toBe(true);
    // It never comes to stand on what it looks at.
    const [x, , z] = camera.target;
    expect(movePart({ kind: "camera", id: camera.id }, x!, z!, null)(moved)).toBe(moved);
    expect(editCamera("other", { lens_mm: 50 }, camera)(content).cameras).toEqual([]);
  });
});

describe("what a person changes", () => {
  it("finds a mark whatever the case, and only those there are", () => {
    expect(markOf(content.marks, " PORTE ")?.name).toBe("Porte");
    expect(markOf(content.marks, null)).toBeNull();
    const asked = shot({
      figures: [figure("Mira", "bac"), figure("Gus", "Toit"), figure("Zoé", null)],
    });
    expect(standing(asked, content.marks).map((p) => p.figure.name)).toEqual(["Mira"]);
  });

  it("names what it adds", () => {
    expect(freeName("Table", ["table", "Table 2"])).toBe("Table 3");
    expect(idOf("Machine à laver 2")).toBe("machine-a-laver-2");
    expect(newBlock(BLOCKS[0]!, content)).toMatchObject({ id: "table-2", name: "Table 2" });
    const one = newMark(content);
    const two = newMark({ ...content, marks: [...content.marks, one] });
    expect(new Set([one.name, two.name]).size).toBe(2);
    expect([one.x, one.z]).not.toEqual([two.x, two.z]);
  });

  it("moves, renames and removes one thing at a time", () => {
    const moved = movePart({ kind: "mark", id: "Bac" }, 1, 1)(content);
    expect(moved.marks.map((m) => [m.name, m.x, m.z])).toEqual([
      ["Bac", 1, 1],
      ["Porte", -1.5, -1],
    ]);
    expect(moved.scenery).toBe(content.scenery);
    expect(editMark("Bac", { name: "Cuve" })(content).marks[0]!.name).toBe("Cuve");
    const without = removePart({ kind: "block", id: "table" })(content);
    expect(without.scenery.blocks).toEqual([]);
    expect(without.marks).toHaveLength(2);
  });

  it("knows what is under a mark", () => {
    expect(heightUnder(content, 1.2, 0.1)).toBe(0.75);
    expect(heightUnder(content, -2, 0)).toBe(0);
  });

  it("says when a view is to be made again", () => {
    const view = { camera_id: "c", asset_id: "a", fresh: true };
    expect([
      viewState(null),
      viewState(shot()),
      viewState(shot({ view })),
      viewState(shot({ view: { ...view, fresh: false } })),
    ]).toEqual(["none", "none", "used", "stale"]);
  });
});
