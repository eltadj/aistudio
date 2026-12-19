import { initials, seedHue } from "@/lib/entity";
import { cn } from "@/lib/utils";

/**
 * A thumbnail at the media's real ratio. Without a source it draws a stable placeholder
 * (colour from the seed, initials), so galleries and captures never depend on the network.
 */
export function Thumb({
  src,
  alt,
  seed,
  label,
  ratio = "1 / 1",
  rounded = "rounded-chip",
  className,
}: {
  src?: string | null;
  alt: string;
  seed: string;
  /** Text for the placeholder; initials of `alt` by default. */
  label?: string;
  ratio?: string;
  rounded?: string;
  className?: string;
}) {
  const style = { aspectRatio: ratio };
  if (src) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs, sized by ratio
      <img
        src={src}
        alt={alt}
        style={style}
        className={cn("block object-cover", rounded, className)}
        draggable={false}
      />
    );
  }
  const hue = seedHue(seed);
  // An empty alt marks a decorative thumbnail (the name is next to it): hidden from readers.
  const a11y = alt ? { role: "img", "aria-label": alt } : { "aria-hidden": true };
  return (
    <span
      {...a11y}
      style={{
        ...style,
        backgroundImage: `linear-gradient(135deg, hsl(${hue} 45% 34%), hsl(${(hue + 40) % 360} 50% 18%))`,
      }}
      className={cn(
        "flex items-center justify-center overflow-hidden text-[0.6em] font-semibold text-white/90 select-none",
        rounded,
        className,
      )}
    >
      <span aria-hidden="true">{label ?? initials(alt)}</span>
    </span>
  );
}
