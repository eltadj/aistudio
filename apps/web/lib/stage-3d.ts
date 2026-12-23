/** The grey model of a stage in three.js (docs/plan.md 17.12). One definition for what is on
 * screen and for the view handed to the image model: `renderView` draws the very same objects.
 * Import it dynamically: three.js is only for this screen. */
import {
  AmbientLight,
  BoxGeometry,
  BufferGeometry,
  CapsuleGeometry,
  CircleGeometry,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DirectionalLight,
  EdgesGeometry,
  Float32BufferAttribute,
  GridHelper,
  Group,
  LineBasicMaterial,
  LineSegments,
  type Material,
  Mesh,
  MeshBasicMaterial,
  MeshLambertMaterial,
  type Object3D,
  PerspectiveCamera,
  PlaneGeometry,
  Scene,
  SphereGeometry,
  Sprite,
  SpriteMaterial,
  CanvasTexture,
  WebGLRenderer,
} from "three";
import {
  type Part,
  type StageBlock,
  type StageCamera,
  type StageContent,
  type StageMark,
  fieldOfView,
  halfAngles,
  ratioOf,
  turnOf,
} from "./stage";

const GREY = {
  floor: "#a7adb5",
  outside: "#8f959d",
  wall: "#c3c8ce",
  block: "#808790",
  edge: "#30353c",
  line: "#878d95",
  sky: "#dfe3e7",
  body: "#5b8bd0",
  chosen: "#ffffff",
} as const;

/** What an object of the scene stands for, whatever part of it was touched. */
export function partOf(object: Object3D | null): Part | null {
  for (let o = object; o; o = o.parent) if (o.userData.part) return o.userData.part as Part;
  return null;
}

/** Somebody or something standing on a mark. */
export type Standing = {
  name: string;
  kind: string;
  heightM: number;
  colour: string | null;
  mark: Pick<StageMark, "x" | "y" | "z">;
  /** Around the vertical, 0 looks at the open side of the room. */
  turn: number;
};

export const standingOf = (
  figure: {
    name: string;
    kind: string;
    height_m: number;
    colour?: string | null;
    facing: "camera" | "left" | "right" | "away" | "other";
  },
  mark: StageMark,
  camera: StageCamera | null,
): Standing => ({
  name: figure.name,
  kind: figure.kind,
  heightM: figure.height_m,
  colour: figure.colour ?? null,
  mark,
  turn: turnOf(mark, camera, figure.facing),
});

function edges(geometry: BufferGeometry, colour: string): LineSegments {
  return new LineSegments(
    new EdgesGeometry(geometry, 30),
    new LineBasicMaterial({ color: colour }),
  );
}

function block(b: StageBlock, chosen: boolean): Object3D {
  const geometry =
    b.shape === "cylinder"
      ? new CylinderGeometry(b.width / 2, b.width / 2, b.height, 24)
      : new BoxGeometry(b.width, b.height, b.depth);
  const mesh = new Mesh(geometry, new MeshLambertMaterial({ color: GREY.block }));
  mesh.add(edges(geometry, chosen ? GREY.chosen : GREY.edge));
  mesh.position.set(b.x, b.y + b.height / 2, b.z);
  mesh.rotation.y = (b.turn_deg * Math.PI) / 180;
  mesh.userData.part = { kind: "block", id: b.id } satisfies Part;
  return mesh;
}

/** The floor, the walls seen from inside, and the furniture. */
export function buildScenery(
  scenery: StageContent["scenery"],
  chosen: Part | null = null,
): Object3D {
  const group = new Group();
  const { width, depth, height, walls } = scenery.room;
  const floor = new Mesh(
    new PlaneGeometry(walls ? width : 200, walls ? depth : 200),
    new MeshLambertMaterial({ color: walls ? GREY.floor : GREY.outside }),
  );
  floor.rotation.x = -Math.PI / 2;
  group.add(floor);
  // One line per metre: the size of things, and the perspective of the image.
  const size = Math.max(width, depth, 1);
  const grid = new GridHelper(Math.ceil(size), Math.ceil(size), GREY.line, GREY.line);
  grid.position.y = 0.005;
  if (walls) grid.scale.set(width / Math.ceil(size), 1, depth / Math.ceil(size));
  group.add(grid);
  if (walls) {
    const wall = (w: number, x: number, z: number, turn: number) => {
      const geometry = new PlaneGeometry(w, height);
      const mesh = new Mesh(geometry, new MeshLambertMaterial({ color: GREY.wall }));
      mesh.position.set(x, height / 2, z);
      mesh.rotation.y = turn;
      mesh.add(edges(geometry, GREY.line));
      group.add(mesh);
    };
    wall(width, 0, -depth / 2, 0);
    wall(depth, -width / 2, 0, Math.PI / 2);
    wall(depth, width / 2, 0, -Math.PI / 2);
  }
  for (const b of scenery.blocks) {
    group.add(block(b, chosen?.kind === "block" && chosen.id === b.id));
  }
  return group;
}

/** A body of the right height and colour, with a nose: where it looks matters. */
export function buildFigure(f: Standing): Object3D {
  const group = new Group();
  const h = f.heightM;
  const material = new MeshLambertMaterial({ color: new Color(f.colour ?? GREY.body) });
  if (f.kind === "character" || f.kind === "creature") {
    const head = h * 0.1;
    const width = h * 0.13;
    const torso = new Mesh(
      new CapsuleGeometry(width, Math.max(h - 2 * head - 2 * width, 0.01), 6, 16),
      material,
    );
    torso.position.y = (h - 2 * head) / 2;
    const face = new Mesh(new SphereGeometry(head, 20, 14), material);
    face.position.y = h - head;
    const nose = new Mesh(
      new ConeGeometry(head * 0.3, head * 0.7, 10),
      new MeshLambertMaterial({ color: GREY.edge }),
    );
    nose.rotation.x = Math.PI / 2;
    nose.position.set(0, h - head, head * 1.2);
    group.add(torso, face, nose);
  } else {
    const geometry = new BoxGeometry(h, h, h);
    const mesh = new Mesh(geometry, material);
    mesh.add(edges(geometry, GREY.edge));
    mesh.position.y = h / 2;
    group.add(mesh);
  }
  group.position.set(f.mark.x, f.mark.y, f.mark.z);
  group.rotation.y = f.turn;
  return group;
}

/** A name floating over the stage, always the same size on screen. */
function label(text: string, colour: string): Sprite {
  const scale = 4;
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d")!;
  const font = `600 ${13 * scale}px Inter, system-ui, sans-serif`;
  context.font = font;
  const width = Math.ceil(context.measureText(text).width) + 14 * scale;
  canvas.width = width;
  canvas.height = 22 * scale;
  context.font = font;
  context.fillStyle = "rgba(14,16,20,0.82)";
  context.beginPath();
  context.roundRect(0, 0, width, canvas.height, 6 * scale);
  context.fill();
  context.fillStyle = colour;
  context.textBaseline = "middle";
  context.textAlign = "center";
  context.fillText(text, width / 2, canvas.height / 2 + scale);
  const sprite = new Sprite(
    new SpriteMaterial({
      map: new CanvasTexture(canvas),
      depthTest: false,
      sizeAttenuation: false,
      transparent: true,
    }),
  );
  sprite.scale.set((0.042 * width) / canvas.height, 0.042, 1);
  sprite.renderOrder = 10;
  return sprite;
}

/** Where people may stand: a disc on the floor, a ball to take it by, its name. */
export function buildMark(m: StageMark, colour: string, chosen: boolean, occupied: boolean) {
  const group = new Group();
  const disc = new Mesh(
    new CircleGeometry(0.22, 32),
    new MeshBasicMaterial({ color: colour, transparent: true, opacity: chosen ? 0.95 : 0.6 }),
  );
  disc.rotation.x = -Math.PI / 2;
  disc.position.y = 0.012;
  const ball = new Mesh(
    new SphereGeometry(chosen ? 0.12 : 0.09, 20, 14),
    new MeshBasicMaterial({ color: colour }),
  );
  ball.position.y = 0.12;
  // A wider place to take it by than what is drawn.
  const handle = new Mesh(new SphereGeometry(0.26, 10, 8), new MeshBasicMaterial());
  handle.position.y = 0.15;
  (handle.material as Material).visible = false;
  group.add(disc, ball, handle);
  if (!occupied) {
    const name = label(m.name, chosen ? GREY.chosen : "#e6e9ee");
    name.position.y = 0.42;
    group.add(name);
  }
  group.position.set(m.x, m.y, m.z);
  group.userData.part = { kind: "mark", id: m.name } satisfies Part;
  return group;
}

export function buildName(text: string, x: number, y: number, z: number): Object3D {
  const sprite = label(text, "#ffffff");
  sprite.position.set(x, y, z);
  return sprite;
}

/** A camera on the stage: its body, and the pyramid of what it sees. */
export function buildCamera(c: StageCamera, aspect: string, colour: string, chosen: boolean) {
  const group = new Group();
  const eye = new PerspectiveCamera();
  eye.position.set(...(c.position as [number, number, number]));
  eye.lookAt(...(c.target as [number, number, number]));
  const [across, up] = halfAngles(c.lens_mm, aspect);
  const far = chosen ? 1.1 : 0.55;
  const [x, y] = [across * far, up * far];
  const o = [0, 0, 0];
  const corners = [
    [-x, y, -far],
    [x, y, -far],
    [x, -y, -far],
    [-x, -y, -far],
  ];
  const lines = corners.flatMap((corner, i) => [
    ...o,
    ...corner,
    ...corner,
    ...corners[(i + 1) % 4]!,
  ]);
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute(lines, 3));
  const cone = new LineSegments(geometry, new LineBasicMaterial({ color: colour }));
  const body = new Mesh(
    new BoxGeometry(0.16, 0.14, 0.24),
    new MeshBasicMaterial({ color: colour }),
  );
  body.position.z = 0.1;
  const handle = new Mesh(new SphereGeometry(0.28, 10, 8), new MeshBasicMaterial());
  (handle.material as Material).visible = false;
  group.add(cone, body, handle);
  group.position.copy(eye.position);
  group.quaternion.copy(eye.quaternion);
  group.userData.part = { kind: "camera", id: c.id } satisfies Part;
  return group;
}

export function buildLights(): Object3D {
  const group = new Group();
  const sun = new DirectionalLight("#ffffff", 1.7);
  sun.position.set(3, 8, 6);
  group.add(new AmbientLight("#ffffff", 1.5), sun);
  return group;
}

export const SKY = GREY.sky;

/** Frees what the graphics card holds of these objects. */
export function release(object: Object3D) {
  object.traverse((o) => {
    const mesh = o as Partial<Mesh>;
    mesh.geometry?.dispose();
    for (const m of [mesh.material].flat()) {
      const map = (m as { map?: { dispose(): void } | null } | undefined)?.map;
      map?.dispose();
      m?.dispose();
    }
  });
}

/** Aims a three.js camera as a camera of the stage. */
export function aim(eye: PerspectiveCamera, camera: StageCamera, aspect: string) {
  eye.fov = fieldOfView(camera.lens_mm, aspect);
  eye.aspect = ratioOf(aspect);
  eye.near = 0.05;
  eye.far = 300;
  eye.position.set(...(camera.position as [number, number, number]));
  eye.lookAt(...(camera.target as [number, number, number]));
  eye.updateProjectionMatrix();
}

/** The size of a view, long side 1280 (docs/plan.md 17.12: 720 × 1280). */
export function viewSize(aspect: string): [number, number] {
  const ratio = ratioOf(aspect);
  const short = Math.round((1280 * Math.min(ratio, 1 / ratio)) / 2) * 2;
  return ratio >= 1 ? [1280, ratio === 1 ? 1280 : short] : [short, 1280];
}

/** What a camera sees of the grey model, as a PNG: no name, no mark, no other camera. */
export async function renderView(
  scenery: StageContent["scenery"],
  people: readonly Standing[],
  camera: StageCamera,
  aspect: string,
): Promise<Blob> {
  const [width, height] = viewSize(aspect);
  const renderer = new WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  const scene = new Scene();
  scene.background = new Color(SKY);
  scene.add(buildLights(), buildScenery(scenery), ...people.map(buildFigure));
  try {
    renderer.setPixelRatio(1);
    renderer.setSize(width, height, false);
    const eye = new PerspectiveCamera();
    aim(eye, camera, aspect);
    renderer.render(scene, eye);
    const blob = await new Promise<Blob | null>((done) =>
      renderer.domElement.toBlob(done, "image/png"),
    );
    if (!blob) throw new Error("empty picture");
    return blob;
  } finally {
    release(scene);
    renderer.dispose();
    renderer.forceContextLoss();
  }
}
