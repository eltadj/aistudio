"use client";

import { LogOut } from "lucide-react";
import { useTransition } from "react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { initials } from "@/lib/entity";

/** Signed-in user and sign-out (Auth.js server action). */
export function UserMenu({ email, logout }: { email: string; logout: () => Promise<void> }) {
  const [pending, startTransition] = useTransition();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={`Compte : ${email}`}
        className="flex size-8 shrink-0 items-center justify-center rounded-full border border-line-strong bg-raised text-xs font-semibold text-ink hover:bg-overlay"
      >
        <span aria-hidden="true">{initials(email.split("@")[0]!.replace(/[._-]+/g, " "))}</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel data-testid="current-user" className="truncate">
          {email}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem disabled={pending} onSelect={() => startTransition(() => logout())}>
          <LogOut aria-hidden="true" />
          Se déconnecter
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
