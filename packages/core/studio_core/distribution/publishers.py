"""Who sends to each network, with the keys this process holds (ADR 0025).

`Publishers` lives as long as the process; it opens an adapter for one task, so what the adapter
heard (`exchanges`) is that task's alone. Without a key a service is `ready` nowhere but where the
networks are played (`fakes`: tests, the browser suite, a laptop), never in production."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from studio_core.config import DistributionConfig, NetworkConfig
from studio_core.distribution.base import Network, Publisher
from studio_core.distribution.fake import FakeNetworks, FakePublisher
from studio_core.errors import ConfigError

Opener = Callable[[], Publisher]


@dataclass
class Publishers:
    config: DistributionConfig
    fakes: FakeNetworks | None = None
    openers: Mapping[str, Opener] = field(default_factory=dict)  # the services with a key

    def network(self, name: Network) -> NetworkConfig:
        network = self.config.networks.get(name)
        if network is None:
            raise ConfigError(f"no service sends to {name}")
        return network

    def ready(self, provider: str) -> bool:
        return self.fakes is not None or provider in self.openers

    def played(self, provider: str) -> bool:
        """Nothing really leaves: said on every screen."""
        return provider not in self.openers and self.fakes is not None

    def open(self, provider: str) -> Publisher:
        if provider in self.openers:
            return self.openers[provider]()
        if self.fakes is not None and provider in self.config.providers:
            return FakePublisher(provider, self.config, self.fakes)
        raise ConfigError(f"{provider} has no key in this process")
