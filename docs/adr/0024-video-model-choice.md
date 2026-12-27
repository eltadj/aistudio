# 0024 — HeyGen Video 1, et le modèle vidéo choisi à tout moment

- Statut : accepté
- Date : 2026-12-27
- Tickets : ST-50, ST-51

## Contexte

Demande du créateur : choisir le modèle des vidéos comme celui des images (ADR 0021), et ajouter HeyGen
Video 1, servi par fal. Jusqu’ici, seul le composeur du Lab laissait choisir. Les épisodes suivaient le premier
modèle du catalogue ou celui que les essais recommandent (ADR 0020), sans qu’une personne puisse trancher.

HeyGen Video 1 fait des vidéos nouvelles, son compris, à partir de mots, d’une première image, ou de
références (neuf images, trois vidéos, trois sons). Il ne modifie ni ne prolonge un clip. Mesuré sur les
exemples publiés par fal : 24 images par seconde, et un cadre vertical de 768 × 1344 là où Muse en fait un
de 720 × 1280.

## Décision

1. **HeyGen Video 1 par fal**, avec la clé fal déjà en place (`providers/heygen.py`, trois routes). Une
   première image seule part par la route qui s’ouvre exactement sur elle ; avec une voix ou d’autres
   références, tout part par la route des références, comme pour les autres moteurs (ADR 0022).
2. **De 5 à 15 secondes.** Le schéma de fal accepte jusqu’à 30, sa page annonce 5 à 15 : on garde ce que les
   deux disent.
3. **Son prix suit la demande** (`video` dans `config/pricing.yaml`, `PriceBook.quote_video`) : la définition,
   la route, les secondes des vidéos envoyées, et chaque image au-delà de la deuxième. Le registre ne garde que
   les secondes, donc ses règlements ne sont pas repris par la correction des anciens tarifs (ADR 0006).
4. **Nos mots partent tels quels** (`enhancement: disabled`). Le fournisseur réécrit le texte par défaut ; or
   le studio y écrit la fiche de continuité, qu’un ajout pourrait contredire. Une personne peut choisir une
   des trois réécritures.
5. **Un clip se modifie avec un autre modèle que le sien.** Muse et Seedance n’acceptent qu’un de leurs cadres
   exacts. Un clip d’une forme presque pareille (`input_gap`, 3 %) est recoupé et remis à leur cadence avant de
   partir ; une forme différente est refusée, comme avant. La même règle remplit le cadre du montage quand un
   épisode mêle les modèles (`media/framing.py`) : pas de bandes noires pour un écart que personne ne voit.
6. **Un seul choix pour tout le studio** (`lab/video_model.py`, clé `video_model` de `studio_settings`, `GET` et
   `PUT /video-model`, une personne seulement), avec les réglages que chaque modèle garde. Il partage le code
   du choix des images (`lab/model_choice.py`).
7. **« Au choix du studio » reste une réponse**, et la réponse de départ : le premier modèle du catalogue dans
   le Lab, le modèle conseillé par les essais dans un épisode. Un modèle choisi par une personne passe avant ce
   conseil.
8. **Ce qui est filmé garde son modèle.** Un clip lancé reste comparé à ce que son propre modèle recevrait,
   avec ses réglages (colonne `generation_units.manner`, migration 0018) ; changer de modèle ne périme donc
   rien. Un clip jamais lancé suit le choix.
9. **Refaire un clip redemande tout.** La nouvelle prise prend le modèle du moment : celui d’une personne, sinon
   celui que les essais conseillent. L’écran le dit avant le prix, et chaque prise porte ensuite le nom de son
   modèle.
10. **Un modèle qui ne sait pas faire est remplacé, et c’est dit.** HeyGen ne modifie pas une vidéo : « Modifier
    la vidéo », les réparations et les prolongements passent par le premier modèle qui sait, sans toucher au
    choix. Un plan trop long pour le modèle choisi, ou d’un format qu’il ne fait pas, va de même au conseil des
    essais.
11. **Les prix comparés sont ceux d’un nouveau clip de cinq secondes**, par les mêmes estimations que les
    lancements, jamais calculés dans la page.

## Conséquences

- Un modèle vidéo de plus reste une entrée de `capabilities.yaml`, une de `pricing.yaml`, un adaptateur et son
  `Wire` dans `tests/unit/test_video_contract.py`.
- Un clip de moins de cinq secondes coûte cinq secondes avec HeyGen, quatre avec Muse : la durée demandée suit
  le modèle qui filme, et le montage coupe à la durée du plan.
- Rien n’est prouvé sur la tenue d’un personnage ou d’une voix avec ce modèle : le premier essai réel le dira,
  et les plans d’essai de « Qualité » le compareront aux autres.
- fal ne dit pas de limite de durée pour les sons de référence ; le modèle dont celui-ci dérive en a une (15
  secondes en tout). À vérifier au premier clip parlé.
