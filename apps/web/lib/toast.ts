/**
 * Short notices (docs/plan.md 17.3, Notifications): « Arthur est au canon ». A toast says what
 * just happened and goes away by itself; anything that waits for a decision goes to the inbox
 * instead. One store for the whole console, so any screen can raise one.
 */
import { createStore } from "zustand/vanilla";

/** How long a toast stays, in milliseconds. */
export const TOAST_MS = 6000;
/** The most toasts shown at once: the oldest goes first. */
export const MAX_TOASTS = 3;

export type ToastTone = "success" | "info";

export interface Toast {
  id: number;
  message: string;
  tone: ToastTone;
}

export interface ToastState {
  toasts: Toast[];
  push: (message: string, tone?: ToastTone) => number;
  dismiss: (id: number) => void;
}

export function createToastStore() {
  let next = 1;
  return createStore<ToastState>()((set) => ({
    toasts: [],
    push: (message, tone = "success") => {
      const id = next++;
      set((s) => ({ toasts: [...s.toasts, { id, message, tone }].slice(-MAX_TOASTS) }));
      return id;
    },
    dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  }));
}

export const toastStore = createToastStore();

/** Raise a toast from anywhere (a mutation's onSuccess, a click). */
export function toast(message: string, tone: ToastTone = "success"): number {
  return toastStore.getState().push(message, tone);
}
