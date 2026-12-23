"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useState } from "react";
import type { StageShot, StageView } from "@/lib/stage";

const StageEditor = dynamic(() => import("@/components/stage/stage-editor"), { ssr: false });

const MIRA = {
  entity_id: "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7c01",
  slug: "mira",
  name: "Mira",
  kind: "character",
  height_m: 1.45,
  colour: "#e76624",
};
const GUS = {
  entity_id: "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7c02",
  slug: "gus",
  name: "Gus",
  kind: "creature",
  height_m: 0.87,
  colour: "#00a888",
};

const shot = (ordinal: number, more: Partial<StageShot>): StageShot => ({
  id: `0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7d0${ordinal}`,
  key: `ep14.sh0${ordinal}`,
  episode_id: "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7e01",
  episode_number: 14,
  ordinal,
  aspect: "9:16",
  description: "Mira se penche vers Gus, qui attend devant la machine.",
  framing: "wide",
  pitch_deg: 0,
  lens_mm: 35,
  editable: true,
  figures: [
    { ...MIRA, mark: "Comptoir", facing: "camera" },
    { ...GUS, mark: "Machine 3", facing: "left" },
  ],
  view: null,
  ...more,
});

const VIEW: StageView = {
  bodies: [MIRA, GUS],
  shots: [
    shot(1, {
      view: {
        camera_id: "ep14.sh01",
        asset_id: "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7f01",
        fresh: true,
      },
    }),
    shot(2, {}),
    shot(3, {
      view: {
        camera_id: "ep14.sh03",
        asset_id: "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7f02",
        fresh: false,
      },
    }),
  ],
  stage: {
    id: "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7a01",
    entity_id: "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7a02",
    version: 1,
    scenery: {
      room: { width: 7, depth: 5, height: 2.8, walls: true },
      blocks: [-2.4, -1.6, -0.8].map((x, i) => ({
        id: `machine-${i + 1}`,
        name: `Machine ${i + 1}`,
        shape: "box" as const,
        x,
        y: 0,
        z: -2,
        width: 0.65,
        height: 0.9,
        depth: 0.65,
        turn_deg: 0,
      })),
    },
    marks: [
      { name: "Machine 3", x: -0.8, y: 0, z: -1.2 },
      { name: "Comptoir", x: 0.4, y: 0, z: -0.8 },
      { name: "Porte", x: 2.4, y: 0, z: 0.5 },
    ],
    cameras: [],
  },
};

/** The stage of a place, with a shot to frame (M9-01). What is changed here is not kept. */
export function StageDemo() {
  const [client] = useState(() => new QueryClient());
  const [picked, setPicked] = useState<string | null>(null);
  return (
    <QueryClientProvider client={client}>
      <StageEditor entityId="demo" view={VIEW} shotId={picked} onShot={setPicked} />
    </QueryClientProvider>
  );
}
