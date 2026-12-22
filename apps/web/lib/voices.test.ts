import { describe, expect, it, vi } from "vitest";
import type { Generation } from "./lab";
import { claimPlayback } from "./now-playing";
import { Sequence } from "./sequence";
import {
  type LinesKind,
  type ReadyVoice,
  type UniverseVoice,
  addLine,
  dialogueBlocked,
  dialogueLines,
  filterVoices,
  heard,
  isReadable,
  openingLines,
  openingPair,
  speakers,
  spokenGroups,
} from "./voices";

const ready = (voice_id: string, gender: string, age: string) =>
  ({ backend_id: "b", library: "L", voice_id, gender, age, tones: ["posée"] }) as ReadyVoice;
const READY = [
  ready("George", "man", "adult"),
  ready("Aria", "woman", "adult"),
  ready("Bill", "man", "senior"),
];

function line(
  kind: LinesKind,
  group: string,
  rank: number,
  at: number,
  patch: Partial<Generation> = {},
): Generation {
  return {
    id: `${group}-${rank}-${at}`,
    media: "audio",
    operator: "tts",
    status: "completed",
    prompt: `ligne ${rank}`,
    created_at: `2026-12-22T10:00:${String(at).padStart(2, "0")}Z`,
    outputs: [{ id: `o-${at}`, index: 0, asset: { id: `a-${at}`, duration_ms: 1000 } }],
    sheet: {
      group_id: group,
      set: kind,
      rank,
      cells: [{ key: "000", label: rank % 2 ? "George" : "Aria" }],
      voice: { backend_id: "b", voice_id: "George" },
    },
    ...patch,
  } as unknown as Generation;
}

describe("the library", () => {
  it("is filtered by what the description says", () => {
    expect(heard("Old, warm, slightly hoarse male voice")).toEqual({
      gender: "man",
      age: "senior",
    });
    expect(heard("A bright young girl's voice")).toEqual({ gender: "woman", age: "young" });
    expect(heard("Une vieille dame, voix fêlée")).toEqual({ gender: "woman", age: "senior" });
    // « female » holds « male », « woman » holds « man »; « human » says nothing.
    expect(heard("female, husky").gender).toBe("woman");
    expect(heard("barely human, metallic")).toEqual({ gender: null, age: null });
  });

  it("keeps the gender asked and puts the age looked for first", () => {
    const men = filterVoices(READY, { gender: "man", age: null }, "senior");
    expect(men.map((v) => v.voice_id)).toEqual(["Bill", "George"]);
    expect(filterVoices(READY, { gender: "woman", age: "senior" })).toEqual([]);
  });
});

describe("who can speak", () => {
  const mira = {
    entity_id: "mira",
    name: "Mira",
    slug: "mira",
    speaks: true,
    asset: { id: "a-7" },
  } as UniverseVoice;
  const silent = { ...mira, entity_id: "gus", name: "Gus", speaks: false, asset: { id: "a-8" } };
  const design = line("audition", "", 0, 7, { operator: "voice_design", sheet: null });

  it("is listed once: a voice designed here that became a character's is the character", () => {
    const all = speakers([mira, silent as UniverseVoice], [design], READY);
    expect(all.map((s) => s.name)).toEqual(["Mira", "George", "Aria", "Bill"]);
  });

  it("opens a dialogue on the character worked on, else on two different voices", () => {
    const all = speakers([mira], [], READY);
    expect(openingPair(all, "mira", READY)).toEqual(["a-7", "b/George"]);
    expect(openingPair(speakers([], [], READY), null, READY)).toEqual(["b/George", "b/Aria"]);
    expect(openingPair(speakers([], [], READY.slice(0, 1)), null, READY)).toBeNull();
  });
});

describe("spoken lines", () => {
  it("are grouped by launch, latest first, each in its order", () => {
    const groups = spokenGroups(
      [line("dialogue", "g2", 0, 9), line("dialogue", "g1", 1, 2), line("dialogue", "g1", 0, 1)],
      "dialogue",
    );
    expect(groups.map((g) => [g.id, g.lines.map((l) => l.index)])).toEqual([
      ["g2", [0]],
      ["g1", [0, 1]],
    ]);
    expect(spokenGroups([line("dialogue", "g1", 0, 1)], "audition")).toEqual([]);
  });

  it("a line said again takes its place, unless it failed", () => {
    const first = [line("dialogue", "g", 0, 1), line("dialogue", "g", 1, 2)];
    const again = line("dialogue", "g", 1, 5, { prompt: "autrement" });
    expect(spokenGroups([again, ...first], "dialogue")[0]!.lines[1]!.text).toBe("autrement");
    const failed = line("dialogue", "g", 1, 6, { status: "failed", outputs: [] });
    const [kept] = spokenGroups([failed, again, ...first], "dialogue");
    expect(kept!.lines[1]!.text).toBe("autrement");
    // While it is being said again, the line is awaited: the dialogue cannot be read yet.
    const running = line("dialogue", "g", 1, 7, { status: "running", outputs: [] });
    const [waiting] = spokenGroups([running, again, ...first], "dialogue");
    expect(isReadable(waiting!)).toBe(false);
  });
});

describe("a dialogue being written", () => {
  const [george, aria] = speakers([], [], READY);
  const pair = [george!, aria!] as const;

  it("alternates the voices and sends only the lines with words", () => {
    const lines = addLine(openingLines());
    expect(lines.map((l) => l.speaker)).toEqual([0, 1, 0]);
    expect(dialogueBlocked(lines, pair, false)).toContain("deux répliques");
    const written = lines.map((l, i) => ({ ...l, text: i === 1 ? "  " : ` mot ${i} ` }));
    expect(dialogueBlocked(written, pair, false)).toBeNull();
    expect(dialogueLines(written, pair)).toEqual([
      { voice: george!.voice, speaker: "George", text: "mot 0" },
      { voice: george!.voice, speaker: "George", text: "mot 2" },
    ]);
    expect(dialogueBlocked(written, [george!, george!], false)).toContain("différentes");
  });
});

// ------------------------------------------------------------------ playing
class FakeSound {
  static made: FakeSound[] = [];
  preload = "";
  src = "";
  currentTime = 9;
  playing = false;
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor() {
    FakeSound.made.push(this);
  }
  play() {
    this.playing = true;
    return Promise.resolve();
  }
  pause() {
    this.playing = false;
  }
}

function sequence(sources: string[]) {
  FakeSound.made = [];
  const heardAt: (number | null)[] = [];
  const errors: string[] = [];
  const s = new Sequence(
    sources,
    (i, e) => {
      heardAt.push(i);
      if (e) errors.push(e);
    },
    () => new FakeSound() as unknown as HTMLAudioElement,
  );
  return { s, heardAt, errors };
}

describe("a sequence", () => {
  it("reads every sound in order, one at a time, the next one loaded ahead", () => {
    const { s, heardAt } = sequence(["a", "b", "c"]);
    s.play();
    expect(FakeSound.made.map((x) => x.src)).toEqual(["a", "b"]);
    FakeSound.made[0]!.onended?.();
    FakeSound.made[1]!.onended?.();
    expect(FakeSound.made.map((x) => x.src)).toEqual(["a", "b", "c"]);
    FakeSound.made[2]!.onended?.();
    expect(heardAt).toEqual([0, 1, 2, null]);
  });

  it("stops when another sound starts, and says so when one does not play", () => {
    const { s, heardAt, errors } = sequence(["a", "b"]);
    s.play();
    const other = vi.fn();
    claimPlayback(other);
    expect(heardAt).toEqual([0, null]);
    expect(FakeSound.made[0]!.playing).toBe(false);
    // The end of a sound already stopped does not start the next one.
    FakeSound.made[0]!.onended?.();
    expect(heardAt).toEqual([0, null]);
    s.play(1);
    expect(other).toHaveBeenCalledOnce();
    FakeSound.made[1]!.onerror?.();
    expect(errors).toEqual(["Une réplique ne se lit pas."]);
  });
});
