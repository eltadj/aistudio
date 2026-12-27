"use client";

import { AccountsPanel } from "@/components/distribution/accounts-screen";
import type { Account, Distribution, NetworkId, NetworkRules } from "@/lib/distribution";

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
