"use client";

import { type Editor, Extension, Node, mergeAttributes } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Mention from "@tiptap/extension-mention";
import Paragraph from "@tiptap/extension-paragraph";
import Text from "@tiptap/extension-text";
import { Placeholder, UndoRedo } from "@tiptap/extensions";
import {
  EditorContent,
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
  useEditor,
} from "@tiptap/react";
import type { SuggestionKeyDownProps, SuggestionProps } from "@tiptap/suggestion";
import type { PromptDoc } from "@studio/ts-types/ir";
import { type Ref, useCallback, useEffect, useId, useImperativeHandle, useState } from "react";
import { MentionPill, type MentionEntity } from "@/components/studio/mention-pill";
import {
  MENTION_NODE,
  type MentionAttrs,
  REF_NODE,
  emptyPromptDoc,
  fromPromptDoc,
  toPromptDoc,
} from "@/lib/prompt-doc";
import { cn } from "@/lib/utils";
import { MentionMenu, type MentionMenuState } from "./mention-menu";
import { type MentionSource, useMentionSource } from "./mention-source";

export interface PromptEditorHandle {
  focus: () => void;
  clear: () => void;
  insertMention: (entity: MentionEntity) => void;
  /** Adds words at the end and leaves the cursor after them. */
  insertText: (text: string) => void;
  getPromptDoc: () => PromptDoc;
}

/** A mention in the editor: the entity's current name, bound to its id. */
function MentionNodeView({ node }: NodeViewProps) {
  const attrs = node.attrs as MentionAttrs;
  const current = useMentionSource().useCurrent(attrs.id);
  return (
    <NodeViewWrapper as="span" className="mx-px" data-mention-id={attrs.id}>
      <MentionPill entity={current ?? { id: attrs.id, name: attrs.label }} focusable={false} />
    </NodeViewWrapper>
  );
}

/** "This image", dropped inside the text (`RefSegment`). */
const PromptRef = Node.create({
  name: REF_NODE,
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  addAttributes() {
    return {
      assetId: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-asset-id"),
        renderHTML: (attrs) => ({ "data-asset-id": attrs.assetId }),
      },
    };
  },
  parseHTML() {
    return [{ tag: "span[data-prompt-ref]" }];
  },
  renderHTML({ HTMLAttributes }) {
    return [
      "span",
      mergeAttributes(HTMLAttributes, {
        "data-prompt-ref": "",
        class:
          "mx-px inline-flex h-6 items-center rounded-chip border border-line-strong bg-overlay px-1.5 align-middle text-xs text-ink-muted",
      }),
      "image",
    ];
  },
  renderText: () => "[image]",
});

interface Live {
  source: MentionSource;
  onChange?: (prompt: PromptDoc) => void;
  onSubmit?: (prompt: PromptDoc) => void;
  language: string;
  placeholder: string;
  menu: MentionMenuState | null;
  active: number;
  setMenu: (menu: MentionMenuState | null) => void;
  setActive: (update: number | ((i: number) => number)) => void;
}

/**
 * The component's latest values, kept in the editor's storage. The editor outlives renders
 * (and React's strict mode renders twice), so its callbacks never close over a render.
 */
const PromptBridge = Extension.create<unknown, { live: Live | null }>({
  name: "promptBridge",
  addStorage() {
    return { live: null };
  },
});

function storage(editor: Editor): { live: Live | null } {
  return (editor.storage as unknown as Record<string, { live: Live | null }>).promptBridge!;
}

function bridge(editor: Editor | null): Live | null {
  return editor ? storage(editor).live : null;
}

function chooseIn(live: Live, index: number) {
  const entity = live.menu?.items[index];
  if (live.menu && entity) {
    live.menu.command({ id: entity.id, label: entity.name, slug: entity.slug ?? "" });
  }
}

/** Keys while the picker is open: arrows move, `Entrée` or `Tab` insert, `Échap` closes. */
function onMenuKey(live: Live | null, { event }: SuggestionKeyDownProps): boolean {
  const state = live?.menu;
  if (!live || !state) return false;
  const count = state.items.length;
  if (event.key === "Escape") {
    live.setMenu(null);
    return true;
  }
  if (count === 0) {
    // Still searching: `Entrée` waits for the list instead of breaking the line.
    return state.loading && (event.key === "Enter" || event.key === "Tab");
  }
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    const step = event.key === "ArrowDown" ? 1 : -1;
    live.setActive((i) => (i + step + count) % count);
    return true;
  }
  if (event.key === "Enter" || event.key === "Tab") {
    chooseIn(live, live.active);
    return true;
  }
  return false;
}

const EXTENSIONS = (placeholder: string) => [
  Document,
  Paragraph,
  Text,
  UndoRedo,
  // Read at each rendering: the composer changes it with the medium (L1-11).
  Placeholder.configure({
    placeholder: ({ editor }) => storage(editor).live?.placeholder ?? placeholder,
  }),
  PromptRef,
  PromptBridge,
  Mention.extend({
    addAttributes() {
      return {
        ...this.parent?.(),
        slug: {
          default: "",
          parseHTML: (el: HTMLElement) => el.getAttribute("data-slug") ?? "",
          renderHTML: (attrs: Record<string, unknown>) => ({ "data-slug": attrs.slug }),
        },
      };
    },
    addNodeView() {
      return ReactNodeViewRenderer(MentionNodeView, { as: "span" });
    },
  }).configure({
    renderText: ({ node }) => `@${String(node.attrs.label)}`,
    suggestion: {
      char: "@",
      allowSpaces: false,
      items: async ({ query, signal, editor }) =>
        (await bridge(editor)?.source.suggest(query, signal)) ?? [],
      render: () => {
        let editor: Editor | null = null;
        const show = (props: SuggestionProps<MentionEntity, MentionAttrs>) => {
          editor = props.editor;
          const live = bridge(editor);
          // The answer to the same search may come twice: the choice under way stays.
          if (live?.menu?.query !== props.query) live?.setActive(0);
          live?.setMenu({
            query: props.query,
            items: props.items,
            loading: props.loading,
            rect: props.clientRect?.() ?? null,
            command: props.command,
          });
        };
        return {
          onStart: show,
          onUpdate: show,
          onExit: (props) => bridge(props.editor)?.setMenu(null),
          onKeyDown: (props) => onMenuKey(bridge(editor), props),
        };
      },
    },
  }),
  Extension.create({
    name: "submit",
    addKeyboardShortcuts() {
      return {
        "Mod-Enter": () => {
          const live = bridge(this.editor);
          if (!live?.onSubmit) return false;
          live.onSubmit(toPromptDoc(this.editor.getJSON(), live.language));
          return true;
        },
      };
    },
  }),
];

/**
 * Prompt editor (docs/plan.md 17.13): TipTap with mentions, serialised as a `PromptDoc`.
 * `@` opens the picker (arrows, `Entrée` or `Tab` to insert, `Échap` to close); the inserted
 * pill holds the entity id and shows its current name. Cmd/Ctrl + `Entrée` submits.
 */
export function PromptEditor({
  label,
  placeholder,
  initial,
  language = "en",
  onChange,
  onSubmit,
  disabled = false,
  pendingMention = null,
  onMentionInserted,
  compact = false,
  className,
  ref,
}: {
  /** Accessible name of the text box. */
  label: string;
  placeholder?: string;
  initial?: PromptDoc;
  language?: string;
  onChange?: (prompt: PromptDoc) => void;
  onSubmit?: (prompt: PromptDoc) => void;
  disabled?: boolean;
  /** An entity to mention as soon as the editor is ready (chosen in the ⌘K palette). */
  pendingMention?: MentionEntity | null;
  onMentionInserted?: () => void;
  /** One line high until more is written. */
  compact?: boolean;
  className?: string;
  ref?: Ref<PromptEditorHandle>;
}) {
  const source = useMentionSource();
  const listId = useId();
  const [menu, setMenu] = useState<MentionMenuState | null>(null);
  const [active, setActive] = useState(0);

  const editor = useEditor({
    immediatelyRender: false,
    editable: !disabled,
    content: fromPromptDoc(initial ?? emptyPromptDoc(language)),
    editorProps: {
      attributes: {
        role: "textbox",
        "aria-multiline": "true",
        "aria-label": label,
        "aria-autocomplete": "list",
        "data-testid": "prompt-editor",
        class: cn(
          "w-full px-3 py-2 text-sm break-words whitespace-pre-wrap text-ink outline-none",
          compact ? "min-h-9" : "min-h-16",
        ),
      },
    },
    extensions: EXTENSIONS(placeholder ?? ""),
    onUpdate: ({ editor: e }) => {
      const live = bridge(e);
      live?.onChange?.(toPromptDoc(e.getJSON(), live.language));
    },
  });

  // The editor is built once: its callbacks read the latest values from its own storage.
  useEffect(() => {
    if (!editor) return;
    const before = storage(editor).live?.placeholder;
    storage(editor).live = {
      source,
      onChange,
      onSubmit,
      language,
      placeholder: placeholder ?? "",
      menu,
      active,
      setMenu,
      setActive,
    };
    // A new placeholder shows at the next rendering of the view: ask for one.
    if (before !== undefined && before !== placeholder && !editor.isDestroyed)
      editor.view.dispatch(editor.state.tr);
  }, [editor, source, onChange, onSubmit, language, placeholder, menu, active]);

  // The universe may become known after `@` was typed: search again with it.
  const query = menu?.query;
  const universeId = source.universeId;
  useEffect(() => {
    if (query === undefined || !universeId) return;
    const controller = new AbortController();
    source
      .suggest(query, controller.signal)
      .then((items) =>
        setMenu((m) => (m && m.query === query ? { ...m, items, loading: false } : m)),
      )
      .catch(() => undefined);
    return () => controller.abort();
    // Only a new universe asks again; typing already does.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [universeId]);

  const choose = useCallback(
    (index: number) => {
      const entity = menu?.items[index];
      if (menu && entity) {
        menu.command({ id: entity.id, label: entity.name, slug: entity.slug ?? "" });
      }
    },
    [menu],
  );

  useEffect(() => {
    editor?.setEditable(!disabled);
  }, [editor, disabled]);

  // The open list and its active option, for screen readers.
  useEffect(() => {
    const dom = editor?.view.dom;
    if (!dom) return;
    if (menu && menu.items.length > 0) {
      dom.setAttribute("aria-controls", listId);
      dom.setAttribute("aria-activedescendant", `${listId}-${active}`);
    } else {
      dom.removeAttribute("aria-controls");
      dom.removeAttribute("aria-activedescendant");
    }
  }, [editor, menu, active, listId]);

  const insertMention = useCallback(
    (entity: MentionEntity) => {
      if (!editor) return;
      const attrs: MentionAttrs = { id: entity.id, label: entity.name, slug: entity.slug ?? "" };
      editor
        .chain()
        .focus("end")
        .insertContent([
          { type: MENTION_NODE, attrs },
          { type: "text", text: " " },
        ])
        .run();
    },
    [editor],
  );

  useEffect(() => {
    if (!editor || !pendingMention) return;
    insertMention(pendingMention);
    onMentionInserted?.();
  }, [editor, pendingMention, insertMention, onMentionInserted]);

  useImperativeHandle(
    ref,
    () => ({
      focus: () => editor?.commands.focus("end"),
      clear: () => editor?.commands.clearContent(true),
      insertMention,
      insertText: (text) =>
        editor
          ?.chain()
          .focus("end")
          .insertContent({ type: "text", text: editor.isEmpty ? text : ` ${text}` })
          .run(),
      getPromptDoc: () =>
        editor ? toPromptDoc(editor.getJSON(), language) : emptyPromptDoc(language),
    }),
    [editor, language, insertMention],
  );

  return (
    <div
      className={cn(
        "relative rounded-chip border border-line bg-raised focus-within:border-ink",
        disabled && "opacity-60",
        className,
      )}
      data-slot="prompt-editor"
    >
      <EditorContent editor={editor} />
      {menu && (
        <MentionMenu
          id={listId}
          state={menu}
          active={active}
          onHover={setActive}
          onChoose={choose}
          noUniverse={!source.universeId && !source.pending}
          waiting={!source.universeId && Boolean(source.pending)}
        />
      )}
    </div>
  );
}
