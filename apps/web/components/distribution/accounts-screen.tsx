"use client";

import { Check, CircleAlert, ExternalLink, FlaskConical, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/browser-api";
import {
  ACCOUNT_STATE,
  type Account,
  type Distribution,
  type NetworkRules,
  SETUP,
  type Service,
  labelsOf,
  listed,
  quotaText,
  serviceProblem,
} from "@/lib/distribution";
import { useCheckAccounts, useDistribution } from "@/lib/distribution-queries";
import { formatAgo } from "@/lib/format";
import { toast } from "@/lib/toast";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";
import { NetworkMark } from "./network-mark";

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Le studio ne répond pas.";
}

/** « Comptes de diffusion » (D-03): where the episodes can go. The accounts are connected at the
 * services that publish, which keep their access; the studio only reads their list. */
export function AccountsScreen() {
  const distribution = useDistribution();
  const check = useCheckAccounts();
  const now = useNow();
  const ready = distribution.data?.services.some((s) => s.ready) ?? false;
  return (
    <div className="mx-auto max-w-4xl space-y-8 p-8" data-testid="accounts-screen">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Comptes de diffusion</h1>
          <p className="mt-1 max-w-2xl text-sm text-ink-muted">
            Où vos épisodes peuvent partir. Le studio ne connaît ni vos mots de passe ni l’accès à
            vos comptes : les services qui publient les gardent.
          </p>
        </div>
        {ready && (
          <Button
            disabled={check.isPending}
            onClick={() =>
              check.mutate(null, { onSuccess: () => toast("Les comptes sont à jour.") })
            }
            data-testid="check-accounts"
          >
            <RefreshCw
              aria-hidden="true"
              className={check.isPending ? "animate-spin" : undefined}
            />
            {check.isPending ? "Vérification…" : "Vérifier les comptes"}
          </Button>
        )}
      </header>
      {(distribution.isError || check.isError) && (
        <p role="alert" className="text-sm text-danger">
          {check.isError ? "La vérification a échoué" : "Les comptes sont indisponibles"} :{" "}
          {errorText(check.error ?? distribution.error)}
        </p>
      )}
      {distribution.data ? (
        <AccountsPanel distribution={distribution.data} now={now} />
      ) : (
        !distribution.isError && (
          <div aria-busy="true" className="h-64 rounded-card border border-line bg-panel">
            <span className="sr-only">Chargement des comptes</span>
          </div>
        )
      )}
    </div>
  );
}

export function AccountsPanel({
  distribution,
  now,
  id = "accounts",
}: {
  distribution: Distribution;
  now: number;
  id?: string;
}) {
  return (
    <div className="space-y-8">
      {distribution.services.some((s) => s.played) && (
        <p
          className="flex items-center gap-2 text-sm text-ink-muted"
          data-testid="distribution-played"
        >
          <FlaskConical aria-hidden="true" className="size-4 shrink-0" />
          Réseaux d’essai : rien ne part vraiment depuis ce studio.
        </p>
      )}
      <section aria-labelledby={`${id}-networks`} className="space-y-3">
        <h2 id={`${id}-networks`} className="text-sm font-medium">
          Réseaux
        </h2>
        <ul className="divide-y divide-line rounded-card border border-line bg-panel">
          {distribution.networks.map((network) => (
            <NetworkRow
              key={network.id}
              network={network}
              service={distribution.services.find((s) => s.id === network.service)!}
              accounts={distribution.accounts.filter((a) => a.network === network.id)}
              now={now}
            />
          ))}
        </ul>
      </section>
      <section aria-labelledby={`${id}-services`} className="space-y-3">
        <h2 id={`${id}-services`} className="text-sm font-medium">
          Services qui publient pour vous
        </h2>
        <div className="grid gap-4 md:grid-cols-2">
          {distribution.services.map((service) => (
            <ServiceCard
              key={service.id}
              service={service}
              networks={listed(labelsOf(distribution, service.networks))}
              now={now}
            />
          ))}
        </div>
      </section>
    </div>
  );
}

function NetworkRow({
  network,
  service,
  accounts,
  now,
}: {
  network: NetworkRules;
  service: Service;
  accounts: Account[];
  now: number;
}) {
  return (
    <li className="flex gap-4 p-4" data-testid={`network-${network.id}`}>
      <NetworkMark network={network.id} />
      <div className="min-w-0 flex-1 space-y-3">
        <p className="text-sm font-medium">
          {network.label}
          <span className="ml-2 font-normal text-ink-muted">par {service.label}</span>
        </p>
        {accounts.length === 0 && (
          <p className="text-sm text-ink-muted">
            {service.ready
              ? `Aucun compte. Connectez-le chez ${service.label}, puis vérifiez.`
              : `En attente de ${service.label}.`}
          </p>
        )}
        {accounts.map((account) => (
          <AccountLine
            key={account.id}
            account={account}
            network={network.label}
            service={service.label}
            now={now}
          />
        ))}
      </div>
    </li>
  );
}

function AccountLine({
  account,
  network,
  service,
  now,
}: {
  account: Account;
  network: string;
  service: string;
  now: number;
}) {
  const state = ACCOUNT_STATE[account.state];
  return (
    <div className="space-y-1" data-testid="account" data-state={account.state}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        {account.url ? (
          <a
            href={account.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-ink underline underline-offset-4 hover:no-underline"
          >
            {account.name}
            <ExternalLink aria-hidden="true" className="size-3.5 text-ink-muted" />
          </a>
        ) : (
          <span>{account.name}</span>
        )}
        <AccountState state={account.state} />
        <span className="text-xs text-ink-muted">vérifié {formatAgo(account.checked_at, now)}</span>
      </div>
      {account.state !== "connected" && (
        <p className="text-sm text-ink-muted">{state.hint(network, service)}</p>
      )}
      {account.said && (
        <details className="text-xs text-ink-muted">
          <summary className="cursor-pointer select-none">Détails techniques</summary>
          <p className="mt-1 font-mono">{account.said}</p>
        </details>
      )}
    </div>
  );
}

export function AccountState({ state }: { state: Account["state"] }) {
  const { label, tone } = ACCOUNT_STATE[state];
  const Icon = tone === "good" ? Check : CircleAlert;
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-chip border px-1.5 text-xs font-medium",
        tone === "good"
          ? "border-approved/40 bg-approved-soft text-approved"
          : "border-danger/40 bg-danger-soft text-danger",
      )}
    >
      <Icon aria-hidden="true" className="size-3" />
      {label}
    </span>
  );
}

function ServiceCard({
  service,
  networks,
  now,
}: {
  service: Service;
  networks: string;
  now: number;
}) {
  const problem = serviceProblem(service);
  const quota = quotaText(service.quota);
  const setup = SETUP[service.id];
  return (
    <article
      className="space-y-3 rounded-card border border-line bg-panel p-4 text-sm"
      data-testid={`service-${service.id}`}
    >
      <header className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-medium">{service.label}</h3>
          <p className="text-ink-muted">{networks}</p>
        </div>
        <a
          href={service.site}
          target="_blank"
          rel="noreferrer"
          className="inline-flex shrink-0 items-center gap-1 text-ink-muted underline underline-offset-4 hover:text-ink"
        >
          {service.ready ? "Gérer les comptes" : "Ouvrir le site"}
          <ExternalLink aria-hidden="true" className="size-3.5" />
        </a>
      </header>
      {problem && (
        <p role="status" className="text-danger">
          {problem}
        </p>
      )}
      {service.ready ? (
        <p className="text-ink-muted">
          {service.checked_at
            ? `Vérifié ${formatAgo(service.checked_at, now)}.`
            : "Pas encore vérifié."}
          {quota && ` ${quota}.`}
        </p>
      ) : (
        setup && (
          <ol className="list-decimal space-y-1.5 pl-5 text-ink-muted" data-testid="service-setup">
            {setup.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        )
      )}
      {((!service.ready && setup) || service.said) && (
        <details className="text-xs text-ink-muted">
          <summary className="cursor-pointer select-none">Détails techniques</summary>
          {!service.ready && setup && (
            <p className="mt-1">
              Secrets du serveur : <span className="font-mono">{setup.secrets.join(", ")}</span>
            </p>
          )}
          {service.said && <p className="mt-1 font-mono">{service.said}</p>}
        </details>
      )}
    </article>
  );
}
