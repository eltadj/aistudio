import type { ReactNode } from "react";
import { redirect } from "next/navigation";
import { auth } from "@/auth";
import { ChatPanel } from "@/components/chat-panel";
import { Nav } from "@/components/nav";
import { Providers } from "@/components/providers";
import { isAllowed, serverAllowlist } from "@/lib/allowlist";

/** Console shell: navigation, the episode or world in the centre, chat on the right. */
export default async function ConsoleLayout({ children }: { children: ReactNode }) {
  const session = await auth();
  const email = session?.user?.email;
  // Re-checked on every request: removing an e-mail from ALLOWED_EMAILS revokes access.
  if (!email || !isAllowed(email, serverAllowlist())) redirect("/login");

  return (
    <Providers>
      <div className="grid h-screen grid-cols-[14rem_1fr_22rem]">
        <Nav email={email} />
        <main className="overflow-y-auto">{children}</main>
        <ChatPanel />
      </div>
    </Providers>
  );
}
