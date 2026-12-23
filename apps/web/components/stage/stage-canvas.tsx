"use client";

import { Canvas, type ThreeEvent, useThree } from "@react-three/fiber";
import { useEffect, useRef } from "react";
import {
  Color,
  type Group,
  type Object3D,
  type PerspectiveCamera,
  Plane,
  Raycaster,
  Vector2,
  Vector3,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import {
  type Part,
  type Point,
  type StageCamera,
  type StageContent,
  type StageFigure,
  type StageMark,
  snap,
  tidy,
} from "@/lib/stage";
import {
  SKY,
  aim,
  buildCamera,
  buildFigure,
  buildLights,
  buildMark,
  buildName,
  buildScenery,
  partOf,
  release,
  standingOf,
} from "@/lib/stage-3d";

const MARK = "#338ced";
const CAMERA = "#d28e05";

/** An object of three.js built by `stage-3d`, made again and the old one freed when `from`
 * changes. */
function Built({ build, from }: { build: () => Object3D; from: unknown }) {
  const holder = useRef<Group>(null);
  const making = useRef(build);
  const invalidate = useThree((s) => s.invalidate);
  const key = JSON.stringify(from);
  useEffect(() => {
    making.current = build;
  });
  useEffect(() => {
    const group = holder.current;
    if (!group) return;
    const object = making.current();
    group.add(object);
    invalidate();
    return () => {
      group.remove(object);
      release(object);
    };
  }, [key, invalidate]);
  return <group ref={holder} />;
}

/** Orbiting around the room, by drag and wheel; free of any drag of an object. */
function Orbit({
  target,
  enabled,
  maxPolar = Math.PI / 2 - 0.02,
  onEnd,
}: {
  target: Point;
  enabled: boolean;
  maxPolar?: number;
  onEnd?: (position: Point, target: Point) => void;
}) {
  const { camera, gl, invalidate } = useThree();
  const controls = useRef<OrbitControls | null>(null);
  const ended = useRef(onEnd);
  useEffect(() => {
    ended.current = onEnd;
  });
  useEffect(() => {
    const made = new OrbitControls(camera, gl.domElement);
    made.maxPolarAngle = maxPolar;
    made.minDistance = 0.4;
    made.maxDistance = 60;
    made.addEventListener("change", () => invalidate());
    made.addEventListener("end", () =>
      ended.current?.(
        camera.position.toArray().map(tidy) as Point,
        made.target.toArray().map(tidy) as Point,
      ),
    );
    controls.current = made;
    return () => made.dispose();
  }, [camera, gl, invalidate, maxPolar]);
  const [x, y, z] = target;
  useEffect(() => {
    if (!controls.current) return;
    controls.current.target.set(x, y, z);
    controls.current.update();
    invalidate();
  }, [x, y, z, invalidate]);
  useEffect(() => {
    if (controls.current) controls.current.enabled = enabled;
  }, [enabled]);
  return null;
}

/** Slides a mark, a piece of furniture or a camera on the floor, wherever the pointer goes. */
function Dragging({
  part,
  height,
  onMove,
  onDone,
}: {
  part: Part | null;
  height: number;
  onMove: (part: Part, x: number, z: number) => void;
  onDone: () => void;
}) {
  const { camera, gl } = useThree();
  useEffect(() => {
    if (!part) return;
    const ray = new Raycaster();
    const floor = new Plane(new Vector3(0, 1, 0), -height);
    const move = (event: PointerEvent) => {
      const box = gl.domElement.getBoundingClientRect();
      ray.setFromCamera(
        new Vector2(
          ((event.clientX - box.left) / box.width) * 2 - 1,
          -((event.clientY - box.top) / box.height) * 2 + 1,
        ),
        camera,
      );
      const at = ray.ray.intersectPlane(floor, new Vector3());
      if (at && Math.hypot(at.x, at.z) < 60) onMove(part, tidy(snap(at.x)), tidy(snap(at.z)));
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", onDone);
    window.addEventListener("pointercancel", onDone);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", onDone);
      window.removeEventListener("pointercancel", onDone);
    };
  }, [part, height, camera, gl, onMove, onDone]);
  return null;
}

export type Standee = { figure: StageFigure; mark: StageMark };

/** The people of a shot, on their marks. */
function People({
  people,
  camera,
  named,
}: {
  people: readonly Standee[];
  camera: StageCamera | null;
  named: boolean;
}) {
  return people.map(({ figure, mark }) => (
    <group key={figure.entity_id}>
      <Built
        build={() => buildFigure(standingOf(figure, mark, camera))}
        from={[
          figure.height_m,
          figure.colour,
          figure.facing,
          mark.x,
          mark.y,
          mark.z,
          camera?.position[0],
          camera?.position[2],
        ]}
      />
      {named && (
        <Built
          build={() => buildName(figure.name, mark.x, mark.y + figure.height_m + 0.2, mark.z)}
          from={[figure.name, figure.height_m, mark.x, mark.y, mark.z]}
        />
      )}
    </group>
  ));
}

const positionOf = (content: StageContent, part: Part | null): number => {
  if (part?.kind === "camera") {
    return content.cameras.find((c) => c.id === part.id)?.position[1] ?? 0;
  }
  if (part?.kind === "mark") return content.marks.find((m) => m.name === part.id)?.y ?? 0;
  return content.scenery.blocks.find((b) => b.id === part?.id)?.y ?? 0;
};

/** The whole stage, from above: marks, furniture and cameras are taken and moved by hand. */
export function StageOverview({
  content,
  people,
  aspect,
  camera,
  chosen,
  held,
  onChoose,
  onHold,
  onMove,
  onDone,
}: {
  content: StageContent;
  people: readonly Standee[];
  aspect: string;
  /** The camera of the shot, placed or only offered. */
  camera: StageCamera | null;
  chosen: Part | null;
  /** What is being dragged. */
  held: Part | null;
  onChoose: (part: Part | null) => void;
  onHold: (part: Part) => void;
  onMove: (part: Part, x: number, z: number) => void;
  onDone: () => void;
}) {
  const { width, depth, height } = content.scenery.room;
  const far = Math.max(width, depth) * 0.95 + 2;
  const taken = new Set(people.map(({ mark }) => mark.name));
  const cameras =
    camera && !content.cameras.some((c) => c.id === camera.id)
      ? [...content.cameras, camera]
      : content.cameras;
  const grab = (event: ThreeEvent<PointerEvent>) => {
    const part = partOf(event.object);
    if (!part) return;
    event.stopPropagation();
    onChoose(part);
    onHold(part);
  };
  return (
    <Canvas
      frameloop="demand"
      camera={{ position: [far * 0.55, far * 0.62, far * 0.95], fov: 42, near: 0.1, far: 300 }}
      scene={{ background: new Color("#181b22") }}
      onPointerMissed={() => onChoose(null)}
      aria-label="Le plateau vu d’en haut : glissez un repère, un meuble ou une caméra"
      role="img"
      data-testid="stage-overview"
    >
      <Built build={buildLights} from={[]} />
      <group onPointerDown={grab}>
        <Built
          build={() => buildScenery(content.scenery, chosen)}
          from={[content.scenery, chosen?.kind === "block" ? chosen.id : null]}
        />
        {content.marks.map((m) => {
          const on = chosen?.kind === "mark" && chosen.id === m.name;
          const occupied = taken.has(m.name);
          return (
            <Built
              key={m.name}
              build={() => buildMark(m, MARK, on, occupied)}
              from={[m, on, occupied]}
            />
          );
        })}
        {cameras.map((c) => {
          const on = c.id === camera?.id || (chosen?.kind === "camera" && chosen.id === c.id);
          return (
            <Built
              key={c.id}
              build={() => buildCamera(c, aspect, on ? CAMERA : "#6d7584", on)}
              from={[c, on, aspect]}
            />
          );
        })}
      </group>
      <People people={people} camera={camera} named />
      <Orbit target={[0, height * 0.25, 0]} enabled={held === null} />
      <Dragging part={held} height={positionOf(content, held)} onMove={onMove} onDone={onDone} />
    </Canvas>
  );
}

/** Follows the camera of the stage while nobody drags the picture. */
function Aim({ camera, aspect }: { camera: StageCamera; aspect: string }) {
  const { camera: eye, size, invalidate } = useThree();
  useEffect(() => {
    aim(eye as PerspectiveCamera, camera, aspect);
    invalidate();
  }, [eye, camera, aspect, size, invalidate]);
  return null;
}

/** Through the lens: the very picture the shot will be drawn on. Dragging it turns around what
 * the camera looks at. */
export function StageLens({
  content,
  people,
  aspect,
  camera,
  onAim,
}: {
  content: StageContent;
  people: readonly Standee[];
  aspect: string;
  camera: StageCamera;
  onAim?: (position: Point, target: Point) => void;
}) {
  return (
    <Canvas
      frameloop="demand"
      camera={{ manual: true } as never}
      scene={{ background: new Color(SKY) }}
      aria-label="Ce que voit la caméra du plan"
      role="img"
      data-testid="stage-lens"
    >
      <Built build={buildLights} from={[]} />
      <Built build={() => buildScenery(content.scenery)} from={[content.scenery]} />
      <People people={people} camera={camera} named={false} />
      <Aim camera={camera} aspect={aspect} />
      {onAim && (
        <Orbit target={camera.target as Point} enabled maxPolar={Math.PI - 0.02} onEnd={onAim} />
      )}
    </Canvas>
  );
}
