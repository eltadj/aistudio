/** The eight spaces of the studio (docs/plan.md 17.2 and 17.3) and how to reach them. */

export type SpaceId =
  "home" | "lab" | "library" | "world" | "production" | "inbox" | "quality" | "costs";

export interface Space {
  id: SpaceId;
  label: string;
  /** Letter after `G` (docs/plan.md 17.11). */
  key: string;
  /** Universe spaces live under /u/[universe]/; global ones do not. */
  scope: "global" | "universe";
  /** Absolute path (global) or segment under /u/[universe]/ (universe). */
  path: string;
}

export const SPACES: readonly Space[] = [
  { id: "home", label: "Accueil", key: "a", scope: "global", path: "/" },
  { id: "lab", label: "Creative Lab", key: "l", scope: "universe", path: "lab" },
  { id: "world", label: "World Engine", key: "w", scope: "universe", path: "world" },
  { id: "library", label: "Bibliothèque", key: "b", scope: "universe", path: "library" },
  { id: "production", label: "Production", key: "p", scope: "universe", path: "production" },
  { id: "inbox", label: "À valider", key: "v", scope: "global", path: "/inbox" },
  { id: "quality", label: "Qualité", key: "q", scope: "global", path: "/quality" },
  { id: "costs", label: "Coûts", key: "c", scope: "global", path: "/costs" },
];

/** The spaces at the foot of the rail: what waits for a person, what it is worth, what it costs. */
export const FOOT_SPACES: readonly SpaceId[] = ["inbox", "quality", "costs"];

export function spaceById(id: SpaceId): Space {
  const space = SPACES.find((s) => s.id === id);
  if (!space) throw new Error(`unknown space ${id}`);
  return space;
}

/** Link to a space; null for a universe space while no universe is chosen. */
export function spaceHref(space: Space, universe: string | null): string | null {
  if (space.scope === "global") return space.path;
  return universe ? `/u/${encodeURIComponent(universe)}/${space.path}` : null;
}

const UNIVERSE_PATH = /^\/u\/([^/]+)(?:\/([^/?#]+))?/;

/** Slug of the universe in a pathname, if any. */
export function universeFromPath(pathname: string): string | null {
  const match = UNIVERSE_PATH.exec(pathname);
  return match ? decodeURIComponent(match[1]!) : null;
}

/** Space a pathname belongs to; episodes and shots (/e/…) are part of Production. */
export function activeSpace(pathname: string): SpaceId | null {
  if (pathname === "/") return "home";
  if (pathname.startsWith("/e/")) return "production";
  const match = UNIVERSE_PATH.exec(pathname);
  if (match) {
    const space = SPACES.find((s) => s.scope === "universe" && s.path === match[2]);
    return space?.id ?? null;
  }
  const global = SPACES.find(
    (s) => s.scope === "global" && s.path !== "/" && pathname.startsWith(s.path),
  );
  return global?.id ?? null;
}

/**
 * Where to go when another universe is picked: the same space in that universe (its top
 * page: an entity of one universe means nothing in another), else the library.
 */
export function switchUniverseHref(pathname: string, universe: string): string {
  const current = activeSpace(pathname);
  if (current === "home") return "/"; // home shows the chosen universe (S1, L2-10)
  const space =
    current && spaceById(current).scope === "universe" ? spaceById(current) : spaceById("library");
  return spaceHref(space, universe)!;
}
