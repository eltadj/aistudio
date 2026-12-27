"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AccountsPanel } from "@/components/distribution/accounts-screen";
import { PublicationCard } from "@/components/distribution/publication-card";
import { SendReview } from "@/components/distribution/send-dialog";
import { PublicationReview } from "@/components/review/publication-review";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import type {
  Account,
  Distribution,
  NetworkId,
  NetworkRules,
  Publication,
  SentFile,
} from "@/lib/distribution";
import type { Asset } from "@/lib/lab";
import { srcOf } from "./production-demo";

const NOW = Date.parse("2026-12-27T15:30:00Z");

function network(
  id: NetworkId,
  label: string,
  service: string,
  more: Partial<NetworkRules> = {},
): NetworkRules {
  return {
    id,
    label,
    service,
    title: 0,
    text: 2200,
    tags: 0,
    visibilities: ["public"],
    thumbnail: "moment",
    asks_kids: false,
    notes: [],
    ...more,
  };
}

export const NETWORKS: NetworkRules[] = [
  network("tiktok", "TikTok", "buffer", {
    notes: ["La visibilité, les commentaires et les duos se règlent dans l’application TikTok."],
  }),
  network("instagram", "Instagram", "buffer", { notes: ["Un Reel est toujours public."] }),
  network("youtube", "YouTube", "zernio", {
    title: 100,
    text: 5000,
    tags: 500,
    visibilities: ["public", "unlisted", "private"],
    thumbnail: "image",
    asks_kids: true,
    notes: ["YouTube n’affiche votre miniature que si la chaîne est vérifiée par téléphone."],
  }),
  network("facebook", "Facebook", "zernio", {
    text: 63206,
    visibilities: ["public", "draft"],
    thumbnail: "image",
  }),
  network("x", "X", "buffer", { text: 280, thumbnail: "none" }),
];

export function account(
  network: NetworkId,
  service: string,
  name: string,
  more: Partial<Account> = {},
): Account {
  return {
    id: `account-${network}`,
    network,
    service,
    name,
    url: `https://${network}.example/lephare`,
    state: "connected",
    said: null,
    checked_at: "2026-12-27T15:18:00Z",
    ...more,
  };
}

const FIRST: Distribution = {
  networks: NETWORKS,
  accounts: [],
  services: [
    {
      id: "buffer",
      label: "Buffer",
      site: "https://buffer.com",
      networks: ["tiktok", "instagram", "x"],
      ready: false,
      played: false,
      checked_at: null,
      problem: null,
      said: null,
      quota: null,
    },
    {
      id: "zernio",
      label: "Zernio",
      site: "https://zernio.com",
      networks: ["youtube", "facebook"],
      ready: false,
      played: false,
      checked_at: null,
      problem: null,
      said: null,
      quota: null,
    },
  ],
};

const CONNECTED: Distribution = {
  networks: NETWORKS,
  accounts: [
    account("tiktok", "buffer", "@lephare.serie"),
    account("instagram", "buffer", "@lephare.serie"),
    account("youtube", "zernio", "Le Phare", {
      state: "reconnect",
      said: "invalid_grant: Token has been expired or revoked.",
    }),
    account("x", "buffer", "@lephare"),
  ],
  services: [
    {
      ...FIRST.services[0]!,
      ready: true,
      checked_at: "2026-12-27T15:18:00Z",
      quota: { left: 2950, limit: 3000, days: 30 },
    },
    { ...FIRST.services[1]!, ready: true, checked_at: "2026-12-27T15:18:00Z", problem: "down" },
  ],
};

/** « Comptes de diffusion » before the keys, then with a network that closed (D-03). */
export function AccountsDemo() {
  return (
    <div className="max-w-4xl space-y-12">
      <AccountsPanel distribution={FIRST} now={NOW} id="first" />
      <AccountsPanel distribution={CONNECTED} now={NOW} id="connected" />
    </div>
  );
}

const CLIENT = new QueryClient();
const noop = () => undefined;

function video(id: string, ms: number, width = 1080, height = 1920): Asset {
  return {
    id,
    sha256: id,
    kind: "video",
    mime: "video/mp4",
    bytes: 24_000_000,
    width,
    height,
    duration_ms: ms,
    fps: 24,
    thumbnail_asset_id: id,
    meta: {},
    created_at: "2026-12-27T15:00:00Z",
  };
}

const FILES: SentFile[] = [
  { key: "direct", label: "Ouverture directe", asset: video("still-0", 47_000), making: false },
  { key: "moment", label: "Moment fort", asset: video("still-1", 50_000), making: false },
  { key: "wide", label: "Version 16:9", asset: null, making: false },
];

function card(
  network: NetworkId,
  service: string,
  name: string,
  more: Partial<Publication> = {},
): Publication {
  return {
    id: `card-${network}`,
    episode_id: "episode-1",
    account: account(network, service, name),
    network,
    file_key: "direct",
    file: FILES[0]!.asset!,
    format: "Vidéo",
    title: "",
    body: "Une bougie, un escalier, et plus personne là-haut.\n\n#animation #phare",
    tags: [],
    visibility: "public",
    ai_generated: true,
    made_for_kids: null,
    thumbnail: null,
    thumbnail_at_s: null,
    due_at: null,
    state: "draft",
    round: 1,
    refusals: [],
    fingerprint: "0".repeat(64),
    confirmed_by: null,
    confirmed_at: null,
    sent_at: null,
    published_at: null,
    url: null,
    problem: null,
    cancellable: false,
    ...more,
  };
}

const YOUTUBE = card("youtube", "zernio", "Le Phare", {
  format: "Short",
  title: "Qui a éteint le phare ?",
  body: "Une bougie, un escalier, et plus personne là-haut.",
  tags: ["phare", "animation", "mystère"],
  visibility: "private",
});
const CARDS: Publication[] = [
  {
    ...YOUTUBE,
    refusals: [
      {
        code: "kids",
        field: "kids",
        message: "YouTube demande si la vidéo est conçue pour les enfants : à vous de répondre.",
      },
    ],
  },
  card("x", "buffer", "@lephare", {
    body: `Une bougie, un escalier, et plus personne là-haut. ${"Et la mer qui monte. ".repeat(12)}`,
    due_at: "2027-01-05T17:00:00Z",
    refusals: [
      { code: "long_text", field: "text", message: "Texte de 302 caractères ; X en prend 280." },
    ],
  }),
  card("tiktok", "buffer", "@lephare.serie", {
    state: "scheduled",
    due_at: "2027-01-05T17:00:00Z",
    confirmed_at: "2026-12-27T15:10:00Z",
    cancellable: true,
  }),
  card("instagram", "buffer", "@lephare.serie", {
    format: "Reel",
    state: "published",
    published_at: "2026-12-27T15:20:00Z",
    url: "https://instagram.example/reel/1",
  }),
];
const LOST = card("tiktok", "buffer", "@lephare.serie", {
  id: "card-lost",
  state: "attention",
  problem: { error: "uncertain", message: null, said: "ReadTimeout", again_at: null },
});
const REFUSED = card("facebook", "zernio", "Le Phare (Page)", {
  id: "card-refused",
  format: "Reel",
  state: "failed",
  problem: {
    error: "access",
    message: null,
    said: "OAuthException 190: the token expired",
    again_at: null,
  },
});

const rulesOf = (c: Publication) => NETWORKS.find((n) => n.id === c.network)!;
const ACTIONS = {
  onEdit: noop,
  onRemove: noop,
  onCancel: noop,
  onRetry: noop,
  onResolve: noop,
  onAgain: noop,
};

/** Tab « Diffusion »: a card to complete, one too long, one scheduled, one online, one nobody
 * knows about (D-07). */
export function PublicationsDemo() {
  return (
    <QueryClientProvider client={CLIENT}>
      <div className="flex max-w-6xl flex-col gap-4">
        {[...CARDS, LOST].map((c) => (
          <PublicationCard
            key={c.id}
            card={c}
            rules={rulesOf(c)}
            files={FILES}
            now={NOW}
            srcOf={srcOf}
            actions={ACTIONS}
          />
        ))}
      </div>
    </QueryClientProvider>
  );
}

/** The one confirmation: exactly what leaves; and the panel of « À valider » when a post did not
 * go through. */
export function SendDemo() {
  const walk = { onNext: null, onPrevious: null, keyboard: false };
  return (
    <div className="flex flex-col gap-8">
      <DialogPrimitive.Root open modal={false}>
        <div className="flex w-[46rem] max-w-full flex-col rounded-card border border-line bg-panel p-6">
          <SendReview
            cards={[
              { ...YOUTUBE, made_for_kids: false },
              card("tiktok", "buffer", "@lephare.serie", { due_at: "2027-01-05T17:00:00Z" }),
              CARDS[1]!,
            ]}
            networks={NETWORKS}
            files={FILES}
            played={false}
            saving={false}
            pending={false}
            error={null}
            srcOf={srcOf}
            onSend={noop}
          />
        </div>
      </DialogPrimitive.Root>
      {[REFUSED, LOST].map((publication) => (
        <PublicationReview
          key={publication.id}
          item={{
            kind: "publication",
            id: publication.id,
            universe_id: "universe-1",
            since: "2026-12-27T15:18:00Z",
            thumbnail_asset_id: "still-0",
            episode: { id: "episode-1", number: 3, title: "Le phare s’éteint" },
            publication,
          }}
          now={NOW}
          walk={walk}
          busy={false}
          error={null}
          srcOf={srcOf}
          onDecide={noop}
          onRemove={noop}
        />
      ))}
    </div>
  );
}
