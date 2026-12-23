"use client";

import { ChevronDown, Diamond, Plus } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useUniverses } from "@/lib/queries";
import { switchUniverseHref } from "@/lib/spaces";
import { useFrame } from "./frame-provider";

/** Universe picker of the top bar; picking one keeps the current space. */
export function UniverseSwitcher() {
  const { universe, chooseUniverse } = useFrame();
  const universes = useUniverses();
  const router = useRouter();
  const pathname = usePathname();
  const current = universes.data?.find((u) => u.slug === universe);
  const label = current?.name ?? (universes.data?.length === 0 ? "Aucun univers" : universe);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        data-testid="universe-switcher"
        className="flex h-8 max-w-56 items-center gap-2 rounded-chip px-2 text-sm font-semibold text-ink hover:bg-raised"
      >
        <Diamond aria-hidden="true" className="size-3.5 shrink-0 fill-ink" />
        <span className="truncate">{label ?? "Choisir un univers"}</span>
        <ChevronDown aria-hidden="true" className="size-3.5 shrink-0 text-ink-muted" />
        <span className="sr-only">, changer d&apos;univers</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuLabel>Univers</DropdownMenuLabel>
        {/* The list scrolls; « Nouvel univers » stays in view however many universes. */}
        <DropdownMenuRadioGroup
          className="max-h-[min(60vh,24rem)] overflow-y-auto"
          value={universe ?? ""}
          onValueChange={(slug) => {
            chooseUniverse(slug);
            // From the home, there is nowhere to go: a click made meanwhile would be lost.
            const href = switchUniverseHref(pathname, slug);
            if (href !== pathname) router.push(href);
          }}
        >
          {(universes.data ?? []).map((u) => (
            <DropdownMenuRadioItem key={u.id} value={u.slug}>
              {u.name}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => router.push("/welcome")}>
          <Plus aria-hidden="true" />
          Nouvel univers
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
