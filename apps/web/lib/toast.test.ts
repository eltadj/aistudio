import { describe, expect, it } from "vitest";
import { MAX_TOASTS, createToastStore } from "./toast";

describe("toasts", () => {
  it("keeps the latest few, in order, and dismisses one by id", () => {
    const store = createToastStore();
    const ids = ["a", "b", "c", "d"].map((m) => store.getState().push(m));
    expect(store.getState().toasts.map((t) => t.message)).toEqual(["b", "c", "d"]);
    expect(store.getState().toasts).toHaveLength(MAX_TOASTS);
    store.getState().dismiss(ids[2]!);
    expect(store.getState().toasts.map((t) => t.message)).toEqual(["b", "d"]);
    expect(store.getState().toasts[0]!.tone).toBe("success");
  });

  it("gives each toast its own id", () => {
    const store = createToastStore();
    const a = store.getState().push("x", "info");
    const b = store.getState().push("x");
    expect(a).not.toBe(b);
    expect(store.getState().toasts.map((t) => t.tone)).toEqual(["info", "success"]);
  });
});
