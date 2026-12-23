# 0021 — Le modèle d’image et sa qualité, choisis à tout moment

- Statut : accepté
- Date : 2026-12-23
- Tickets : ST-34, ST-35

## Contexte

Demande du créateur : ajouter ChatGPT Image, choisir et changer à tout moment entre ChatGPT Image, Muse et
Nano Banana, à toutes les étapes et pour toutes les activités du studio, et choisir aussi la qualité (basse,
haute…). Jusqu’ici, seul le composeur du Lab offrait un choix. Les planches, les variations, les retouches,
Claude, l’Autopilot et le storyboard prenaient le premier modèle de la configuration, chacun à sa façon.

## Décision

1. **GPT Image 2.6 d’OpenAI, par fal**, avec la clé fal déjà en place. fal en sert deux versions au même
   prix : Flare, rapide, et Sunburst, plus lente et plus fine. Ce sont deux modèles au catalogue
   (`providers/fal_gpt_image.py`). Le modèle dessine à toute taille : le format et la résolution du
   sélecteur deviennent des pixels exacts ; une retouche ou une variation garde la taille de sa source.
2. **Un réglage de plus pour un modèle d’image : `quality`** (`low`, `medium`, `high`, `xhigh`, `max`),
   rangé dans `GenerationSpec.params` comme les autres. L’IR ne change pas. Le réglage « auto » d’OpenAI
   n’est pas offert : il ferait un prix qu’on ne peut pas annoncer. `value_labels` donne les mots de l’écran.
3. **Le prix dépend de la taille et de la qualité** (`output_size_tokens` dans `config/pricing.yaml`). La
   règle redonne les prix publiés par fal (haute, très haute, maximale). fal ne dit pas ce qu’un appel a
   coûté : l’estimation est réglée, puis comparée à sa facturation dans « Coûts ».
4. **Un seul choix pour tout le studio** (`lab/image_model.py`, clé `image_model` de `studio_settings`,
   `GET` et `PUT /image-model`, une personne seulement). Il se change depuis la barre du haut de chaque
   écran et à côté de chaque lancement. Ce qu’on lance ensuite l’utilise : concepts, directions, planches,
   variations, retouches, cartes de Claude, Autopilot, storyboard.
5. **Chaque modèle garde ses propres réglages** (`MANNER` : qualité, résolution, réflexion), retrouvés quand
   on y revient. Le cadre et le nombre d’images appartiennent à chaque lancement.
6. **Ce qui est fait garde son modèle.** Changer de modèle ne périme aucune image du storyboard : une image
   est comparée à ce que son propre modèle recevrait aujourd’hui (`Still.keys`). La refaire prend le modèle du
   moment.
7. **Une carte de Claude pas encore lancée a son propre choix**, qui part de celui du studio et ne le change
   pas : `PUT /chat/messages/{id}/cards/{n}/model` refait son plan et son prix.
8. **Le modèle par défaut reste Nano Banana 3.** Un modèle choisi qui n’existe plus rend la main au premier
   du catalogue.

## Conséquences

- Un écran qui fait des images ne prend jamais `models[0]` : il lit `useImageModel` et montre
  `ImageModelButton`. Côté serveur, `ImageModels.of()` ou `current()`.
- Une retouche de zone suit le choix du studio. Un modèle qui ne lit pas les contours reçoit la zone en mots ;
  un clic passe à un modèle qui suit le contour exact.
- Le nombre de jetons des qualités basse et moyenne, et ce que coûte la réflexion, viennent de mesures de
  tiers : à calibrer avec la facturation de fal.
- Un modèle d’image de plus reste une entrée de `capabilities.yaml`, une de `pricing.yaml` et un adaptateur :
  il apparaît alors dans tous les menus.
