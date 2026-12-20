"use client";

import { CheckCircle2, Info, X } from "lucide-react";
import { useEffect } from "react";
import { useStore } from "zustand";
import { TOAST_MS, type Toast, toastStore } from "@/lib/toast";
import { cn } from "@/lib/utils";

function ToastItem({ toast, onDismiss }: { toast: Toast; onDismiss: () => void }) {
  useEffect(() => {
    const timer = window.setTimeout(onDismiss, TOAST_MS);
    return () => window.clearTimeout(timer);
  }, [onDismiss]);
  const Icon = toast.tone === "success" ? CheckCircle2 : Info;
  return (
    <li
      data-testid="toast"
      data-tone={toast.tone}
      className="pointer-events-auto flex items-center gap-2 rounded-card border border-line bg-raised py-2 pr-2 pl-3 text-sm text-ink shadow-lg"
    >
      <Icon
        aria-hidden="true"
        className={cn(
          "size-4 shrink-0",
          toast.tone === "success" ? "text-approved" : "text-ink-muted",
        )}
      />
      <span className="min-w-0 flex-1">{toast.message}</span>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Fermer la notification"
        className="rounded p-1 text-ink-muted hover:bg-panel hover:text-ink"
      >
        <X aria-hidden="true" className="size-3.5" />
      </button>
    </li>
  );
}

/** The toasts, newest last; each one goes away after `TOAST_MS` or on its close button. */
export function ToastList({
  toasts,
  onDismiss,
}: {
  toasts: readonly Toast[];
  onDismiss: (id: number) => void;
}) {
  return (
    <ul className="flex flex-col gap-2">
      {toasts.map((t) => (
        <ToastItem key={t.id} toast={t} onDismiss={() => onDismiss(t.id)} />
      ))}
    </ul>
  );
}

/**
 * Where toasts show (bottom right, above the page). A live region: screen readers read each
 * new one without moving the focus.
 */
export function Toaster({ store = toastStore }: { store?: typeof toastStore }) {
  const toasts = useStore(store, (s) => s.toasts);
  const dismiss = useStore(store, (s) => s.dismiss);
  return (
    <div
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed right-4 bottom-4 z-50 w-80 max-w-[calc(100vw-2rem)]"
    >
      <ToastList toasts={toasts} onDismiss={dismiss} />
    </div>
  );
}
