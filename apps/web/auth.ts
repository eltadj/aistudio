/**
 * Auth.js (v5): a single creator, allowed by e-mail (docs/plan.md, sections 4 and 19).
 * Production signs in with Google; AUTH_DEV_LOGIN=true adds an e-mail-only login for local
 * development and end-to-end tests (refused when STUDIO_ENV=prod). Either way the e-mail
 * must be on ALLOWED_EMAILS.
 */
import NextAuth, { type NextAuthConfig } from "next-auth";
import Credentials from "next-auth/providers/credentials";
import Google from "next-auth/providers/google";
import { isAllowed, serverAllowlist } from "@/lib/allowlist";

export const devLoginEnabled =
  process.env.AUTH_DEV_LOGIN === "true" && process.env.STUDIO_ENV !== "prod";
export const googleEnabled = Boolean(process.env.AUTH_GOOGLE_ID && process.env.AUTH_GOOGLE_SECRET);

const providers: NextAuthConfig["providers"] = [];
if (googleEnabled) providers.push(Google);
if (devLoginEnabled) {
  providers.push(
    Credentials({
      id: "dev",
      name: "Connexion de développement",
      credentials: { email: { label: "E-mail", type: "email" } },
      authorize: async (credentials) => {
        const email = String(credentials?.email ?? "")
          .trim()
          .toLowerCase();
        return email ? { id: email, email, name: email } : null;
      },
    }),
  );
}

export const { handlers, auth, signIn, signOut } = NextAuth({
  providers,
  session: { strategy: "jwt", maxAge: 12 * 60 * 60 },
  pages: { signIn: "/login", error: "/login" },
  callbacks: {
    signIn: ({ user }) => isAllowed(user.email, serverAllowlist()),
  },
});
