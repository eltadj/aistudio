"use client";

import { AddReference } from "@/components/capsule/add-reference";
import { useViewerStore } from "@/lib/viewer";
import { Viewer } from "./viewer";

/** The viewer any media of the studio opens (ST-18), mounted once in the frame. Every stored
 * image can be added to the references from it (ST-19), after the opener's own actions. */
export function GlobalViewer() {
  const { items, index, actions, compareWith, zoning, setIndex, close } = useViewerStore();
  return (
    <Viewer
      items={items}
      index={index}
      onIndexChange={setIndex}
      onClose={close}
      compareWith={compareWith}
      zoning={zoning}
      actions={(item) => (
        <>
          {actions?.(item, close)}
          <AddReference media={item} />
        </>
      )}
    />
  );
}
