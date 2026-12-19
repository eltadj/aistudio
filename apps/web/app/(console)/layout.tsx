import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { auth } from "@/auth";
import { Shell } from "@/components/frame/shell";
import { Providers } from "@/components/providers";
import { isAllowed, serverAllowlist } from "@/lib/allowlist";
import { FRAME_COOKIE, UNIVERSE_COOKIE, parseFrame, parseUniverseCookie } from "@/lib/frame";
import { logout } from "./actions";

/** Console: the permanent frame (docs/plan.md 17.3) around every page. */
export default async function ConsoleLayout({ children }: { children: ReactNode }) {
  const session = await auth();
  const email = session?.user?.email;
  // Re-checked on every request: removing an e-mail from ALLOWED_EMAILS revokes access.
  if (!email || !isAllowed(email, serverAllowlist())) redirect("/login");

  const jar = await cookies();
  return (
    <Providers>
      <Shell
        email={email}
        logout={logout}
        initialFrame={parseFrame(jar.get(FRAME_COOKIE)?.value)}
        initialUniverse={parseUniverseCookie(jar.get(UNIVERSE_COOKIE)?.value)}
      >
        {children}
      </Shell>
    </Providers>
  );
}
