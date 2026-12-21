"use client";

import { useViewerStore } from "@/lib/viewer";
import { Viewer } from "./viewer";

/** The viewer any media of the studio opens (ST-18), mounted once in the frame. */
export function GlobalViewer() {
  const { items, index, actions, setIndex, close } = useViewerStore();
  return (
    <Viewer
      items={items}
      index={index}
      onIndexChange={setIndex}
      onClose={close}
      actions={actions ? (item) => actions(item, close) : undefined}
    />
  );
}
