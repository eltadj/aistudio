/**
 * The image of the montage, drawn as the server will make it (`Renderer._seen` and `_piece`):
 * the clip framed in the film, closer, in its colours, mixed with the one before, then through
 * black or white. One small program on the graphics card, so that it plays at its pace.
 */
import type { Piece } from "./film";
import { gradeMatrix } from "./grade";

const VERTEX = `#version 300 es
out vec2 at;
void main() {
  vec2 corner = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
  at = vec2(corner.x, 1.0 - corner.y);
  gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0);
}`;

const FRAGMENT = `#version 300 es
precision highp float;
in vec2 at;
out vec4 seen;
uniform sampler2D picture0, picture1;
uniform vec4 place[2];   // what of the picture: its corner, its size
uniform vec4 plain[2];   // a colour in place of a picture, when the last one is 1
uniform mat3 colours[2];
uniform float added[2];
uniform float mixed;     // how much of the first is seen over the second
uniform vec4 veil;

vec3 look(sampler2D picture, vec4 place, vec4 plain, mat3 colours, float added) {
  if (plain.a > 0.5) return plain.rgb;
  vec2 from = place.xy + at * place.zw;
  bool inside = all(greaterThanEqual(from, vec2(0.0))) && all(lessThanEqual(from, vec2(1.0)));
  vec3 colour = inside ? texture(picture, from).rgb : vec3(0.0);
  return clamp(colours * colour + added, 0.0, 1.0);
}

void main() {
  vec3 colour = look(picture0, place[0], plain[0], colours[0], added[0]);
  if (mixed < 1.0)
    colour = mix(look(picture1, place[1], plain[1], colours[1], added[1]), colour, mixed);
  seen = vec4(mix(colour, veil.rgb, veil.a), 1.0);
}`;

export type Box = [x: number, y: number, width: number, height: number];

/** What of a picture is seen in the film, from its top left corner; beyond 0 to 1: black bars.
 * A shape close to the film's fills it, as the server does (`media/framing.py`). */
export function placeOf(view: Piece["view"], picture: number, film: number, gap: number): Box {
  const close = Math.abs(picture / film - 1) < gap;
  const cover = view.fit === "fill" || close;
  const wider = picture > film;
  const size = cover === wider ? [film / picture, 1] : [1, picture / film];
  const [w, h] = [size[0]! / view.zoom, size[1]! / view.zoom];
  const corner = (whole: number, seen: number, side: number) =>
    (1 - whole) / 2 + ((whole - seen) * (1 + side)) / 2;
  return [corner(size[0]!, w, view.x), corner(size[1]!, h, view.y), w, h];
}

export interface Layer {
  piece: Piece;
  /** The image of its clip there now; null: nothing yet. */
  picture: HTMLVideoElement | HTMLImageElement | null;
}

type Colour = [red: number, green: number, blue: number];
const rgb = (hex: string) =>
  [1, 3, 5].map((n) => parseInt(hex.slice(n, n + 2), 16) / 255) as Colour;

export class FilmScreen {
  private readonly gl: WebGL2RenderingContext;
  private readonly program: WebGLProgram;
  private readonly textures: WebGLTexture[];
  private readonly held: (Layer["picture"] | null)[] = [null, null];

  /** Throws when the browser cannot draw it. */
  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly gap: number,
  ) {
    const gl = canvas.getContext("webgl2", { alpha: false, antialias: false });
    if (!gl) throw new Error("no webgl2");
    this.gl = gl;
    const program = gl.createProgram();
    for (const [kind, source] of [
      [gl.VERTEX_SHADER, VERTEX],
      [gl.FRAGMENT_SHADER, FRAGMENT],
    ] as const) {
      const shader = gl.createShader(kind)!;
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS) && !gl.isContextLost())
      throw new Error(gl.getProgramInfoLog(program) ?? "the drawing program does not link");
    gl.useProgram(program);
    this.program = program;
    gl.bindVertexArray(gl.createVertexArray());
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.BROWSER_DEFAULT_WEBGL);
    this.textures = [0, 1].map((unit) => {
      const texture = gl.createTexture();
      gl.activeTexture(gl.TEXTURE0 + unit);
      gl.bindTexture(gl.TEXTURE_2D, texture);
      for (const [name, value] of [
        [gl.TEXTURE_MIN_FILTER, gl.LINEAR],
        [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
        [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE],
        [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
      ] as const)
        gl.texParameteri(gl.TEXTURE_2D, name, value);
      gl.uniform1i(gl.getUniformLocation(program, `picture${unit}`), unit);
      return texture;
    });
  }

  private at(name: string) {
    return this.gl.getUniformLocation(this.program, name);
  }

  private lay(n: 0 | 1, { piece, picture }: Layer): void {
    const { gl } = this;
    const colour: Colour = piece.kind === "colour" ? rgb(piece.colour) : [0, 0, 0];
    let there = false;
    if (piece.kind !== "colour" && picture) {
      const video = picture instanceof HTMLVideoElement;
      const [w, h] = video
        ? [picture.videoWidth, picture.videoHeight]
        : [picture.naturalWidth, picture.naturalHeight];
      // Between two images of a clip there may be none: what was drawn last stays.
      const fresh = w > 0 && (video ? picture.readyState >= 2 : picture.complete);
      if (fresh && (video || this.held[n] !== picture)) {
        gl.activeTexture(gl.TEXTURE0 + n);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, picture);
        this.held[n] = picture;
      }
      there = this.held[n] === picture;
      if (there && h)
        gl.uniform4fv(
          this.at(`place[${n}]`),
          placeOf(piece.view, w / h, this.canvas.width / this.canvas.height, this.gap),
        );
    }
    gl.uniform4f(this.at(`plain[${n}]`), ...colour, there ? 0 : 1);
    const m = gradeMatrix(piece.grade);
    // By columns, as the card wants it.
    const columns = [0, 1, 2].flatMap((c) => m.map((row) => row[c]!));
    gl.uniformMatrix3fv(this.at(`colours[${n}]`), false, columns);
    gl.uniform1f(this.at(`added[${n}]`), m[0]![3]!);
  }

  draw(
    top: Layer,
    under: Layer | null,
    mixed: number,
    veil: { colour: string; opacity: number } | null,
  ) {
    const { gl } = this;
    if (gl.isContextLost()) return;
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    this.lay(0, top);
    if (under) this.lay(1, under);
    gl.uniform1f(this.at("mixed"), under ? mixed : 1);
    const tone = veil?.colour === "white" ? 1 : 0;
    gl.uniform4f(this.at("veil"), tone, tone, tone, veil?.opacity ?? 0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  close(): void {
    for (const texture of this.textures) this.gl.deleteTexture(texture);
    this.gl.deleteProgram(this.program);
  }
}
