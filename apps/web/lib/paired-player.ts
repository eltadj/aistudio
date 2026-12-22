/**
 * One player for one or two videos (L2-04). The longest leads; the other is nudged back on
 * each frame shown while they play (`catchUp`), and both are put on the same frame when they
 * stop (`settleOn`). A video that ends first holds its last frame.
 */
import { catchUp, settleOn } from "./compare";
import { frameAt } from "./media";

/** A video element that tells when a new frame is on screen, where the browser can. */
export type FrameCallbackVideo = HTMLVideoElement & {
  requestVideoFrameCallback?: (
    callback: (now: number, metadata: { mediaTime: number }) => void,
  ) => number;
  cancelVideoFrameCallback?: (handle: number) => void;
};

export interface PairedState {
  playing: boolean;
  /** The time of the frame each shows, in seconds. */
  times: readonly [number, number];
  durations: readonly [number, number];
  /** Where the player is, set as soon as a seek is asked: a slider that waited for the frame
   * would jump back and send its old position again. */
  position: number;
}

const with0or1 = <T>(was: readonly [T, T], index: number, value: T): readonly [T, T] =>
  index === 0 ? [value, was[1]] : [was[0], value];

export class PairedPlayer {
  private nodes: [FrameCallbackVideo | null, FrameCallbackVideo | null] = [null, null];
  private listeners = new Set<() => void>();
  private state: PairedState;

  constructor(
    private readonly fps: readonly [number, number],
    durations: readonly [number, number],
  ) {
    this.state = { playing: false, times: [0, 0], durations, position: 0 };
  }

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };
  readonly getState = () => this.state;

  private set(patch: Partial<PairedState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((l) => l());
  }

  /** 0 when A leads, 1 when B is the longest. */
  static leader({ durations }: Pick<PairedState, "durations">): 0 | 1 {
    return durations[1] > durations[0] + 1e-3 ? 1 : 0;
  }

  private pair() {
    const [x, y] = this.nodes;
    const index = PairedPlayer.leader(this.state);
    const lead = index === 0 ? (x ?? y) : (y ?? x);
    return { lead, other: lead === x ? y : x, fps: this.fps[index] };
  }

  readonly seek = (time: number) => {
    const { lead, other, fps } = this.pair();
    if (!lead?.duration) return;
    const at = settleOn(Math.max(0, time), fps, lead.duration);
    lead.currentTime = at;
    if (other?.duration) {
      other.playbackRate = 1;
      other.currentTime = Math.min(at, settleOn(Infinity, fps, other.duration));
    }
    this.set({ position: at });
  };

  readonly pause = () => {
    const { lead, other } = this.pair();
    if (!lead) return;
    lead.pause();
    other?.pause();
    this.seek(lead.currentTime);
  };

  readonly play = () => {
    const { lead, other, fps } = this.pair();
    if (!lead) return;
    if (lead.ended || lead.currentTime >= lead.duration - 1 / fps) this.seek(0);
    else if (other) other.currentTime = Math.min(lead.currentTime, other.duration || Infinity);
    lead.play().catch(() => {});
    other?.play().catch(() => {});
  };

  readonly toggle = () => {
    if (this.pair().lead?.paused === false) this.pause();
    else this.play();
  };

  readonly step = (frames: number) => {
    const { lead, other, fps } = this.pair();
    if (!lead) return;
    lead.pause();
    other?.pause();
    this.seek((frameAt(lead.currentTime, fps) + frames + 0.5) / fps);
  };

  /** Brings the other video back to the leader's clock, on a frame of the leader. */
  private follow(node: FrameCallbackVideo) {
    const { lead, other, fps } = this.pair();
    if (node !== lead || !other || lead.paused || other.seeking || other.readyState < 3) return;
    if (lead.currentTime >= other.duration - 1 / fps) return;
    const { rate, jump } = catchUp(lead.currentTime, other.currentTime, fps);
    if (other.playbackRate !== rate) other.playbackRate = rate;
    if (jump) other.currentTime = lead.currentTime;
    if (other.paused) other.play().catch(() => {});
  }

  /** The `ref` of one of the videos; returns what detaches it. */
  attach(index: 0 | 1, node: FrameCallbackVideo): () => void {
    this.nodes[index] = node;
    const show = (time: number) =>
      this.set({
        times: with0or1(this.state.times, index, time),
        ...(node === this.pair().lead && !node.seeking && { position: time }),
      });
    const exact = typeof node.requestVideoFrameCallback === "function";
    let handle = 0;
    const onFrame = (_: number, metadata: { mediaTime: number }) => {
      show(metadata.mediaTime);
      this.follow(node);
      handle = node.requestVideoFrameCallback!(onFrame);
    };
    if (exact) handle = node.requestVideoFrameCallback!(onFrame);
    const on = {
      timeupdate: () => {
        if (exact) return;
        show(node.currentTime);
        this.follow(node);
      },
      seeked: () => show(node.currentTime),
      loadedmetadata: () =>
        this.set({ durations: with0or1(this.state.durations, index, node.duration) }),
      play: () => this.onState(node),
      pause: () => this.onState(node),
      ended: () => {
        if (node === this.pair().lead) this.pause();
      },
    };
    const events = Object.entries(on);
    events.forEach(([name, listener]) => node.addEventListener(name, listener));
    if (node.readyState >= 1) on.loadedmetadata();
    return () => {
      node.cancelVideoFrameCallback?.(handle);
      events.forEach(([name, listener]) => node.removeEventListener(name, listener));
      this.nodes[index] = null;
    };
  }

  private onState(node: FrameCallbackVideo) {
    if (node === this.pair().lead) this.set({ playing: !node.paused && !node.ended });
  }
}
