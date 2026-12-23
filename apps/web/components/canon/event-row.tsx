"use client";

import type { LucideIcon } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";

export interface Who {
  slug: string;
  name: string;
  thumbnail_asset_id: string | null;
}

/** Their portrait and name, before what happens to them; a link when `href` is given. */
export function WhoCell({ who, href }: { who: Who; href?: string }) {
  const inner = (
    <>
      <Thumb
        src={who.thumbnail_asset_id ? assetContentUrl(who.thumbnail_asset_id) : null}
        alt=""
        label={who.name.slice(0, 1)}
        seed={who.slug}
        className="size-7 shrink-0 text-base"
      />
      <span className="truncate font-medium">{who.name}</span>
    </>
  );
  const box = "flex min-w-0 items-center gap-2.5";
  return href ? (
    <Link href={href} className={`${box} hover:underline`}>
      {inner}
    </Link>
  ) : (
    <span className={box}>{inner}</span>
  );
}

/** One event: whom it happens to, then what it says. */
export function EventRow({
  who,
  href,
  icon: Icon,
  children,
  ...rest
}: {
  who: Who | null;
  href?: string;
  /** What it is about, when it happens to no one in particular. */
  icon?: LucideIcon;
  children: ReactNode;
} & Record<`data-${string}`, string | undefined>) {
  return (
    <li
      {...rest}
      className="grid items-center gap-x-4 gap-y-1 py-2 text-sm sm:grid-cols-[11rem_minmax(0,1fr)]"
    >
      {who ? (
        <WhoCell who={who} href={href} />
      ) : (
        <span aria-hidden="true" className="hidden size-7 items-center justify-center sm:flex">
          {Icon && <Icon className="size-4 text-ink-muted" />}
        </span>
      )}
      <div className="min-w-0">{children}</div>
    </li>
  );
}
