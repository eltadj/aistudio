"""The accounts connected at the services that publish (D-03, ADR 0025).

They are connected, and disconnected, at the service, which keeps their access: the studio reads
their list, never a password nor a token. An account the service no longer lists stays here, `gone`:
what was sent to it still names it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.distribution import journal
from studio_core.distribution.base import Account, AccountState, Network, Quota
from studio_core.distribution.rules import served_by
from studio_core.errors import AccessLost, ConfigError, StudioError
from studio_core.logging import get_logger

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("distribution.accounts")


@dataclass(frozen=True)
class ServiceView:
    """A service as « Comptes de diffusion » shows it."""

    provider: str
    label: str
    site: str
    networks: Sequence[Network]
    ready: bool  # a key is set, or the networks are played
    played: bool
    checked_at: datetime | None
    problem: str | None  # `key`: it refuses ours; `down`: it did not answer; None: all is well
    said: str | None
    quota: Quota | None


def of_row(row: models.DistributionAccount) -> Account:
    return Account(
        network=cast(Network, row.network),
        external_id=row.external_id,
        name=row.name,
        url=row.url,
        state=cast(AccountState, row.state if row.state != "gone" else "reconnect"),
        said=row.detail.get("said"),
        long_videos=row.detail.get("long_videos"),
    )


class Accounts:
    def __init__(self, deps: StudioDeps) -> None:
        if deps.publishers is None:
            raise ConfigError("the distribution's configuration was not given to this process")
        self.deps = deps
        self.publishers = deps.publishers
        self.config = deps.publishers.config

    async def all(self, s: AsyncSession) -> list[models.DistributionAccount]:
        """Those still at their service, in the order of the networks."""
        a = models.DistributionAccount
        rows = (await s.scalars(select(a).where(a.state != "gone").order_by(a.name))).all()
        order = list(self.config.networks)
        kept = [r for r in rows if r.network in order]
        return sorted(kept, key=lambda r: order.index(cast(Network, r.network)))

    async def services(self, s: AsyncSession) -> list[ServiceView]:
        e = models.PublicationEvent
        quotas = await journal.quotas(s, self.config.providers)
        found = []
        for provider, service in self.config.providers.items():
            last = await s.scalar(
                select(e)
                .where(e.provider == provider, e.kind == "state", e.publication_id.is_(None))
                .order_by(e.id.desc())
                .limit(1)
            )
            state = last.data.get("state") if last else None
            found.append(
                ServiceView(
                    provider=provider,
                    label=service.label,
                    site=service.site,
                    networks=served_by(self.config, provider),
                    ready=self.publishers.ready(provider),
                    played=self.publishers.played(provider),
                    checked_at=last.created_at if last else None,
                    problem=None if state in (None, "checked") else state,
                    said=(last.data.get("said") or None) if last else None,
                    quota=quotas.get(provider),
                )
            )
        return found

    async def check(self, provider: str | None = None, *, actor: str = journal.STUDIO) -> None:
        """Ask the services who is connected. One that does not answer says so on the page; the
        others are read all the same."""
        for name in [provider] if provider else self.config.providers:
            if self.publishers.ready(name):
                await self._check(name, actor)

    async def _check(self, provider: str, actor: str) -> None:
        publisher = self.publishers.open(provider)
        found: list[Account] | None = None
        problem, said = "checked", ""
        try:
            found = await publisher.accounts()
        except AccessLost as exc:
            problem, said = "key", exc.detail
        except StudioError as exc:
            problem, said = "down", exc.detail
        async with self.deps.db.session() as s:
            journal.exchanged(s, publisher, actor=actor)
            journal.became(s, problem, provider=provider, said=said)
            if found is not None:
                await self.keep(s, provider, found)
        log.info(
            "distribution.checked", provider=provider, state=problem, accounts=len(found or [])
        )

    async def keep(self, s: AsyncSession, provider: str, found: Sequence[Account]) -> None:
        """What the service lists now; the others are gone."""
        a, now = models.DistributionAccount, datetime.now(UTC)
        mine = [x for x in found if x.network in served_by(self.config, provider)]
        for account in mine:
            detail = account.model_dump(mode="json", include={"said", "long_videos"})
            told = {
                "name": account.name,
                "url": account.url,
                "state": account.state,
                "detail": {k: v for k, v in detail.items() if v is not None},
                "checked_at": now,
            }
            stmt = insert(a).values(
                network=account.network,
                provider=provider,
                external_id=account.external_id,
                **told,
            )
            await s.execute(
                stmt.on_conflict_do_update(index_elements=[a.provider, a.external_id], set_=told)
            )
        await s.execute(
            update(a)
            .where(a.provider == provider, a.external_id.not_in([x.external_id for x in mine]))
            .values(state="gone", checked_at=now)
        )

    async def lost(
        self, s: AsyncSession, provider: str, external_id: str, said: str | None
    ) -> None:
        """The service, or a refused post, says that this account must be connected again."""
        a = models.DistributionAccount
        row = await s.scalar(select(a).where(a.provider == provider, a.external_id == external_id))
        if row is not None and row.state != "gone":
            row.state = "reconnect"
            row.detail = {**row.detail, **({"said": said} if said else {})}
            row.checked_at = datetime.now(UTC)
