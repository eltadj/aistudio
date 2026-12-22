/**
 * Changes the query of the page shown, at once (ST-23). `router.replace` would ask the server
 * for the page again before the screen follows: a click on an image, then on « Choisir ce
 * concept », could still act on the former image. Next keeps `useSearchParams` in step with
 * the history API. Only for a view of the same page whose data comes from the browser.
 */
export function replaceUrl(url: string): void {
  window.history.replaceState(null, "", url);
}
