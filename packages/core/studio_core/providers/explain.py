"""Provider and request errors in words a creator understands, with the fix to try (ST-10).

`explain(message)` reads the technical message of a refusal (our own checks before sending,
or the provider's answer) and returns a short French sentence saying what went wrong and a
hint saying what to do. The technical message is kept alongside, never replaced: it is what
a person sends when something still goes wrong. Unknown messages return None: the interface
then says so, with the technical message folded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Explanation:
    title: str
    hint: str

    def to_json(self) -> dict[str, str]:
        return {"title": self.title, "hint": self.hint}


_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"at least one reference image or audio clip is required", re.I),
        "Le modèle n’a reçu aucune image ni aucun son de référence.",
        "Mentionnez un personnage ou un lieu avec @, ajoutez une image de référence, "
        "ou retirez les mentions pour une vidéo à partir du texte seul.",
    ),
    (
        re.compile(
            r"tag @(Image|Video|Audio)(\d+) has no media|@(Image|Video|Audio)(\d+) has no", re.I
        ),
        "Le texte cite une référence qui n’est pas jointe.",
        "Retirez la mention @… du texte, ou ajoutez la référence qui lui correspond.",
    ),
    (
        re.compile(r"takes no reference video for a new video", re.I),
        "Une nouvelle vidéo ne peut pas partir d’une vidéo de référence.",
        "Utilisez « Modifier la vidéo » pour retoucher un clip, ou prenez une image du clip "
        "comme référence.",
    ),
    (
        re.compile(r"operator (edit|continue) not supported", re.I),
        "Ce modèle fait de nouvelles vidéos : il ne sait pas en modifier ni en prolonger une.",
        "Choisissez un autre modèle vidéo pour ce clip.",
    ),
    (
        re.compile(r"accepts (\d+) reference (image|video|audio)", re.I),
        "Trop de références pour ce modèle.",
        "Retirez quelques références : le modèle en accepte un nombre limité.",
    ),
    (
        re.compile(r"[\d.]+s of reference (video|audio), [\d.]+s at most", re.I),
        "Les vidéos ou les sons de référence sont trop longs pour ce modèle.",
        "Retirez-en, ou prenez un clip plus court : la durée permise vaut pour tous ensemble, "
        "le clip à modifier compris.",
    ),
    (
        re.compile(r"duration (\d+)s out of range", re.I),
        "Cette durée n’est pas possible avec ce modèle.",
        "Choisissez une durée entre les bornes proposées par le sélecteur.",
    ),
    (
        re.compile(r"ratio \S+ refused", re.I),
        "Ce format d’image n’est pas proposé par ce modèle.",
        "Choisissez un des formats du sélecteur.",
    ),
    (
        re.compile(r"multiples of 16|pixels, allowed|is not WIDTHxHEIGHT|size is required", re.I),
        "Cette taille d’image n’est pas acceptée par le modèle.",
        "Choisissez une des tailles proposées.",
    ),
    (
        re.compile(r"mask edits not supported|unknown field 'mask_url'", re.I),
        "Ce modèle ne sait pas retoucher une zone précise.",
        "Décrivez la zone à changer dans le texte, ou choisissez un modèle qui accepte les "
        "masques.",
    ),
    (
        re.compile(r"would refuse the request", re.I),
        "La requête ne correspond pas à ce que le fournisseur accepte : elle n’a pas été envoyée.",
        "Rien n’a été facturé. Changez de modèle ou de paramètres ; si cela se reproduit, "
        "transmettez le détail technique.",
    ),
    (
        re.compile(r"grammar is too large|schema is too complex", re.I),
        "Claude ne peut pas répondre sous la forme que le studio lui demande.",
        "Rien n’a été facturé, et ce n’est pas votre texte : transmettez le détail technique.",
    ),
    (
        re.compile(r"credit balance is too low", re.I),
        "Le compte Anthropic (Claude) n’a plus de crédit.",
        "Ajoutez du crédit dans la console d’Anthropic, puis relancez.",
    ),
    (
        re.compile(r"Claude did not (return|hand in)", re.I),
        "Claude n’a pas rendu une réponse utilisable, malgré plusieurs essais.",
        "Relancez, ou précisez votre demande : une phrase plus claire suffit souvent.",
    ),
    (
        re.compile(
            r"content[_ ]policy|policy violation|safety|flagged by|declined this request", re.I
        ),
        "Le fournisseur a refusé le contenu demandé.",
        "Reformulez la description (violence, nudité, personnes réelles, marques) puis relancez.",
    ),
    (
        re.compile(r"no_media_generated|did not generate the expected output", re.I),
        "Le modèle n’a rien produit pour cette description.",
        "Précisez ce que l’on doit voir, puis relancez.",
    ),
    (
        re.compile(r"file_download_error|image_load_error|image load error", re.I),
        "Le fournisseur n’a pas pu lire une des images jointes.",
        "Relancez. Si cela se répète, remplacez l’image de référence.",
    ),
    (
        re.compile(r"image_too_(small|large)|image too (small|large)|file_too_large", re.I),
        "Une image jointe n’a pas une taille acceptée par le modèle.",
        "Remplacez-la par une image plus grande si elle est minuscule, plus légère sinon.",
    ),
    (
        re.compile(r"rate[_ ]limit|too many requests|\b429\b", re.I),
        "Le fournisseur limite le nombre de demandes en ce moment.",
        "Relancez dans une minute ; le studio réessaie déjà seul quelques fois.",
    ),
    (
        re.compile(
            r"overloaded|unavailable|unreachable|cannot reach|timeout|timed out|\b50[234]\b", re.I
        ),
        "Le fournisseur ne répond pas ou est saturé.",
        "Relancez dans quelques minutes. Une génération échouée n’est pas facturée.",
    ),
    (
        re.compile(
            r"\b401\b|\b403\b|unauthori[sz]ed|forbidden|invalid key|FAL_KEY is not set", re.I
        ),
        "La clé du fournisseur est absente ou refusée.",
        "Vérifiez la clé dans les secrets du serveur, puis relancez.",
    ),
    (
        re.compile(r"budget", re.I),
        "Le budget prévu ne permet pas cette génération.",
        "Réduisez le nombre d’images ou la durée. Le budget du jour repart à zéro demain ; "
        "le plafond se change dans les réglages du serveur.",
    ),
]


UNEXPLAINED = Explanation(
    title="Cette étape s’est arrêtée sur une erreur inattendue.",
    hint="Relancez-la. Si cela recommence, transmettez le détail technique.",
)


def explain(message: str | None) -> Explanation | None:
    if not message:
        return None
    for pattern, title, hint in _RULES:
        if pattern.search(message):
            return Explanation(title=title, hint=hint)
    return None
