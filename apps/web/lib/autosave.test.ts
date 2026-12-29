import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Autosave } from "./autosave";
import { ApiError } from "./browser-api";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe("keeping what is made", () => {
  it("waits for a pause, then sends the last state only", async () => {
    const send = vi.fn(async (_: string, revision: number) => revision + 1);
    const saver = new Autosave(send, 3);
    saver.push("a");
    await vi.advanceTimersByTimeAsync(400);
    saver.push("b");
    expect(saver.state.getState().status).toBe("waiting");
    await vi.advanceTimersByTimeAsync(700);
    expect(send.mock.calls).toEqual([["b", 3]]);
    expect([saver.revision, saver.state.getState().status]).toEqual([4, "saved"]);
  });

  it("never sends two at a time: each starts from the answer of the one before", async () => {
    const send = vi.fn(
      (_: string, revision: number) =>
        new Promise<number>((done) => setTimeout(() => done(revision + 1), 1000)),
    );
    const saver = new Autosave(send, 0);
    saver.push("a");
    await vi.advanceTimersByTimeAsync(800);
    saver.push("b");
    const all = saver.flush();
    await vi.advanceTimersByTimeAsync(2000);
    expect(await all).toBe(2);
    expect(send.mock.calls).toEqual([
      ["a", 0],
      ["b", 1],
    ]);
  });

  it("says what failed and keeps it for the next try", async () => {
    const send = vi.fn().mockRejectedValueOnce(new Error("coupure")).mockResolvedValueOnce(1);
    const saver = new Autosave<string>(send, 0);
    saver.push("a");
    await vi.advanceTimersByTimeAsync(700);
    expect(saver.state.getState()).toEqual({ status: "failed", problem: "coupure" });
    expect(await saver.flush()).toBe(1);
    expect(send).toHaveBeenLastCalledWith("a", 0);
    expect(saver.state.getState().status).toBe("saved");
  });

  it("stops when somebody else changed it, until a copy is taken again", async () => {
    const stale = new ApiError(409, { code: "stale_revision", detail: "changé ailleurs" });
    const send = vi.fn().mockRejectedValueOnce(stale).mockResolvedValue(9);
    const saver = new Autosave<string>(send, 0);
    saver.push("a");
    await vi.advanceTimersByTimeAsync(700);
    saver.push("b");
    await vi.advanceTimersByTimeAsync(5000);
    expect(send).toHaveBeenCalledTimes(1);
    expect(saver.state.getState().status).toBe("stale");
    await expect(saver.flush()).rejects.toThrow("changé ailleurs");
    saver.restart(8);
    saver.push("c");
    await vi.advanceTimersByTimeAsync(700);
    expect(send).toHaveBeenLastCalledWith("c", 8);
  });
});
