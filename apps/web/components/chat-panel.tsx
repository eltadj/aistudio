/** Permanent chat with the showrunner (docs/plan.md, section 17). Wired in ticket M5-06. */
export function ChatPanel() {
  return (
    <aside
      aria-label="Chat du showrunner"
      data-testid="chat-panel"
      className="flex h-full flex-col border-l border-neutral-800 bg-neutral-900/40"
    >
      <header className="border-b border-neutral-800 px-4 py-3">
        <h2 className="text-sm font-semibold">Showrunner</h2>
        <p className="text-xs text-neutral-500">Contexte : aucune sélection</p>
      </header>
      <div className="flex-1 overflow-y-auto p-4 text-sm text-neutral-500">
        Aucun message pour l&apos;instant.
      </div>
      <form className="border-t border-neutral-800 p-3">
        <textarea
          disabled
          rows={3}
          placeholder="Le chat avec le showrunner arrive au jalon M5."
          className="w-full resize-none rounded-md border border-neutral-800 bg-neutral-950 px-3 py-2 text-sm text-neutral-400 placeholder:text-neutral-600"
        />
      </form>
    </aside>
  );
}
