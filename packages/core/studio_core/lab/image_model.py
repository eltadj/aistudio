"""The image model a person works with, and how it works (ST-35, ADR 0021).

One choice for the whole studio (`lab/model_choice.py`): the Lab, the sheets, Claude's cards, the
Autopilot and the storyboard alike make their images with it.
"""

from __future__ import annotations

from studio_core.lab.model_choice import ModelChoices


class ImageModels(ModelChoices):
    kind = "image"
    key = "image_model"
    missing = "Aucun modèle d’image n’est configuré : ajoutez sa clé dans les réglages"


__all__ = ["ImageModels"]
