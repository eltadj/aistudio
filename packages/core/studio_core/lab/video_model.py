"""The video model a person works with, and how it works (ST-51, ADR 0024).

One choice for the whole studio (`lab/model_choice.py`): the Lab, the motion sheets, Claude's cards
and the clips of episodes alike. Until a person chooses, the Lab takes the first model of the
catalogue and an episode the one the trials recommend (`learning/router.py`); a person may leave
it to the studio again. A clip already filmed keeps its model until it is made again.
"""

from __future__ import annotations

from studio_core.lab.model_choice import ModelChoices


class VideoModels(ModelChoices):
    kind = "video"
    key = "video_model"
    missing = "Aucun modèle de vidéo n’est configuré : ajoutez sa clé dans les réglages"


__all__ = ["VideoModels"]
