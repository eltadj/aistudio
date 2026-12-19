"use client";

import type { CSSProperties } from "react";
import { createPortal } from "react-dom";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import type { MentionEntity } from "@/components/studio/mention-pill";
import { Thumb } from "@/components/studio/thumb";
import { ENTITY_KIND_LABELS } from "@/lib/entity";
import type { MentionAttrs } from "@/lib/prompt-doc";

export interface MentionMenuState {
  query: string;
  items: MentionEntity[];
  loading: boolean;
  /** Where the `@` is on screen. */
  rect: DOMRect | null;
  command: (attrs: MentionAttrs) => void;
}

const MENU_HEIGHT = 288; // max-h-72
const GAP = 4;

/**
 * The `@` picker (docs/plan.md 17.5, S20): thumbnail at its real ratio, name, kind and
 * lifecycle. The caret stays in the editor, which drives the list (aria-activedescendant).
 */
export function MentionMenu({
  id,
  state,
  active,
  onHover,
  onChoose,
  noUniverse,
  waiting = false,
  inline = false,
}: {
  id: string;
  state: MentionMenuState;
  active: number;
  onHover: (index: number) => void;
  onChoose: (index: number) => void;
  noUniverse: boolean;
  /** The universe is not known yet: the answer is coming. */
  waiting?: boolean;
  /** In the page flow rather than at the caret (component gallery). */
  inline?: boolean;
}) {
  const { rect } = state;
  if (!inline && (typeof document === "undefined" || !rect)) return null;
  let style: CSSProperties | undefined;
  if (!inline && rect) {
    // Below the caret, or above when the editor is at the bottom of the screen.
    const above = window.innerHeight - rect.bottom < MENU_HEIGHT + GAP && rect.top > MENU_HEIGHT;
    style = above
      ? { position: "fixed", left: rect.left, bottom: window.innerHeight - rect.top + GAP }
      : { position: "fixed", left: rect.left, top: rect.bottom + GAP };
  }
  const empty = noUniverse
    ? "Ouvrez un univers pour mentionner ses entités."
    : state.loading || waiting
      ? "Recherche…"
      : `Aucune entité pour « ${state.query} ».`;

  const menu = (
    <div
      data-testid="mention-menu"
      style={style}
      className="z-50 w-72 overflow-hidden rounded-card border border-line-strong bg-overlay shadow-lg"
    >
      {state.items.length === 0 ? (
        <p role="status" className="px-3 py-2 text-sm text-ink-muted">
          {empty}
        </p>
      ) : (
        <ul
          id={id}
          role="listbox"
          aria-label="Mentionner une entité"
          className="max-h-72 overflow-y-auto p-1"
        >
          {state.items.map((entity, index) => (
            <li
              key={entity.id}
              id={`${id}-${index}`}
              role="option"
              aria-selected={index === active}
              data-testid="mention-option"
              data-entity-id={entity.id}
              // Keep the caret in the editor: choose on mouse down, not on focus.
              onMouseDown={(event) => {
                event.preventDefault();
                onChoose(index);
              }}
              onMouseMove={() => index !== active && onHover(index)}
              className="flex cursor-pointer items-center gap-2 rounded-chip px-2 py-1.5 text-sm aria-selected:bg-raised"
            >
              <Thumb
                src={entity.thumbnailUrl}
                alt={`Vignette de ${entity.name}`}
                seed={entity.id}
                label={entity.name.charAt(0).toUpperCase()}
                rounded={entity.kind === "character" ? "rounded-full" : "rounded"}
                className="size-8 shrink-0 text-xs"
              />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium text-ink">{entity.name}</span>
                {entity.kind && (
                  <span className="block truncate text-xs text-ink-muted">
                    {ENTITY_KIND_LABELS[entity.kind]}
                  </span>
                )}
              </span>
              {entity.lifecycle && (
                <LifecycleBadge
                  lifecycle={entity.lifecycle}
                  capsuleVersion={entity.capsuleVersion}
                  size="mini"
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
  return inline ? menu : createPortal(menu, document.body);
}
