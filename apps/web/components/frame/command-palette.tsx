"use client";

import {
  CircleCheck,
  CircleDollarSign,
  Clapperboard,
  Diamond,
  FlaskConical,
  Gauge,
  House,
  LayoutGrid,
  type LucideIcon,
  Orbit,
  Plus,
} from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import type { MentionEntity } from "@/components/studio/mention-pill";
import { Thumb } from "@/components/studio/thumb";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandShortcut,
} from "@/components/ui/command";
import { ENTITY_KIND_LABELS } from "@/lib/entity";
import { mentionQuery } from "@/lib/mentions";
import { useMentionSearch, useUniverses } from "@/lib/queries";
import { SPACES, type SpaceId, spaceHref, switchUniverseHref } from "@/lib/spaces";
import { useFrame } from "./frame-provider";

const ICONS: Record<SpaceId, LucideIcon> = {
  home: House,
  lab: FlaskConical,
  library: LayoutGrid,
  world: Orbit,
  production: Clapperboard,
  inbox: CircleCheck,
  quality: Gauge,
  costs: CircleDollarSign,
};

const entityValue = (entity: MentionEntity) => `entité ${entity.id}`;

function EntityItem({
  entity,
  verb,
  onSelect,
}: {
  entity: MentionEntity;
  verb: string;
  onSelect: () => void;
}) {
  return (
    <CommandItem
      value={entityValue(entity)}
      forceMount
      onSelect={onSelect}
      data-testid="palette-entity"
      data-entity-id={entity.id}
    >
      <Thumb
        src={entity.thumbnailUrl}
        alt=""
        seed={entity.id}
        label={entity.name.charAt(0).toUpperCase()}
        rounded={entity.kind === "character" ? "rounded-full" : "rounded"}
        className="size-6 shrink-0 text-[0.6rem]"
      />
      <span className="sr-only">{verb} </span>
      <span className="truncate">{entity.name}</span>
      {entity.kind && (
        <span className="text-xs text-ink-muted">{ENTITY_KIND_LABELS[entity.kind]}</span>
      )}
      {entity.lifecycle && (
        <LifecycleBadge lifecycle={entity.lifecycle} size="mini" className="ml-auto" />
      )}
    </CommandItem>
  );
}

/**
 * ⌘K palette (docs/plan.md 17.3, S20): go to a space, open a universe or an entity, create.
 * Starting with `@` mentions an entity in the message to Claude instead.
 */
export function CommandPalette() {
  const { paletteOpen, setPaletteOpen, universe, universeId, chooseUniverse, mentionInClaude } =
    useFrame();
  const universes = useUniverses();
  const router = useRouter();
  const pathname = usePathname();
  const [search, setSearch] = useState("");
  const mention = mentionQuery(search);
  const query = (mention ?? search).trim();
  const entities = useMentionSearch(
    universeId,
    query,
    paletteOpen && (mention !== null || query.length > 0),
  );
  const found = (mention !== null || query.length > 0 ? entities.data : undefined) ?? [];
  // Entities arrive after the query: their first one becomes the highlighted item (the
  // arrows still move it). Adjusted during render, as React advises for derived state.
  const [highlighted, setHighlighted] = useState("");
  const firstEntity = found[0] ? entityValue(found[0]) : null;
  const [lastFirst, setLastFirst] = useState<string | null>(null);
  if (firstEntity !== lastFirst) {
    setLastFirst(firstEntity);
    if (firstEntity) setHighlighted(firstEntity);
  }
  const open = (next: boolean) => {
    setPaletteOpen(next);
    if (!next) setSearch("");
  };
  const go = (href: string) => {
    open(false);
    router.push(href);
  };

  const mentioning = mention !== null;
  return (
    <CommandDialog
      open={paletteOpen}
      onOpenChange={open}
      title="Palette de commandes"
      description="Aller à un espace, ouvrir un univers ou une entité, créer ; @ pour mentionner."
      shouldFilter={!mentioning}
      value={highlighted}
      onValueChange={setHighlighted}
    >
      <CommandInput
        value={search}
        onValueChange={setSearch}
        placeholder="Rechercher, aller à… (@ pour mentionner)"
        aria-label="Commande"
      />
      <CommandList>
        {found.length === 0 && (
          <CommandEmpty>
            {mentioning && !universeId
              ? "Ouvrez un univers pour mentionner ses entités."
              : "Aucun résultat."}
          </CommandEmpty>
        )}
        {found.length > 0 && (mentioning || universe) && (
          <CommandGroup
            heading={mentioning ? "Mentionner dans le message à Claude" : "Entités"}
            forceMount
          >
            {found.map((entity) => (
              <EntityItem
                key={entity.id}
                entity={entity}
                verb={mentioning ? "Mentionner" : "Ouvrir"}
                onSelect={() => {
                  if (mentioning) {
                    open(false);
                    mentionInClaude(entity);
                  } else {
                    go(`/u/${universe}/library/${entity.slug ?? entity.id}`);
                  }
                }}
              />
            ))}
          </CommandGroup>
        )}
        {!mentioning && (
          <>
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
          </>
        )}
      </CommandList>
    </CommandDialog>
  );
}
