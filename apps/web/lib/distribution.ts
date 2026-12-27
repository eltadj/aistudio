/** Publishing on the networks (ADR 0025): the words of the accounts, the cards and their states. */
import type { components } from "@studio/ts-types/api";

export type Distribution = components["schemas"]["DistributionOut"];
export type Service = components["schemas"]["ServiceOut"];
export type Account = components["schemas"]["AccountOut"];
export type NetworkRules = components["schemas"]["NetworkOut"];
export type NetworkId = NetworkRules["id"];

export const ACCOUNTS_HREF = "/accounts";

export const ACCOUNT_STATE: Record<
  Account["state"],
  { label: string; tone: "good" | "bad"; hint: (network: string, service: string) => string }
> = {
  connected: { label: "Connecté", tone: "good", hint: () => "" },
  reconnect: {
    label: "À reconnecter",
    tone: "bad",
    hint: (network, service) =>
      `${network} n’accepte plus l’accès à ce compte : rien ne peut y partir. Reconnectez-le chez ${service}, puis vérifiez ici.`,
  },
  blocked: {
    label: "Bloqué",
    tone: "bad",
    hint: (network, service) =>
      `${network} n’accepte aucun envoi vers ce compte. Voyez ce qu’en dit ${service}.`,
  },
  gone: {
    label: "Retiré",
    tone: "bad",
    hint: (_, service) => `Ce compte n’est plus connecté chez ${service}.`,
  },
};

/** « TikTok, Instagram et X ». */
export function listed(names: readonly string[]): string {
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} et ${names.at(-1)}`;
}

export function labelsOf(distribution: Distribution, ids: readonly NetworkId[]): string[] {
  return ids.map((id) => distribution.networks.find((n) => n.id === id)?.label ?? id);
}

/** What stands in the way of a service, in one sentence; none when all is well. */
export function serviceProblem(service: Service): string | null {
  if (!service.ready) return null;
  if (service.problem === "key")
    return `${service.label} refuse la clé du studio. Créez-en une autre et remplacez-la dans les réglages du serveur.`;
  if (service.problem === "down")
    return `${service.label} n’a pas répondu à la dernière vérification. Les comptes ci-dessus sont ceux d’avant.`;
  return null;
}

/** « 2 950 demandes restantes sur 3 000, par période de 30 jours ». */
export function quotaText(quota: Service["quota"]): string | null {
  if (!quota) return null;
  const n = new Intl.NumberFormat("fr-FR");
  const period = quota.days ? `, par période de ${n.format(quota.days)} jours` : "";
  return `${n.format(quota.left)} demandes restantes sur ${n.format(quota.limit)}${period}`;
}

/** How a service is set up, once; the names of its keys are technical details. */
export const SETUP: Record<string, { steps: string[]; secrets: string[] }> = {
  buffer: {
    steps: [
      "Ouvrez un compte gratuit chez Buffer.",
      "Connectez-y TikTok, Instagram et X. Instagram demande un compte professionnel « créateur » ; TikTok reste un compte personnel.",
      "Créez-y une clé d’accès pour le studio, avec le droit de lire les comptes, d’envoyer des fichiers et de publier.",
      "Ajoutez cette clé aux réglages du serveur, jamais dans une conversation, puis vérifiez ici.",
    ],
    secrets: ["BUFFER_API_KEY"],
  },
  zernio: {
    steps: [
      "Ouvrez un compte gratuit chez Zernio.",
      "Connectez-y votre chaîne YouTube et votre Page Facebook. Facebook ne permet pas de publier sur un profil personnel.",
      "Créez-y une clé d’accès pour le studio.",
      "Ajoutez cette clé aux réglages du serveur, jamais dans une conversation, puis vérifiez ici.",
    ],
    secrets: ["ZERNIO_API_KEY", "ZERNIO_WEBHOOK_SECRET"],
  },
};
