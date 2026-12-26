// Draws the pictures of config/evals/judge.yaml (ticket M6-03): flat drawings, so what is right and
// what is wrong in each is known for certain. From the root: `node scripts/draw_judge_set.cjs`.
const path = require("node:path");
const { chromium } = require("playwright");

const OUT = path.join(__dirname, "..", "config", "evals", "judge");
const W = 768;
const H = 432;
const SKIN = "#f1c7a3";
const INK = "#2b2430";

const rect = (x, y, w, h, fill, r = 0, more = "") =>
  `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}" ${more}/>`;
const circle = (x, y, r, fill, more = "") =>
  `<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}" ${more}/>`;
const limb = (x1, y1, x2, y2, colour, w) =>
  `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${colour}" stroke-width="${w}" stroke-linecap="round"/>`;

function laundromat({ night = false } = {}) {
  const wall = night ? "#1f3b4a" : "#7fc4bd";
  const floor = night ? "#2a2f42" : "#e9dcc3";
  let s = rect(0, 0, W, 300, wall) + rect(0, 300, W, 132, floor);
  s += rect(0, 294, W, 8, night ? "#142733" : "#4d8f8a");
  for (let x = 0; x < W; x += 64) s += rect(x, 302, 2, 130, night ? "#1d2233" : "#cbb995");
  for (let i = 0; i < 6; i++) {
    const x = 14 + i * 126;
    s += rect(x, 150, 108, 146, night ? "#8f9bb0" : "#fbfbf7", 8);
    s += rect(x + 8, 158, 92, 18, night ? "#5d6880" : "#c9d3d6", 4);
    s += circle(x + 54, 232, 38, night ? "#5d6880" : "#aab8bd");
    s += circle(x + 54, 232, 28, night ? "#24344f" : "#4f7f95");
    s += circle(x + 88, 167, 5, "#e2574c");
  }
  s += rect(270, 40, 228, 56, night ? "#f2c94c" : "#d8574b", 10);
  s += `<text x="384" y="78" font-family="Arial" font-weight="700" font-size="30" text-anchor="middle" fill="${night ? INK : "#fff"}">LAVERIE</text>`;
  return s;
}

function forest() {
  let s = rect(0, 0, W, 300, "#bfe3f2") + rect(0, 290, W, 142, "#6da34d");
  for (const [x, h] of [
    [60, 210],
    [190, 250],
    [330, 200],
    [470, 260],
    [610, 220],
    [720, 250],
  ]) {
    s += rect(x - 10, 300 - h * 0.4, 20, h * 0.4 + 10, "#7a5536");
    s += `<polygon points="${x},${300 - h} ${x - 62},${300 - h * 0.3} ${x + 62},${300 - h * 0.3}" fill="#2f6b3a"/>`;
  }
  return s;
}

function mira(o = {}) {
  const { x = 270, y = 392, scale = 1, coat = "#f4c430", hair = "#20202a", long = false } = o;
  const { mood = "smile", bandage = "", third = false, lantern = "" } = o;
  const { barefoot = false, face = "round" } = o;
  const boots = "#c8403a";
  // Drawn facing the viewer: her left hand is on the right of the picture.
  let s = "";
  if (long) s += rect(-48, -250, 96, 130, hair, 34);
  s += limb(-18, -62, -20, -14, "#37507a", 20) + limb(18, -62, 20, -14, "#37507a", 20);
  if (barefoot) s += rect(-38, -12, 30, 12, SKIN, 6) + rect(8, -12, 30, 12, SKIN, 6);
  else s += rect(-38, -28, 32, 28, boots, 8) + rect(6, -28, 32, 28, boots, 8);
  s += limb(-34, -142, -62, -84, coat, 22) + limb(34, -142, 62, -84, coat, 22);
  if (third) s += limb(30, -118, 92, -132, coat, 22) + circle(104, -134, 12, SKIN);
  s += `<path d="M -36 -160 Q 0 -174 36 -160 L 50 -52 L -50 -52 Z" fill="${coat}"/>`;
  s += rect(-2, -156, 4, 100, "rgba(0,0,0,0.25)");
  s += circle(0, -128, 4, INK) + circle(0, -100, 4, INK) + circle(0, -74, 4, INK);
  s += circle(-66, -76, 12, SKIN) + circle(66, -76, 12, SKIN);
  if (bandage) {
    const at = bandage === "left" ? 66 : -66;
    s += circle(at, -76, 14, "#ffffff", `stroke="${INK}" stroke-width="2"`);
    s +=
      limb(at - 11, -80, at + 11, -72, "#b9b9c2", 2) +
      limb(at - 11, -72, at + 11, -80, "#b9b9c2", 2);
  }
  s +=
    face === "round"
      ? circle(0, -200, 40, SKIN)
      : `<path d="M -40 -212 Q -36 -170 0 -144 Q 36 -170 40 -212 Q 30 -240 0 -240 Q -30 -240 -40 -212 Z" fill="${SKIN}"/>`;
  s += `<path d="M -43 -${long ? 170 : 186} Q -48 -248 0 -248 Q 48 -248 43 -${long ? 170 : 186} L 34 -204 Q 20 -224 0 -222 Q -20 -224 -34 -204 Z" fill="${hair}"/>`;
  if (face === "round") {
    s += circle(-14, -200, 5, INK) + circle(14, -200, 5, INK);
    s += circle(-26, -188, 6, "#eb9f8b") + circle(26, -188, 6, "#eb9f8b");
  } else
    for (const eye of [-16, 16])
      s +=
        circle(eye, -200, 12, "#ffffff") +
        circle(eye, -199, 8, "#3f9a5f") +
        circle(eye, -199, 4, INK);
  if (mood === "smile") s += `<path d="M -15 -184 Q 0 -166 15 -184 Z" fill="#a4343a"/>`;
  else {
    s += `<path d="M -13 -174 Q 0 -188 13 -174" fill="none" stroke="${INK}" stroke-width="4" stroke-linecap="round"/>`;
    s += limb(-22, -212, -9, -217, INK, 3) + limb(22, -212, 9, -217, INK, 3);
    s += `<path d="M 16 -192 q 6 10 0 14 q -6 -4 0 -14" fill="#58a6e0"/>`;
  }
  if (lantern) s += held(66, -66, lantern);
  return `<g transform="translate(${x} ${y}) scale(${scale})">${s}</g>`;
}

function held(x, y, what) {
  if (what === "lantern")
    return (
      `<path d="M ${x - 12} ${y + 14} Q ${x} ${y - 12} ${x + 12} ${y + 14}" fill="none" stroke="${INK}" stroke-width="3"/>` +
      rect(x - 16, y + 12, 32, 8, "#8a4b2a", 3) +
      rect(x - 13, y + 20, 26, 32, "#ffe27a", 3) +
      `<path d="M ${x} ${y + 26} q 8 12 0 20 q -8 -8 0 -20" fill="#f08a24"/>` +
      rect(x - 16, y + 52, 32, 8, "#8a4b2a", 3)
    );
  return (
    limb(x, y - 80, x, y + 46, "#6b4a2f", 5) +
    `<path d="M ${x - 62} ${y - 78} Q ${x} ${y - 152} ${x + 62} ${y - 78} Z" fill="#3d9a5b"/>` +
    `<path d="M ${x} ${y + 46} q 0 12 -12 10" fill="none" stroke="#6b4a2f" stroke-width="5"/>`
  );
}

function gus(o = {}) {
  const { x = 500, y = 392, scale = 1, body = "#c65f2d", round = false } = o;
  let s = limb(-22, -40, -22, -8, "#55585f", 12) + limb(22, -40, 22, -8, "#55585f", 12);
  s += rect(-38, -12, 30, 12, "#3b3d44", 5) + rect(8, -12, 30, 12, "#3b3d44", 5);
  s += limb(-46, -100, -68, -64, "#55585f", 10) + limb(46, -100, 68, -64, "#55585f", 10);
  s += round
    ? circle(0, -100, 68, body)
    : rect(-48, -170, 96, 134, body, 12) + rect(-48, -170, 96, 16, "#8d3f1c", 8);
  s += rect(-32, -142, 64, 36, "#17212b", 8);
  s += circle(-14, -124, 7, "#8ff0e4") + circle(14, -124, 7, "#8ff0e4");
  s += rect(-32, -98, 64, 34, "#f2e6cf", 4);
  for (let i = 0; i < 4; i++)
    s += rect(-27 + i * 15, -92, 9, 22, ["#e2574c", "#5aa9e6", "#7cb518", "#f2c94c"][i], 2);
  s += rect(-20, -56, 40, 10, "#17212b", 3);
  s += limb(0, -170, 0, -190, "#55585f", 4) + circle(0, -194, 6, "#e2574c");
  return `<g transform="translate(${x} ${y}) scale(${scale})">${s}</g>`;
}

function stranger({ x = 640, y = 392 } = {}) {
  return (
    `<g transform="translate(${x} ${y})">` +
    limb(-18, -90, -20, -8, "#3a3f55", 24) +
    limb(18, -90, 20, -8, "#3a3f55", 24) +
    rect(-44, -212, 88, 130, "#7b4fa0", 14) +
    limb(-48, -196, -60, -116, "#7b4fa0", 20) +
    limb(48, -196, 60, -116, "#7b4fa0", 20) +
    circle(0, -250, 40, "#8d5a3b") +
    rect(-42, -296, 84, 26, "#6b6b75", 12) +
    circle(-13, -250, 5, INK) +
    circle(13, -250, 5, INK) +
    rect(-22, -236, 44, 16, "#d9d9de", 8) +
    "</g>"
  );
}

const PENCIL =
  `<filter id="pencil"><feColorMatrix type="saturate" values="0"/><feComponentTransfer><feFuncR type="linear" slope="0.7" intercept="0.25"/><feFuncG type="linear" slope="0.7" intercept="0.25"/><feFuncB type="linear" slope="0.7" intercept="0.25"/></feComponentTransfer></filter>` +
  `<pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(38)"><line x1="0" y1="0" x2="0" y2="7" stroke="#55555c" stroke-width="1.6"/></pattern>`;
// Two pictures in one: a blurred set, and people with volume, a hard light and a cut-out edge.
const PASTED =
  `<filter id="blurred" x="0" y="0" width="1" height="1"><feGaussianBlur stdDeviation="7"/></filter>` +
  `<filter id="cutout"><feMorphology in="SourceAlpha" operator="dilate" radius="3" result="edge"/><feFlood flood-color="#ffffff"/><feComposite in2="edge" operator="in" result="border"/>` +
  `<feGaussianBlur in="SourceAlpha" stdDeviation="9" result="bump"/><feDiffuseLighting in="bump" surfaceScale="14" diffuseConstant="1.25" lighting-color="#ffd9a0" result="light"><feDistantLight azimuth="200" elevation="42"/></feDiffuseLighting>` +
  `<feComposite in="light" in2="SourceGraphic" operator="arithmetic" k1="1.1" k2="0" k3="0.1" k4="0" result="lit"/><feComposite in="lit" in2="SourceAlpha" operator="in" result="body"/><feMerge><feMergeNode in="border"/><feMergeNode in="body"/></feMerge></filter>`;
const plain = (inside) => rect(0, 0, W, H, "#e8e8ec") + inside;
const close = { x: 384, y: 640, scale: 2 };

const SCENES = {
  "ref-mira": plain(mira({ x: 384, y: 420, scale: 1.5 })),
  "ref-gus": plain(gus({ x: 384, y: 410, scale: 1.9 })),
  "ref-laundromat": laundromat(),
  "ref-lantern": plain(`<g transform="translate(384 100) scale(4)">${held(0, 0, "lantern")}</g>`),
  "01-both": laundromat() + mira() + gus(),
  "02-close": laundromat() + mira(close),
  "03-gus": laundromat() + gus({ x: 384, y: 412, scale: 1.4 }),
  "04-lantern": laundromat() + mira({ x: 384, lantern: "lantern" }),
  "05-far":
    laundromat() + mira({ x: 200, y: 372, scale: 0.72 }) + gus({ x: 600, y: 372, scale: 0.72 }),
  "06-night": laundromat({ night: true }) + mira() + gus(),
  "07-bandage": laundromat() + mira({ x: 384, y: 470, scale: 1.4, bandage: "left" }),
  "08-sad": laundromat() + mira({ ...close, mood: "sad" }),
  "09-no-gus": laundromat() + mira(),
  "10-stranger": laundromat() + mira({ x: 200 }) + gus({ x: 400 }) + stranger(),
  "11-no-coat": laundromat() + mira({ coat: "#3f74b5" }) + gus(),
  "12-other-hair": laundromat() + mira({ hair: "#e7c35a", long: true }) + gus(),
  "13-other-gus": laundromat() + mira() + gus({ body: "#3f74b5", round: true }),
  "14-third-arm": laundromat() + mira({ x: 384, y: 470, scale: 1.4, third: true }),
  "15-wrong-hand": laundromat() + mira({ x: 384, y: 470, scale: 1.4, bandage: "right" }),
  "16-not-smiling": laundromat() + mira({ ...close, mood: "sad" }),
  "17-forest": forest() + mira() + gus(),
  "18-other-side": laundromat() + gus({ x: 240 }) + mira({ x: 520 }),
  "19-umbrella": laundromat() + mira({ x: 384, lantern: "umbrella" }),
  "20-pencil": `<defs>${PENCIL}</defs><g filter="url(#pencil)">${laundromat() + mira() + gus()}</g>${rect(0, 0, W, H, "url(#hatch)")}`,
  "21-pasted": `<defs>${PASTED}</defs><g filter="url(#blurred)">${laundromat()}</g><g filter="url(#cutout)">${mira({ x: 250, y: 410, scale: 1.25 }) + gus({ x: 530, y: 410, scale: 1.25 })}</g>`,
};

/** Writes each scene as `<folder>/<name>.png`. */
async function draw(scenes, folder) {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  for (const [name, inside] of Object.entries(scenes)) {
    await page.setContent(
      `<body style="margin:0"><svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${inside}</svg></body>`,
    );
    await page.screenshot({ path: path.join(folder, `${name}.png`) });
  }
  await browser.close();
}

module.exports = { H, INK, SKIN, W, circle, draw, gus, held, limb, mira, plain, rect };

if (require.main === module) void draw(SCENES, OUT);
