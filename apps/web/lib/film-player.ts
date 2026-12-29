/**
 * Plays the montage as it is now, before anything is made (TM-03): the files of its clips are
 * read once, their images drawn by `FilmScreen`, their sounds laid by the sound card's clock with
 * the levels the server will mix (`film.ts`). Every change is seen and heard at once.
 */
import { createStore } from "zustand/vanilla";
import {
  type EditSettings,
  type FilmEdit,
  type Lengths,
  type Said,
  type Shown,
  type Strip,
  captionsOf,
  ducking,
  filmFrames,
  levelAt,
  lookAt,
  pieceAt,
  runsOf,
  stripsOf,
} from "./film";
import { FilmScreen, type Layer } from "./film-screen";
import { claimPlayback } from "./now-playing";
import { stretch } from "./stretch";

export const SAMPLE_RATE = 48_000;
/** What must be there before the film goes on, in seconds. */
const AHEAD_S = 1.5;
/** An image this far from the sound is put back in its place. */
const LATE_S = 0.12;

/** The files of the montage, each read once. */
export class FilmFiles {
  private readonly urls = new Map<string, Promise<string>>();
  private readonly blobs = new Map<string, Promise<Blob>>();
  private readonly sounds = new Map<string, Promise<AudioBuffer | null>>();
  private readonly slow = new Map<string, AudioBuffer>();
  private context: AudioContext | null = null;
  private closed = false;

  constructor(private readonly srcOf: (assetId: string) => string) {}

  audio(): AudioContext {
    this.context ??= new AudioContext({ sampleRate: SAMPLE_RATE });
    return this.context;
  }

  blob(assetId: string): Promise<Blob> {
    let found = this.blobs.get(assetId);
    if (!found) {
      const src = this.srcOf(assetId);
      // A copy the browser kept from an `<img>` or a `<video>` does not say that this page may
      // read it, and is refused: asked again, from the storage this time.
      found = fetch(src)
        .catch(() => fetch(src, { cache: "reload" }))
        .then((answer) => {
          if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
          return answer.blob();
        });
      // Asked again after a cut of the network.
      found.catch(() => this.forget(assetId));
      this.blobs.set(assetId, found);
    }
    return found;
  }

  private forget(assetId: string): void {
    this.blobs.delete(assetId);
    this.urls.delete(assetId);
    this.sounds.delete(assetId);
  }

  url(assetId: string): Promise<string> {
    let found = this.urls.get(assetId);
    if (!found) {
      found = this.blob(assetId).then((blob) => {
        const url = URL.createObjectURL(blob);
        if (this.closed) URL.revokeObjectURL(url);
        return url;
      });
      this.urls.set(assetId, found);
    }
    return found;
  }

  /** null: this file has no sound. */
  sound(assetId: string): Promise<AudioBuffer | null> {
    let found = this.sounds.get(assetId);
    if (!found) {
      found = this.blob(assetId)
        .then((blob) => blob.arrayBuffer())
        .then((data) =>
          this.audio()
            .decodeAudioData(data)
            .catch(() => null),
        );
      this.sounds.set(assetId, found);
    }
    return found;
  }

  /** The part of a sound a strip plays, at its speed. */
  async part(strip: Strip): Promise<{ buffer: AudioBuffer; from: number } | null> {
    const whole = await this.sound(strip.source);
    if (!whole || strip.speed === 1) return whole && { buffer: whole, from: strip.start };
    const name = [strip.source, strip.start, strip.seconds, strip.speed].join("|");
    let made = this.slow.get(name);
    if (!made) {
      const first = Math.round(strip.start * SAMPLE_RATE);
      const last = first + Math.round(strip.seconds * strip.speed * SAMPLE_RATE);
      const channels = stretch(
        Array.from({ length: whole.numberOfChannels }, (_, n) =>
          whole.getChannelData(n).slice(first, last),
        ),
        strip.speed,
        SAMPLE_RATE,
      );
      made = this.audio().createBuffer(channels.length, channels[0]!.length, SAMPLE_RATE);
      channels.forEach((data, n) => made!.copyToChannel(data, n));
      if (this.slow.size > 40) this.slow.clear();
      this.slow.set(name, made);
    }
    return { buffer: made, from: 0 };
  }

  close(): void {
    this.closed = true;
    for (const url of this.urls.values()) void url.then(URL.revokeObjectURL, () => undefined);
    void this.context?.close();
  }
}

export interface PlayerState {
  /** The image of the film shown, a whole number. */
  frame: number;
  playing: boolean;
  /** It would go on, but a file is not there yet. */
  waiting: boolean;
  /** A file that does not come; its name. */
  missing: string | null;
  /** This browser cannot draw it. */
  blind: boolean;
}

interface Slot {
  video: HTMLVideoElement;
  name: string | null;
  asset: string | null;
  ready: boolean;
}

/** How each point of a level follows the others: a straight line between two. */
function ramps(
  param: AudioParam,
  points: readonly [number, number][],
  from: number,
  start: number,
) {
  param.setValueAtTime(levelAt([...points], from), start);
  for (const [at, value] of points)
    if (at > from) param.linearRampToValueAtTime(value, start + at - from);
}

export class FilmPlayer {
  readonly state = createStore<PlayerState>()(() => ({
    frame: 0,
    playing: false,
    waiting: false,
    missing: null,
    blind: false,
  }));
  private edit: FilmEdit | null = null;
  private lengths: Lengths = new Map();
  private said: Said = new Map();
  private names: string[] = [];
  private screen: FilmScreen | null = null;
  private slots: Slot[] = [];
  private readonly images = new Map<string, HTMLImageElement>();
  private playing: AudioNode[] = [];
  /** The instant of the sound card when the film would have started. */
  private origin = 0;
  private turn = 0;
  private laid = 0;
  private release: (() => void) | null = null;
  private stopAt: number | null = null;

  constructor(
    readonly files: FilmFiles,
    private readonly settings: EditSettings,
  ) {}

  /** The place where it is drawn. */
  attach(canvas: HTMLCanvasElement): () => void {
    try {
      this.screen = new FilmScreen(canvas, this.settings.frame_gap);
    } catch {
      this.state.setState({ blind: true });
    }
    this.paint();
    return () => {
      this.pause();
      this.screen?.close();
      this.screen = null;
      for (const slot of this.slots) slot.video.removeAttribute("src");
      this.slots = [];
    };
  }

  /** The montage to play, whenever it changes. */
  show(edit: FilmEdit, lengths: Lengths, said: Said): void {
    this.edit = edit;
    this.lengths = lengths;
    this.said = said;
    const names: string[] = [];
    for (const run of runsOf(edit.pieces))
      for (let n = run.first; n <= run.last; n++) names[n] = edit.pieces[run.first]!.id;
    this.names = names;
    const last = Math.max(filmFrames(edit) - 1, 0);
    if (this.state.getState().frame > last) this.state.setState({ frame: last });
    if (this.state.getState().playing) this.lay();
    this.paint();
  }

  private get fps(): number {
    return this.edit?.fps ?? 24;
  }

  /** Every file of the film, its first ones first: nothing is waited for once they are there. */
  async load(): Promise<void> {
    const wanted = [
      ...new Set([
        ...(this.edit?.pieces.flatMap((p) => p.asset_id ?? []) ?? []),
        ...(this.edit?.sounds.map((s) => s.asset_id) ?? []),
      ]),
    ];
    const next = wanted.values();
    const reader = async () => {
      for (const asset of next) await this.files.blob(asset).catch(() => undefined);
    };
    await Promise.all([reader(), reader(), reader()]);
  }

  // -------------------------------------------------------------- the images
  private slotFor(name: string, asset: string, busy: ReadonlySet<string>): Slot {
    const free = (s: Slot) => s.name === null || !busy.has(s.name);
    let slot =
      this.slots.find((s) => s.name === name && s.asset === asset) ??
      this.slots.find((s) => free(s) && s.asset === asset) ??
      (this.slots.length < 4 ? undefined : this.slots.find(free));
    if (!slot) {
      const video = document.createElement("video");
      video.muted = true;
      video.playsInline = true;
      video.preload = "auto";
      slot = { video, name: null, asset: null, ready: false };
      const made = slot;
      const seen = () => {
        if (!this.state.getState().playing) this.paint();
      };
      video.addEventListener("seeked", seen);
      video.addEventListener("loadeddata", () => {
        made.ready = true;
        seen();
      });
      this.slots.push(slot);
    }
    slot.name = name;
    if (slot.asset !== asset) {
      const mine = slot;
      mine.asset = asset;
      mine.ready = false;
      mine.video.pause();
      this.files.url(asset).then(
        (url) => {
          if (mine.asset === asset) mine.video.src = url;
        },
        () => this.lost(asset),
      );
    }
    return slot;
  }

  private lost(asset: string): void {
    this.state.setState({ missing: asset });
  }

  /** Brings a clip to its instant; true once it is there. */
  private bring(slot: Slot, atS: number, speed: number, runs: boolean): boolean {
    const { video } = slot;
    if (!slot.ready) return false;
    const { duration } = video;
    // The middle of the image, so that neither the one before nor the one after is shown.
    const wanted = Math.min(atS + 0.5 / this.fps, Math.max(duration - 0.001, 0));
    const gap = video.currentTime - wanted;
    if (runs) {
      const rate = Math.min(Math.max(speed, 0.0625), 16);
      if (Math.abs(gap) > LATE_S * Math.max(speed, 1)) {
        if (!video.seeking) video.currentTime = wanted;
      }
      // A little faster or slower until it is back with the sound.
      video.playbackRate = Math.abs(gap) > 0.02 ? rate * (gap > 0 ? 0.94 : 1.06) : rate;
      if (video.paused) void video.play().catch(() => undefined);
      return true;
    }
    if (!video.paused) video.pause();
    if (Math.abs(gap) > 0.4 / this.fps) {
      if (!video.seeking) video.currentTime = wanted;
      return false;
    }
    return !video.seeking;
  }

  private image(asset: string): HTMLImageElement | null {
    let image = this.images.get(asset);
    if (!image) {
      image = new Image();
      const made = image;
      made.onload = () => this.paint();
      this.files.url(asset).then(
        (url) => (made.src = url),
        () => this.lost(asset),
      );
      this.images.set(asset, made);
    }
    return image.complete && image.naturalWidth ? image : null;
  }

  private layer(
    shown: Shown,
    busy: ReadonlySet<string>,
    runs: boolean,
  ): Layer & { there: boolean } {
    const { piece } = shown;
    if (piece.kind === "colour" || !piece.asset_id) return { piece, picture: null, there: true };
    if (piece.kind === "image") {
      const picture = this.image(piece.asset_id);
      return { piece, picture, there: picture !== null };
    }
    const slot = this.slotFor(this.names[shown.index]!, piece.asset_id, busy);
    const there = this.bring(slot, shown.clipS, piece.speed, runs && !shown.held);
    return { piece, picture: slot.ready ? slot.video : null, there };
  }

  /** Draws the image of now. True: everything it needs was there. */
  private paint(exact = this.state.getState().frame): boolean {
    const { edit, screen } = this;
    if (!edit || !screen) return false;
    const look = lookAt(edit, exact, this.lengths);
    if (!look) return false;
    const runs = this.state.getState().playing;
    const following = this.following(look.top.index);
    const busy = new Set(
      [look.top.index, look.under?.index, following]
        .filter((n): n is number => n !== undefined)
        .map((n) => this.names[n]!),
    );
    const top = this.layer(look.top, busy, runs);
    const under = look.under ? this.layer(look.under, busy, runs) : null;
    for (const slot of this.slots)
      if (!(slot.name && busy.has(slot.name)) && !slot.video.paused) slot.video.pause();
    if (following !== undefined) {
      // The next one waits on its first image: nothing is seen of the change.
      const piece = edit.pieces[following]!;
      if (piece.kind === "clip" && piece.asset_id)
        this.bring(
          this.slotFor(this.names[following]!, piece.asset_id, busy),
          piece.start / edit.fps,
          piece.speed,
          false,
        );
      else if (piece.asset_id) this.image(piece.asset_id);
    }
    if (top.picture || top.piece.kind === "colour")
      screen.draw(
        top,
        under?.picture || under?.piece.kind === "colour" ? under : null,
        look.mix,
        look.veil,
      );
    return top.there && (!under || under.there);
  }

  /** The first piece after this stretch of the same clip. */
  private following(index: number): number | undefined {
    const name = this.names[index];
    let n = index + 1;
    while (n < this.names.length && this.names[n] === name) n++;
    return n < this.names.length ? n : undefined;
  }

  // -------------------------------------------------------------- the sound
  /** Lays what is left of the film on the clock of the sound card. */
  private lay(): void {
    const { edit } = this;
    if (!edit) return;
    this.hush();
    const mine = ++this.laid;
    const context = this.files.audio();
    const film = filmFrames(edit) / edit.fps;
    const strips = stripsOf(edit, this.lengths, this.settings);
    const quiet = ducking(
      captionsOf(strips, this.said, this.settings.captions.min_s, film),
      this.settings,
    );
    const out = context.createGain();
    if (edit.ending) {
      const now = context.currentTime;
      const from = Math.max(now - this.origin, 0);
      ramps(
        out.gain,
        [
          [film - edit.ending / edit.fps, 1],
          [film, 0],
        ],
        from,
        now,
      );
    }
    out.connect(context.destination);
    this.playing.push(out);
    for (const strip of strips) {
      if (strip.at + strip.seconds <= context.currentTime - this.origin) continue;
      void this.files.part(strip).then(
        (part) => {
          if (!part || mine !== this.laid) return;
          const now = context.currentTime + 0.005;
          const at = Math.max(now - this.origin, strip.at);
          const into = at - strip.at;
          if (into >= strip.seconds) return;
          const start = this.origin + at;
          const source = context.createBufferSource();
          source.buffer = part.buffer;
          source.loop = strip.loop;
          const fade = context.createGain();
          ramps(
            fade.gain,
            [
              [0, strip.fade_in ? 0 : strip.volume],
              [strip.fade_in, strip.volume],
              [strip.seconds - strip.fade_out, strip.volume],
              [strip.seconds, strip.fade_out ? 0 : strip.volume],
            ],
            into,
            start,
          );
          source.connect(fade);
          let last: AudioNode = fade;
          if (strip.duck && quiet.length) {
            const lower = context.createGain();
            ramps(lower.gain, quiet, at, start);
            last = fade.connect(lower);
          }
          last.connect(out);
          const length = part.buffer.duration;
          source.start(start, strip.loop ? (part.from + into) % length : part.from + into);
          source.stop(start + strip.seconds - into);
          this.playing.push(source, fade);
        },
        () => this.lost(strip.source),
      );
    }
  }

  private hush(): void {
    this.laid++;
    for (const node of this.playing) node.disconnect();
    this.playing = [];
  }

  // -------------------------------------------------------------- going on
  /** What the next instants need is there. */
  private async near(frame: number): Promise<void> {
    const { edit } = this;
    if (!edit) return;
    const last = pieceAt(edit, frame + AHEAD_S * edit.fps);
    const pieces = edit.pieces.slice(pieceAt(edit, frame), last + 1);
    const film = filmFrames(edit) / edit.fps;
    const from = frame / edit.fps;
    await Promise.all([
      ...pieces.flatMap((p) => (p.asset_id ? [this.files.url(p.asset_id)] : [])),
      ...stripsOf(edit, this.lengths, this.settings)
        .filter((s) => s.at < Math.min(from + AHEAD_S, film) && s.at + s.seconds > from)
        .map((s) => this.files.part(s)),
    ]);
  }

  /** `until`: stops by itself there. */
  async play(until: number | null = null): Promise<void> {
    const { edit } = this;
    if (!edit || this.state.getState().playing) return;
    const film = filmFrames(edit);
    if (this.state.getState().frame >= film - 1) this.state.setState({ frame: 0 });
    this.release = claimPlayback(this.pause);
    this.stopAt = until;
    const turn = ++this.turn;
    const context = this.files.audio();
    await context.resume();
    await this.go(turn);
  }

  private async go(turn: number): Promise<void> {
    this.state.setState({ waiting: true, missing: null });
    const { frame } = this.state.getState();
    try {
      await this.near(frame);
    } catch {
      if (turn === this.turn) this.pause();
      return;
    }
    // Its first image, before the sound starts.
    for (let n = 0; n < 100 && turn === this.turn && !this.paint(); n++)
      await new Promise((done) => setTimeout(done, 20));
    if (turn !== this.turn) return;
    const context = this.files.audio();
    this.origin = context.currentTime + 0.05 - frame / this.fps;
    this.state.setState({ playing: true, waiting: false });
    this.lay();
    const tick = () => {
      if (turn !== this.turn || !this.edit) return;
      const exact = Math.max((context.currentTime - this.origin) * this.fps, frame);
      const end = Math.min(this.stopAt ?? Infinity, filmFrames(this.edit));
      if (exact >= end) {
        this.pause();
        this.seek(Math.max(Math.min(end, filmFrames(this.edit) - 1), 0));
        return;
      }
      const at = Math.floor(exact);
      if (at !== this.state.getState().frame) this.state.setState({ frame: at });
      const top = this.edit.pieces[pieceAt(this.edit, at)];
      const held = top?.kind === "clip" && this.slots.find((s) => s.asset === top.asset_id);
      if (held && !held.ready) {
        // Its file is not there: the film waits for it, sound included.
        this.hush();
        this.state.setState({ playing: false });
        void this.go(turn);
        return;
      }
      this.paint(exact);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  readonly pause = (): void => {
    this.turn++;
    this.hush();
    for (const { video } of this.slots) video.pause();
    this.state.setState({ playing: false, waiting: false });
    this.release?.();
    this.release = null;
    this.paint();
  };

  toggle(): void {
    const { playing, waiting } = this.state.getState();
    if (playing || waiting) this.pause();
    else void this.play();
  }

  /** Shows an image of the film; it goes on from there if it was playing. */
  seek(frame: number): void {
    if (!this.edit) return;
    const at = Math.min(Math.max(Math.round(frame), 0), Math.max(filmFrames(this.edit) - 1, 0));
    const { playing } = this.state.getState();
    this.state.setState({ frame: at });
    if (playing) {
      const turn = ++this.turn;
      this.hush();
      this.state.setState({ playing: false });
      void this.go(turn);
    } else this.paint();
  }

  close(): void {
    this.pause();
    this.files.close();
  }
}
