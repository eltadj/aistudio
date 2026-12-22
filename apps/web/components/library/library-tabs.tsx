import Link from "next/link";
import { cn } from "@/lib/utils";

const TABS = [
  { id: "entities", label: "Éléments", path: "library" },
  { id: "gallery", label: "Galerie", path: "library/gallery" },
] as const;

/** The two sides of the library: what the universe is made of, and every image of it (S11). */
export function LibraryTabs({
  universeSlug,
  current,
}: {
  universeSlug: string;
  current: (typeof TABS)[number]["id"];
}) {
  return (
    <nav aria-label="Vues de la bibliothèque" className="flex rounded-chip bg-panel p-0.5">
      {TABS.map((tab) => (
        <Link
          key={tab.id}
          href={`/u/${universeSlug}/${tab.path}`}
          aria-current={tab.id === current ? "page" : undefined}
          className={cn(
            "flex h-8 items-center rounded-[calc(var(--radius-chip)-2px)] px-3 text-sm",
            tab.id === current
              ? "bg-overlay font-medium text-ink"
              : "text-ink-muted hover:text-ink",
          )}
        >
          {tab.label}
        </Link>
      ))}
    </nav>
  );
}
