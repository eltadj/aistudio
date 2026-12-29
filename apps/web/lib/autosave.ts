/**
 * Keeps what a person is making, a moment after each change, one request at a time (TM-03). The
 * server refuses what starts from an older copy than its own (`stale_revision`): it is said, and
 * nothing is overwritten.
 */
import { createStore } from "zustand/vanilla";
import { ApiError } from "./browser-api";

export type SaveStatus = "saved" | "waiting" | "saving" | "failed" | "stale";

export class Autosave<T> {
  readonly state = createStore<{ status: SaveStatus; problem: string | null }>()(() => ({
    status: "saved",
    problem: null,
  }));
  private next: { value: T } | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private running: Promise<void> | null = null;

  constructor(
    private readonly send: (value: T, revision: number) => Promise<number>,
    public revision: number,
    private readonly delay = 700,
  ) {}

  push(value: T): void {
    this.next = { value };
    const { status } = this.state.getState();
    if (status === "stale") return;
    if (status !== "saving") this.state.setState({ status: "waiting", problem: null });
    if (this.timer) clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.flush().catch(() => undefined), this.delay);
  }

  /** Everything is kept when it resolves; it rejects when it cannot be. */
  async flush(): Promise<number> {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    while (this.running || this.next) {
      if (this.state.getState().status === "stale") throw new Error(this.state.getState().problem!);
      if (this.running) await this.running.catch(() => undefined);
      else {
        const { value } = this.next!;
        this.next = null;
        this.running = this.keep(value).finally(() => (this.running = null));
        await this.running;
      }
    }
    return this.revision;
  }

  private async keep(value: T): Promise<void> {
    this.state.setState({ status: "saving", problem: null });
    try {
      this.revision = await this.send(value, this.revision);
    } catch (error) {
      const code =
        error instanceof ApiError && error.problem && typeof error.problem === "object"
          ? (error.problem as { code?: string }).code
          : undefined;
      this.next ??= { value };
      this.state.setState({
        status: code === "stale_revision" ? "stale" : "failed",
        problem: error instanceof Error ? error.message : String(error),
      });
      throw error;
    }
    this.state.setState({ status: this.next ? "waiting" : "saved" });
  }

  /** Another copy is on the table: what was not kept is forgotten. */
  restart(revision: number): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.next = null;
    this.revision = revision;
    this.state.setState({ status: "saved", problem: null });
  }
}
