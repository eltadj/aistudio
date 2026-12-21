/** « Animer cette image » (ST-11): a video whose first frame is a chosen image.
 *
 * The image goes into the prompt as a dropped reference (a `ref` segment): the planner gives
 * it the `keyframe` role, and a video carrying a single keyframe and nothing else is sent to
 * the model's image-to-video route with the image as its first frame (ST-10). The composer
 * opens in video mode with that prompt; the person describes the movement, sees the estimate
 * and launches. The choice lives in the exploration's URL (`?animate=<asset id>`).
 */
import type { PromptDoc } from "@studio/ts-types/ir";

export const ANIMATE_PARAM = "animate";
export const ANIMATE_TEXT = " prend vie : un mouvement simple et naturel, caméra fixe.";

/** The prompt a video of `assetId` starts from: the image, then a movement to rewrite. */
export function animatePrompt(assetId: string): PromptDoc {
  return {
    segments: [
      { kind: "ref", asset_id: assetId },
      { kind: "text", text: ANIMATE_TEXT },
    ],
    language: "fr",
  };
}

/** The image to animate, from the URL; null when none (or not a UUID). */
export function parseAnimate(params: URLSearchParams): string | null {
  const value = params.get(ANIMATE_PARAM);
  return value && /^[0-9a-f-]{36}$/i.test(value) ? value : null;
}

/** The query with `?animate=` set to `assetId`, or removed when null; other keys stay. */
export function withAnimate(search: string, assetId: string | null): string {
  const params = new URLSearchParams(search);
  if (assetId) params.set(ANIMATE_PARAM, assetId);
  else params.delete(ANIMATE_PARAM);
  const query = params.toString();
  return query ? `?${query}` : "";
}
