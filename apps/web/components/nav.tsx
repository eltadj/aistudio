import Link from "next/link";
import { signOut } from "@/auth";

const LINKS = [
  { href: "/", label: "Accueil" },
  { href: "/review", label: "File de revue" },
  { href: "/change-sets", label: "Change sets" },
  { href: "/costs", label: "Coûts" },
];

async function logout() {
  "use server";
  await signOut({ redirectTo: "/login" });
}

export function Nav({ email }: { email: string }) {
  return (
    <nav
      aria-label="Navigation principale"
      className="flex h-full flex-col border-r border-neutral-800 bg-neutral-900/60 p-4"
    >
      <Link href="/" className="mb-6 text-sm font-semibold tracking-wide text-neutral-100">
        AI Animation Studio
      </Link>
      <ul className="flex-1 space-y-1">
        {LINKS.map((link) => (
          <li key={link.href}>
            <Link
              href={link.href}
              className="block rounded-md px-2 py-1.5 text-sm text-neutral-300 hover:bg-neutral-800 hover:text-white"
            >
              {link.label}
            </Link>
          </li>
        ))}
      </ul>
      <div className="border-t border-neutral-800 pt-3 text-xs text-neutral-400">
        <p data-testid="current-user" className="mb-2 truncate">
          {email}
        </p>
        <form action={logout}>
          <button type="submit" className="text-neutral-300 underline hover:text-white">
            Se déconnecter
          </button>
        </form>
      </div>
    </nav>
  );
}
