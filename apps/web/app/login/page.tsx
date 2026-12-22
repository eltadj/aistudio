import { AuthError } from "next-auth";
import { redirect } from "next/navigation";
import { devLoginEnabled, googleEnabled, signIn } from "@/auth";
import { Button } from "@/components/ui/button";

const MESSAGES: Record<string, string> = {
  AccessDenied: "Accès refusé : cet e-mail n'est pas autorisé.",
  CredentialsSignin: "Identifiants invalides.",
  Configuration: "Authentification mal configurée (voir AUTH_SECRET et les fournisseurs).",
};

async function devLogin(formData: FormData) {
  "use server";
  try {
    await signIn("dev", { email: String(formData.get("email") ?? ""), redirectTo: "/" });
  } catch (error) {
    if (error instanceof AuthError) redirect(`/login?error=${error.type}`);
    throw error; // Next.js redirects are thrown too
  }
}

async function googleLogin() {
  "use server";
  await signIn("google", { redirectTo: "/" });
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  const { error } = await searchParams;
  const message = error ? (MESSAGES[error] ?? "Connexion impossible.") : null;

  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <div className="w-full max-w-sm rounded-card border border-line bg-panel p-6">
        <h1 className="mb-1 text-xl font-semibold">AI Animation Studio</h1>
        <p className="mb-6 text-sm text-ink-muted">Connexion réservée au créateur.</p>

        {message && (
          <p
            role="alert"
            data-testid="login-error"
            className="mb-4 rounded-chip bg-danger-soft px-3 py-2 text-sm text-danger"
          >
            {message}
          </p>
        )}

        {googleEnabled && (
          <form action={googleLogin} className="mb-4">
            <Button type="submit" size="lg" className="w-full">
              Continuer avec Google
            </Button>
          </form>
        )}

        {devLoginEnabled && (
          <form action={devLogin} className="space-y-3">
            <label className="block text-sm">
              <span className="mb-1 block text-ink-muted">E-mail</span>
              <input
                name="email"
                type="email"
                required
                autoComplete="email"
                className="h-10 w-full rounded-chip border border-line-strong bg-raised px-3 text-sm"
              />
            </label>
            <Button type="submit" size="lg" variant="outline" className="w-full">
              Se connecter (développement)
            </Button>
          </form>
        )}

        {!googleEnabled && !devLoginEnabled && (
          <p className="text-sm text-cost">
            Aucun fournisseur de connexion configuré (AUTH_GOOGLE_ID ou AUTH_DEV_LOGIN).
          </p>
        )}
      </div>
    </main>
  );
}
