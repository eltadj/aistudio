// Draws the small films of config/evals/continuity.yaml (ticket ST-49): the same flat drawings as
// the judge's, so what does not follow from one shot to the next is known for certain. From the
// root: `node scripts/draw_continuity_set.cjs`.
const fs = require("node:fs");
const path = require("node:path");
const { H, INK, W, circle, draw, gus, limb, mira, plain, rect } = require("./draw_judge_set.cjs");

const OUT = path.join(__dirname, "..", "config", "evals", "continuity");

/** The laundromat from its counter: the door on the left, the shelf of towels on the right. */
function room({ flip = false, night = false, door = "closed" } = {}) {
  const at = (x, w) => (flip ? W - x - w : x);
  let s = rect(0, 0, W, 300, night ? "#1f3b4a" : "#7fc4bd");
  s += rect(0, 300, W, H - 300, night ? "#2a2f42" : "#e9dcc3");
  s += rect(0, 294, W, 8, night ? "#142733" : "#4d8f8a");
  for (let i = 0; i < 3; i++) {
    const x = 214 + i * 116;
    s += rect(x, 150, 108, 146, night ? "#8f9bb0" : "#fbfbf7", 8);
    s += rect(x + 8, 158, 92, 18, night ? "#5d6880" : "#c9d3d6", 4);
    s += circle(x + 54, 232, 38, night ? "#5d6880" : "#aab8bd");
    s += circle(x + 54, 232, 28, night ? "#24344f" : "#4f7f95");
  }
  const x = at(40, 120);
  s += rect(x - 8, 62, 136, 238, "#5d3a24", 4);
  if (door === "closed") {
    s +=
      rect(x, 70, 120, 230, "#a8623a", 3) +
      rect(x + 20, 92, 80, 80, night ? "#24344f" : "#cfe9f5", 4);
    s += circle(flip ? x + 16 : x + 104, 196, 7, "#f2c94c");
  } else {
    s += rect(x, 70, 120, 230, night ? "#0f1a2b" : "#d9f0fa");
    const edge = door === "ajar" ? 92 : 34;
    s += rect(flip ? x + 120 - edge : x, 70, edge, 230, "#a8623a", 3);
    s += circle(flip ? x + 120 - edge + 12 : x + edge - 12, 196, 6, "#f2c94c");
  }
  const shelf = at(600, 140);
  s += rect(shelf, 110, 140, 190, "#8a5a3a", 4);
  for (let i = 0; i < 3; i++) {
    s += rect(shelf + 8, 120 + i * 60, 124, 50, "#5f3b24", 2);
    for (let k = 0; k < 3; k++)
      s += rect(shelf + 16 + k * 38, 140 + i * 60, 32, 30, ["#e2574c", "#f2e6cf", "#5aa9e6"][k], 3);
  }
  return s;
}

/** Two machines and nothing else: a place seen too close to tell left from right. */
const wall = () => {
  let s = rect(0, 0, W, H, "#7fc4bd");
  for (const x of [90, 430]) {
    s += rect(x, 60, 250, 340, "#fbfbf7", 14) + circle(x + 125, 250, 88, "#aab8bd");
    s += circle(x + 125, 250, 66, "#4f7f95") + rect(x + 16, 76, 218, 40, "#c9d3d6", 6);
  }
  return s;
};
const close = { x: 384, y: 640, scale: 2 };
const boots = (x) => rect(x, 364, 32, 28, "#c8403a", 8) + rect(x + 40, 364, 32, 28, "#c8403a", 8);
const chair = (x) =>
  rect(x, 300, 90, 12, "#6b4a2f", 3) +
  limb(x + 8, 306, x + 8, 384, "#6b4a2f", 8) +
  limb(x + 82, 306, x + 82, 384, "#6b4a2f", 8) +
  limb(x + 86, 210, x + 86, 306, "#6b4a2f", 8);
const letter = (x, y) => rect(x, y, 34, 24, "#ffffff", 2, `stroke="${INK}" stroke-width="2"`);
const bare = { barefoot: true };
const SWEATER = { coat: "#3f74b5" };

const SCENES = {
  "ref-mira": plain(mira({ x: 384, y: 420, scale: 1.5 })),
  "ref-laundromat": room(),
  // ---- shoes: bare feet, then boots nobody put on
  "shoes-1": room() + mira({ x: 300, ...bare }),
  "shoes-2": room() + mira({ x: 420, ...bare, lantern: "lantern" }),
  "shoes-3": room() + mira({ x: 470, lantern: "lantern" }),
  "shoes-4": wall() + mira({ ...close, mood: "sad" }),
  // ---- the same change, shown
  "shown-1": room() + boots(520) + mira({ x: 300, ...bare }),
  "shown-2a": room() + boots(400) + mira({ x: 340, ...bare }),
  "shown-2b": room() + mira({ x: 340 }),
  "shown-3": room() + mira({ x: 470 }),
  "shown-4": room({ night: true }) + mira({ x: 300 }),
  // ---- the room turned round
  "room-1": room() + mira({ x: 300 }),
  "room-2": wall() + mira(close),
  "room-3": room({ flip: true }) + mira({ x: 420 }) + gus({ x: 560 }),
  "room-4": room() + mira({ x: 420 }) + gus({ x: 560 }),
  // ---- a coat already worn, that she then puts on
  "coat-1": room() + chair(500) + mira({ x: 300 }),
  "coat-2": wall() + mira(close),
  "coat-3": room() + chair(500) + mira({ x: 400, ...SWEATER }),
  "coat-4": room() + chair(500) + mira({ x: 300 }),
  // ---- a letter that vanishes from a hand, and picked up twice
  "letter-1a": room() + letter(480, 376) + mira({ x: 380 }),
  "letter-1b": room() + mira({ x: 380 }) + letter(430, 304),
  "letter-2": wall() + mira(close),
  "letter-3a": room() + mira({ x: 300 }) + letter(350, 304),
  "letter-3b": room() + mira({ x: 340 }),
  "letter-3c": room() + mira({ x: 380 }) + letter(430, 304),
  "letter-4a": room() + letter(480, 376) + mira({ x: 380 }),
  "letter-4b": room() + mira({ x: 380 }) + letter(430, 304),
  // ---- a door that shuts before it opens, then another face
  "door-1a": room() + mira({ x: 300 }),
  "door-1b": room() + mira({ x: 220 }),
  "door-2a": room({ door: "ajar" }) + mira({ x: 220 }),
  "door-2b": room() + mira({ x: 220 }),
  "door-2c": room({ door: "open" }) + mira({ x: 220 }),
  "door-3": wall() + mira({ ...close, face: "narrow" }),
  "door-4": wall() + mira({ ...close, mood: "sad" }),
  // ---- nothing to report: other framings, another mood, another hour
  "right-1": room() + mira({ x: 300 }) + gus({ x: 500 }),
  "right-2": wall() + mira({ ...close, mood: "sad" }),
  "right-3": room() + mira({ x: 330, y: 372, scale: 0.8 }) + gus({ x: 500, y: 372, scale: 0.8 }),
  "right-4": room({ night: true }) + mira({ x: 300 }) + gus({ x: 500 }),
};

fs.mkdirSync(OUT, { recursive: true });
void draw(SCENES, OUT);
