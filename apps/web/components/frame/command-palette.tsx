"use client";

import {
  CircleCheck,
  CircleDollarSign,
  Clapperboard,
  Diamond,
  FlaskConical,
  House,
  LayoutGrid,
  type LucideIcon,
  Orbit,
  Plus,
} from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandShortcut,
} from "@/components/ui/command";
import { useUniverses } from "@/lib/queries";
import { SPACES, type SpaceId, spaceHref, switchUniverseHref } from "@/lib/spaces";
import { useFrame } from "./frame-provider";

const ICONS: Record<SpaceId, LucideIcon> = {
  home: House,
  lab: FlaskConical,
  library: LayoutGrid,
  world: Orbit,
  production: Clapperboard,
  inbox: CircleCheck,
  costs: CircleDollarSign,
};

/**
 * ⌘K palette (docs/plan.md 17.3): go to a space, open a universe, create. Mentions and
 * actions join it with U1-06.
 */
export function CommandPalette() {
  const { paletteOpen, setPaletteOpen, universe, chooseUniverse } = useFrame();
  const universes = useUniverses();
  const router = useRouter();
  const pathname = usePathname();
  const go = (href: string) => {
    setPaletteOpen(false);
    router.push(href);
  };
  return (
    <CommandDialog
      open={paletteOpen}
      onOpenChange={setPaletteOpen}
      title="Palette de commandes"
      description="Aller à un espace, ouvrir un univers, créer."
    >
      <CommandInput placeholder="Rechercher, aller à…" aria-label="Commande" />
      <CommandList>
        <CommandEmpty>Aucun résultat.</CommandEmpty>
        <CommandGroup heading="Aller à">
          {SPACES.map((space) => {
            const href = spaceHref(space, universe);
            const Icon = ICONS[space.id];
            return (
              <CommandItem
                key={space.id}
                value={`aller ${space.label}`}
                keywords={[space.id]}
                disabled={!href}
                onSelect={() => href && go(href)}
              >
                <Icon aria-hidden="true" />
                {space.label}
                <CommandShortcut>G {space.key.toUpperCase()}</CommandShortcut>
              </CommandItem>
            );
          })}
        </CommandGroup>
        {(universes.data?.length ?? 0) > 0 && (
          <CommandGroup heading="Univers">
            {universes.data!.map((u) => (
              <CommandItem
                key={u.id}
                value={`univers ${u.name}`}
                keywords={[u.slug]}
                onSelect={() => {
                  chooseUniverse(u.slug);
                  go(switchUniverseHref(pathname, u.slug));
                }}
              >
                <Diamond aria-hidden="true" />
                {u.name}
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        <CommandGroup heading="Créer">
          <CommandItem value="créer nouvel univers" onSelect={() => go("/welcome")}>
            <Plus aria-hidden="true" />
            Nouvel univers
          </CommandItem>
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
