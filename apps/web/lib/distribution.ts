/** Publishing on the networks (ADR 0025): the words of the accounts, the cards and their states. */
import type { components } from "@studio/ts-types/api";
import { formatDuration } from "./media";

export type Distribution = components["schemas"]["DistributionOut"];
export type Service = components["schemas"]["ServiceOut"];
export type Account = components["schemas"]["AccountOut"];
export type NetworkRules = components["schemas"]["NetworkOut"];
export type NetworkId = NetworkRules["id"];

export type EpisodeDistribution = components["schemas"]["EpisodeDistributionOut"];
export type Publication = components["schemas"]["PublicationOut"];
export type PublicationChanges = components["schemas"]["Changes"];
export type PublicationEvent = components["schemas"]["PublicationEventOut"];
export type SentFile = components["schemas"]["SentFileOut"];
export type Visibility = Publication["visibility"];

export const ACCOUNTS_HREF = "/accounts";
export const NETWORK_NAMES: Record<NetworkId, string> = {
  tiktok: "TikTok",
  instagram: "Instagram",
  youtube: "YouTube",
  facebook: "Facebook",
  x: "X",
};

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

// ------------------------------------------------------------------ the cards of an episode
export const VISIBILITY: Record<Visibility, string> = {
  public: "Publique",
  unlisted: "Non répertoriée, visible avec le lien",
  private: "Privée",
  draft: "Brouillon, à publier là-bas",
};

/** Where a card can still be changed. */
export function isEditable(card: Pick<Publication, "state">): boolean {
  return card.state === "draft" || card.state === "failed";
}

/** Counted as the networks do, in UTF-16 units: an emoji is two. */
export function over(text: string, limit: number): boolean {
  return limit > 0 && text.trim().length > limit;
}

/** « phare, animation » to the words themselves, without their #, said once. */
export function tagsOf(text: string): string[] {
  const words = text.split(/[,\n]/).map((t) => t.trim().replace(/^#+/, ""));
  return [...new Set(words.filter(Boolean))];
}

/** The card as it will be once these changes are saved; what the server alone knows stays. */
export function changed(
  card: Publication,
  changes: PublicationChanges,
  files: readonly SentFile[],
): Publication {
  const { file_key, ...plain } = changes;
  const file = file_key ? files.find((f) => f.key === file_key)?.asset : null;
  const given = Object.entries(plain).filter(([k, v]) => v !== undefined && k !== "thumbnail_at_s");
  return {
    ...card,
    ...Object.fromEntries(given),
    ...(file_key && file && { file_key, file }),
  } as Publication;
}

/** « mardi 5 janvier à 18:00 », in the time of the device. */
export function formatWhen(iso: string): string {
  const at = new Date(iso);
  const day = new Intl.DateTimeFormat("fr-FR", {
    weekday: "long",
    day: "numeric",
    month: "long",
  }).format(at);
  const hour = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" }).format(at);
  return `${day} à ${hour}`;
}

/** What `<input type="datetime-local">` reads and writes: the time of the device. */
export function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const at = new Date(iso);
  const local = new Date(at.getTime() - at.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}
export function fromLocalInput(value: string): string | null {
  const at = new Date(value);
  return value && !Number.isNaN(at.getTime()) ? at.toISOString() : null;
}

/** The next full hour, at least ten minutes away: what « Programmer » starts from. */
export function nextHour(now: number): string {
  const hour = 3_600_000;
  return new Date(Math.ceil((now + 600_000) / hour) * hour).toISOString();
}

export function fileText(file: SentFile): string {
  if (!file.asset) return file.label;
  return `${file.label}, ${formatDuration(file.asset.duration_ms)}`;
}

/** Why a card cannot leave yet, and whose it is. */
export function refusalWords(card: Pick<Publication, "network" | "refusals">): string {
  const network = NETWORK_NAMES[card.network];
  const message = card.refusals[0]!.message;
  return message.startsWith(network) ? message : `${network} : ${message}`;
}

export type CardTone = "calm" | "busy" | "good" | "warn" | "bad";

/** Where a card is, in a few words. */
export function cardState(card: Publication): { label: string; tone: CardTone } {
  switch (card.state) {
    case "draft":
      return card.refusals.length
        ? { label: "À compléter", tone: "warn" }
        : { label: "Prêt à partir", tone: "calm" };
    case "scheduled":
      if (card.problem?.again_at) return { label: "Nouvel essai prévu", tone: "warn" };
      return card.due_at
        ? { label: "Programmé", tone: "busy" }
        : { label: "Départ imminent", tone: "busy" };
    case "sending":
      // Its answer never came: it is looked for before anything is sent again.
      if (card.problem?.error === "uncertain")
        return { label: "Vérification en cours", tone: "warn" };
      return card.problem?.again_at
        ? { label: "Nouvel essai prévu", tone: "warn" }
        : { label: "Envoi en cours", tone: "busy" };
    case "sent":
      return { label: "Mise en ligne en cours", tone: "busy" };
    case "published":
      return { label: card.visibility === "draft" ? "Brouillon déposé" : "En ligne", tone: "good" };
    case "attention":
      return { label: "À vérifier", tone: "warn" };
    case "failed":
      return { label: "Pas parti", tone: "bad" };
    case "cancelled":
      return { label: "Mis de côté", tone: "calm" };
  }
}

/** What the studio does with a card that is under way, in a sentence. */
export function cardFollow(card: Publication): string | null {
  const network = NETWORK_NAMES[card.network];
  if (card.problem?.error === "uncertain" && card.state === "sending")
    return `Aucune réponse n’est revenue : le studio cherche si la vidéo est arrivée sur ${network}.`;
  if (card.problem?.again_at && card.state !== "failed")
    return `${problemWords(card).title}. Le studio réessaie ${formatWhen(card.problem.again_at)}.`;
  switch (card.state) {
    case "scheduled":
      return card.due_at ? `Part ${formatWhen(card.due_at)}.` : "Part dans un instant.";
    case "sending":
      return "Le studio transmet la vidéo et les textes.";
    case "sent":
      return `${network} a la vidéo et la prépare. Cela prend de quelques secondes à quelques heures.`;
    case "published":
      if (card.visibility === "draft") return `Il vous reste à le publier depuis ${network}.`;
      return card.published_at ? `Depuis ${formatWhen(card.published_at)}.` : null;
    default:
      return null;
  }
}

/** Why a post stopped, and what to do; the service's own words stay in the technical details. */
export function problemWords(card: Pick<Publication, "problem" | "network" | "account">): {
  title: string;
  hint: string;
} {
  const network = NETWORK_NAMES[card.network];
  const service = SERVICE_NAMES[card.account.service] ?? card.account.service;
  switch (card.problem?.error) {
    case "late":
      return {
        title: "Son heure est passée sans qu’il parte",
        hint: "Le studio ne l’a pas envoyé en retard sans vous. Renvoyez-le maintenant, ou choisissez une autre heure.",
      };
    case "changed":
      return {
        title: "La carte ou son compte a changé depuis votre accord",
        hint: "Rien n’est parti. Relisez-la, puis diffusez.",
      };
    case "key":
      return {
        title: `${service} refuse la clé du studio`,
        hint: "Rien n’est parti. Remplacez la clé dans les réglages du serveur, puis renvoyez.",
      };
    case "access":
      return {
        title: `${network} n’accepte plus l’accès à ce compte`,
        hint: `Rien n’est parti. Reconnectez-le chez ${service}, vérifiez les comptes, puis renvoyez.`,
      };
    case "quota":
      return {
        title: `La limite d’envois de ${service} est atteinte`,
        hint: "Rien n’est parti. Renvoyez quand elle sera levée.",
      };
    case "down":
      return {
        title: `${service} ne répond pas`,
        hint: "Rien n’est parti, malgré plusieurs essais. Renvoyez un peu plus tard.",
      };
    case "check":
      return {
        title: "Le studio a arrêté cet envoi",
        hint: card.problem.message ?? "Corrigez la carte, puis renvoyez.",
      };
    case "duplicate":
      return {
        title: `${network} a déjà reçu la même publication`,
        hint: "Changez le texte ou la vidéo, puis diffusez.",
      };
    case "refused":
      return {
        title: `${network} a refusé la publication`,
        hint: "Sa raison est dans les détails techniques. Corrigez la carte, puis renvoyez.",
      };
    case "uncertain":
      return {
        title: "Le studio ne sait pas si c’est en ligne",
        hint: `La réponse de ${service} s’est perdue. Regardez sur ${network} : rien n’est renvoyé avant votre réponse.`,
      };
    case "silent":
      return {
        title: `${network} ne dit plus rien de cet envoi`,
        hint: `Regardez sur ${network} : rien n’est renvoyé avant votre réponse.`,
      };
    case "withdrawn":
      return {
        title: `L’envoi a été retiré chez ${service}`,
        hint: "Il n’est pas en ligne. Renvoyez-le si ce n’était pas voulu.",
      };
    case "studio":
      return {
        title: "Le studio s’est arrêté en route",
        hint: "Rien n’est parti. Renvoyez-le ; si cela recommence, gardez les détails techniques.",
      };
    default:
      return {
        title: "L’envoi a échoué",
        hint: "Il n’est pas en ligne. Les détails techniques disent ce que le service a répondu.",
      };
  }
}

const SERVICE_NAMES: Record<string, string> = { buffer: "Buffer", zernio: "Zernio" };

/** « 1 envoi », « 3 envois ». */
const some = (n: number, one: string, many: string) => `${n} ${n > 1 ? many : one}`;
const names = (cards: readonly Publication[]) =>
  listed([...new Set(cards.map((c) => NETWORK_NAMES[c.network]))]);

export interface DistributionNext {
  done: string;
  left: string;
  action: "connect" | "prepare" | "review" | "another" | null;
  /** The action waits for something said on a card. */
  blocked: boolean;
}

/** Where the distribution of an episode is, and the one thing to do next. */
export function distributionNext(d: EpisodeDistribution): DistributionNext {
  const is = (...states: Publication["state"][]) => d.cards.filter((c) => states.includes(c.state));
  const go = { blocked: false };
  if (d.cards.length === 0) {
    if (d.without.length === 0)
      return {
        ...go,
        done: "Aucun compte n’est connecté",
        left: "Connectez vos comptes une fois ; tous vos épisodes pourront y partir.",
        action: "connect",
      };
    return {
      ...go,
      done: `L’épisode peut partir sur ${some(d.without.length, "compte", "comptes")}`,
      left: "Le studio prépare une carte par compte. Rien ne part avant votre accord.",
      action: "prepare",
    };
  }
  const drafts = is("draft");
  if (drafts.length) {
    const ready = drafts.filter((c) => c.refusals.length === 0);
    const first = drafts.find((c) => c.refusals.length);
    const missing = first && refusalWords(first);
    return {
      done: ready.length
        ? `${some(ready.length, "envoi prêt", "envois prêts")} sur ${drafts.length}`
        : `${some(drafts.length, "envoi", "envois")} à compléter`,
      left: missing ?? "Relisez tout une dernière fois. Rien ne part avant votre accord.",
      action: "review",
      blocked: ready.length === 0,
    };
  }
  const asked = is("attention", "failed");
  if (asked.length)
    return {
      ...go,
      done: `${some(asked.length, "envoi vous attend", "envois vous attendent")}`,
      left: `${names(asked)} : ${problemWords(asked[0]!).title.replace(/^./, (c) => c.toLowerCase())}.`,
      action: null,
    };
  const going = is("scheduled", "sending", "sent");
  if (going.length)
    return {
      ...go,
      done: `${some(going.length, "envoi en route", "envois en route")}`,
      left: "Vous pouvez quitter cette page : le studio suit chaque envoi.",
      action: "another",
    };
  return {
    ...go,
    done: `Diffusé sur ${names(d.cards)}`,
    left: "Chaque publication s’ouvre depuis sa carte.",
    action: "another",
  };
}

/** A toast for what the creator waits for, wherever they are; null for the steps in between. */
export function publicationNotice(data: Record<string, unknown>): {
  text: string;
  tone: "success" | "info";
} | null {
  const network = NETWORK_NAMES[data.network as NetworkId];
  if (!network) return null;
  if (data.state === "published") return { text: `${network} : c’est en ligne`, tone: "success" };
  if (data.state === "failed")
    return { text: `${network} : l’envoi n’est pas parti`, tone: "info" };
  if (data.state === "attention") return { text: `${network} : un envoi à vérifier`, tone: "info" };
  return null;
}

/** A line of the journal, for « Historique ». */
export function eventWords(event: PublicationEvent): string | null {
  const what = String(event.data.what ?? "");
  const state = String(event.data.state ?? "");
  if (event.kind === "decision")
    return (
      {
        prepared: "Carte préparée",
        changed: event.actor.startsWith("claude:") ? "Textes écrits par Claude" : "Carte changée",
        confirmed: "Diffusion confirmée",
        retried: "Renvoi demandé",
        cancelled: "Envoi annulé",
        online: "Vous l’avez vue en ligne",
        not_online: "Vous ne l’avez pas trouvée : renvoi demandé",
        removed: "Carte mise de côté",
      }[what] ?? null
    );
  if (event.kind === "state")
    return (
      {
        sending: "Envoi commencé",
        sent: "Reçu par le service",
        published: "En ligne",
        failed: "Pas parti",
        attention: "À vérifier",
      }[state] ?? null
    );
  return null;
}
