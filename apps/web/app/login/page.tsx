import { AuthError } from "next-auth";
import { redirect } from "next/navigation";
import { devLoginEnabled, googleEnabled, signIn } from "@/auth";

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
      <div className="w-full max-w-sm rounded-xl border border-neutral-800 bg-neutral-900 p-6 shadow-lg">
        <h1 className="mb-1 text-xl font-semibold">AI Animation Studio</h1>
        <p className="mb-6 text-sm text-neutral-400">Connexion réservée au créateur.</p>

        {message && (
          <p
            role="alert"
            data-testid="login-error"
            className="mb-4 rounded-md bg-red-950 px-3 py-2 text-sm text-red-200"
          >
            {message}
          </p>
        )}

        {googleEnabled && (
          <form action={googleLogin} className="mb-4">
            <button
              type="submit"
              className="w-full rounded-md bg-neutral-100 px-3 py-2 text-sm font-medium text-neutral-900 hover:bg-white"
            >
              Continuer avec Google
            </button>
          </form>
        )}

        {devLoginEnabled && (
          <form action={devLogin} className="space-y-3">
            <label className="block text-sm">
              <span className="mb-1 block text-neutral-300">E-mail</span>
              <input
                name="email"
                type="email"
                required
                autoComplete="email"
                className="w-full rounded-md border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm outline-none focus:border-neutral-400"
              />
            </label>
            <button
              type="submit"
              className="w-full rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium hover:bg-indigo-500"
            >
              Se connecter (développement)
            </button>
          </form>
        )}

        {!googleEnabled && !devLoginEnabled && (
          <p className="text-sm text-amber-300">
            Aucun fournisseur de connexion configuré (AUTH_GOOGLE_ID ou AUTH_DEV_LOGIN).
          </p>
        )}
      </div>
    </main>
  );
}
