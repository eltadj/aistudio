/** Display formats shared by every screen (French locale, the studio's working language). */

const NNBSP = "\u202f"; // narrow no-break space, as French typography puts before "$" and "%"

const twoDecimals = new Intl.NumberFormat("fr-FR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** "0,16 $", "12,40 $", "< 0,01 $" for a positive amount that rounds to zero. */
export function formatUsd(usd: number): string {
  if (!Number.isFinite(usd)) throw new RangeError(`not a finite amount: ${usd}`);
  if (usd > 0 && usd < 0.005) return `<${NNBSP}0,01${NNBSP}$`;
  return `${twoDecimals.format(usd)}${NNBSP}$`;
}

/** "42 %" for a ratio in [0, 1], clamped. */
export function formatPercent(ratio: number): string {
  const clamped = Math.min(1, Math.max(0, ratio));
  return `${Math.round(clamped * 100)}${NNBSP}%`;
}

/**
 * Name of a view angle, from `view_yaw` (-180..180, 0 = facing the camera), as the
 * planner rounds it: within 22° of a named view.
 */
export function yawLabel(yaw: number): string {
  if (!Number.isInteger(yaw) || yaw < -180 || yaw > 180) {
    throw new RangeError(`view_yaw must be an integer in -180..180: ${yaw}`);
  }
  const a = Math.abs(yaw);
  if (a <= 22) return "Face";
  if (a <= 67) return "Trois-quarts";
  if (a <= 112) return "Profil";
  if (a <= 157) return "Trois-quarts dos";
  return "Dos";
}

/** "45°", "−90°" (true minus sign, which the embedded font draws as wide as the digits). */
export function formatYaw(yaw: number): string {
  return `${yaw < 0 ? "\u2212" : ""}${Math.abs(yaw)}°`;
}

/** A cap or a round amount: "30 $", "150 $", "4,20 $". */
export function formatUsdShort(usd: number): string {
  if (!Number.isFinite(usd)) throw new RangeError(`not a finite amount: ${usd}`);
  return Number.isInteger(usd) ? `${usd}${NNBSP}$` : formatUsd(usd);
}

/** How long ago, in words: "à l’instant", "il y a 5 min", "il y a 23 h", "il y a 3 j". The same
 * in every time zone, so an old failure is never taken for a new one (ST-26). */
export function formatAgo(iso: string, now: number): string {
  const minutes = Math.floor((now - Date.parse(iso)) / 60_000);
  if (!(minutes >= 1)) return "à l’instant";
  if (minutes < 60) return `il y a ${minutes} min`;
  if (minutes < 48 * 60) return `il y a ${Math.floor(minutes / 60)} h`;
  return `il y a ${Math.floor(minutes / (24 * 60))} j`;
}
