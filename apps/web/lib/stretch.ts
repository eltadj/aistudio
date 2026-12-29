/**
 * A sound faster or slower at the same pitch, as the film's file will have it (FFmpeg `atempo`):
 * short overlapping windows, each taken where it goes on best from the one before (WSOLA).
 */
export function stretch(
  channels: readonly Float32Array[],
  speed: number,
  sampleRate: number,
): Float32Array<ArrayBuffer>[] {
  const length = channels[0]?.length ?? 0;
  const out = Math.max(Math.round(length / speed), 1);
  const made = channels.map(() => new Float32Array(out));
  if (length === 0) return made;
  const half = Math.round(sampleRate / 47); // windows of 43 ms, half over the next
  const reach = Math.round(half / 2);
  const rise = Float32Array.from({ length: half }, (_, n) => n / half);
  const first = channels[0]!;
  let follow = 0; // where the last window would have gone on
  for (let at = 0; at < out; at += half) {
    const ideal = Math.round(at * speed);
    let best = ideal;
    if (at > 0) {
      let most = -Infinity;
      for (let from = ideal - reach; from <= ideal + reach; from += 4) {
        if (from < 0) continue;
        let alike = 0;
        for (let n = 0; n < half; n += 4)
          alike += (first[from + n] ?? 0) * (first[follow + n] ?? 0);
        if (alike > most) [most, best] = [alike, from];
      }
    }
    channels.forEach((channel, c) => {
      const target = made[c]!;
      for (let n = 0; n < half && at + n < out; n++) {
        const fresh = channel[best + n] ?? 0;
        const before = channel[follow + n] ?? 0;
        target[at + n] = at === 0 ? fresh : before + (fresh - before) * rise[n]!;
      }
    });
    follow = best + half;
  }
  return made;
}

/** The loudest of each stretch, from 0 to 1: what the drawing of a sound needs. */
export function peaks(
  channels: readonly Float32Array[],
  sampleRate: number,
  perS: number,
): number[] {
  const each = sampleRate / perS;
  const count = Math.ceil((channels[0]?.length ?? 0) / each);
  return Array.from({ length: count }, (_, n) => {
    let most = 0;
    for (const channel of channels)
      for (let i = Math.floor(n * each); i < Math.min((n + 1) * each, channel.length); i += 4)
        most = Math.max(most, Math.abs(channel[i]!));
    return Math.min(most, 1);
  });
}
