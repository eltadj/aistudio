"""What a network takes, checked before anything is sent (D-01, D-02). Pure: the limits are those
of config/distribution.yaml, and a post nobody would take never costs a request."""

from __future__ import annotations

import re
from collections.abc import Sequence

from studio_core.config import DistributionConfig, NetworkConfig
from studio_core.distribution.base import Account, FileFacts, Format, Network, Post, Refusal

_SHAPES = {"vertical": "verticale", "square": "carrée", "horizontal": "horizontale"}


def units(text: str) -> int:
    """The length of a text as the networks count it: an emoji is two."""
    return len(text.encode("utf-16-le")) // 2


def spoken(seconds: float) -> str:
    """« 45 s », « 3 min », « 1 h 30 »."""
    if seconds < 60:
        return f"{seconds:g} s".replace(".", ",")
    minutes, rest = divmod(round(seconds), 60)
    if minutes < 60:
        return f"{minutes} min {rest:02d}" if rest else f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d}" if minutes else f"{hours} h"


def format_of(network: NetworkConfig, file: FileFacts) -> Format:
    """What the network makes of this file: the first of its formats that takes it, else the last,
    whose limits then say what is wrong."""
    for name, wanted in network.formats.items():
        if file.shape in wanted.shapes and wanted.min_s <= file.seconds <= wanted.max_s:
            return name
    return list(network.formats)[-1]


def _file(post: Post, account: Account, config: DistributionConfig) -> list[Refusal]:
    network = config.networks[post.network]
    file, found = post.file, []
    limits = network.formats.get(post.format)
    if limits is None:
        return [Refusal(code="format", message=f"{network.label} ne connaît pas ce format.")]
    kinds = config.files
    if file.container not in kinds.containers:
        found.append(Refusal(code="container", message="Le fichier n’est pas une vidéo MP4."))
    if file.video_codec not in kinds.video_codecs:
        found.append(Refusal(code="codec", message="Les images du fichier ne sont pas en H.264."))
    if file.audio_codec is not None and file.audio_codec not in kinds.audio_codecs:
        found.append(Refusal(code="codec", message="Le son du fichier n’est pas en AAC."))
    if file.shape not in limits.shapes:
        found.append(
            Refusal(
                code="shape",
                message=f"{network.label} ({limits.label}) ne prend pas une vidéo "
                f"{_SHAPES[file.shape]}.",
            )
        )
    longest = limits.max_s
    if network.unverified_max_s is not None and not account.long_videos:
        longest = min(longest, network.unverified_max_s)
    if file.seconds > longest:
        verify = longest < limits.max_s
        found.append(
            Refusal(
                code="too_long",
                message=f"{spoken(file.seconds)}, au-delà des {spoken(longest)} de "
                f"{network.label} ({limits.label})."
                + (
                    " Faites vérifier la chaîne par téléphone pour aller au-delà." if verify else ""
                ),
            )
        )
    elif file.seconds < limits.min_s:
        found.append(
            Refusal(
                code="too_short",
                message=f"{spoken(file.seconds)}, sous les {spoken(limits.min_s)} que demande "
                f"{network.label} ({limits.label}).",
            )
        )
    if file.bytes > limits.max_mb * 1_000_000:
        found.append(
            Refusal(
                code="too_heavy",
                message=f"{file.bytes / 1e6:.0f} Mo, au-delà des {limits.max_mb} Mo de "
                f"{network.label}.",
            )
        )
    return found


def words_refused(
    network: NetworkConfig, title: str, text: str, tags: Sequence[str]
) -> list[Refusal]:
    """What the network would refuse of these words."""
    found: list[Refusal] = []
    title, text = title.strip(), text.strip()
    if network.title:
        if not title:
            found.append(
                Refusal(
                    code="no_title", field="title", message=f"{network.label} demande un titre."
                )
            )
        elif units(title) > network.title:
            found.append(
                Refusal(
                    code="long_title",
                    field="title",
                    message=f"Titre de {units(title)} caractères ; {network.label} en prend "
                    f"{network.title}.",
                )
            )
    if units(text) > network.text:
        found.append(
            Refusal(
                code="long_text",
                field="text",
                message=f"Texte de {units(text)} caractères ; {network.label} en prend "
                f"{network.text}.",
            )
        )
    if network.forbidden:
        for name, said, where in (("title", "Le titre", title), ("text", "Le texte", text)):
            if re.search(f"[{re.escape(network.forbidden)}]", where):
                signs = " ou ".join(f"« {c} »" for c in network.forbidden)
                found.append(
                    Refusal(
                        code="forbidden",
                        field="title" if name == "title" else "text",
                        message=f"{said} contient {signs}, que {network.label} refuse.",
                    )
                )
    if network.tags and units("".join(tags)) > network.tags:
        found.append(
            Refusal(
                code="long_tags",
                field="tags",
                message=f"Les mots-clés dépassent {network.tags} caractères en tout.",
            )
        )
    return found


def refusals(post: Post, account: Account, config: DistributionConfig) -> list[Refusal]:
    """Everything that would be refused, the account first."""
    network = config.networks[post.network]
    found: list[Refusal] = []
    if account.state != "connected":
        found.append(
            Refusal(
                code="access",
                field="account",
                message=f"{network.label} n’accepte plus l’accès à ce compte : reconnectez-le."
                if account.state == "reconnect"
                else f"{network.label} bloque les envois vers ce compte.",
            )
        )
    found += _file(post, account, config)
    found += words_refused(network, post.title, post.text, post.tags)
    if post.visibility not in network.visibilities:
        found.append(
            Refusal(
                code="visibility",
                field="visibility",
                message=f"{network.label} ne propose pas cette visibilité.",
            )
        )
    if network.asks_kids and post.made_for_kids is None:
        found.append(
            Refusal(
                code="kids",
                field="kids",
                message=f"{network.label} demande si la vidéo est conçue pour les enfants : "
                "à vous de répondre.",
            )
        )
    return found


def served_by(config: DistributionConfig, provider: str) -> list[Network]:
    return [name for name, network in config.networks.items() if network.provider == provider]
