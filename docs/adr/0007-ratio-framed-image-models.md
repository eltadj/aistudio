# 0007 — Modèles d’image cadrés par format, libellé des modèles

- Statut : accepté
- Date : 2026-12-21
- Ticket : ST-13

## Contexte

Le contrat des modèles d’image (M3-06, ADR 0002) suppose une taille en pixels : `image_sizes`
est obligatoire et le sélecteur n’offre que `size` (`LARGEURxHAUTEUR`). Nano Banana 3, que le
créateur veut comme modèle d’image par défaut, ne prend pas de taille : il prend un format
(`aspect_ratio`), une résolution par paliers (1K, 2K, 4K, 8K), un niveau de réflexion
(`thinking_level`) et 1 à 4 images, et il est facturé au jeton. Le sélecteur affichait aussi
l’identifiant technique du modèle (`google/nano-banana-3`) au lieu d’un nom lisible.

## Décision

- `ModelCapabilities` accepte un modèle d’image cadré par format : `image_sizes` **ou**
  `ratios` (formats de l’IR, `Aspect`, inchangée). `size` ne peut être offert qu’à un modèle
  qui a `image_sizes`.
- Le sélecteur d’un modèle d’image connaît trois paramètres de plus : `ratio` (valeurs parmi
  `ratios`), `resolution` (parmi `1K`, `2K`, `4K`, `8K`) et `thinking` (`minimal`, `medium`,
  `high`), stockés dans `GenerationSpec.params` comme les autres. Aucun champ de l’IR ne
  change.
- `label` (facultatif) nomme le modèle dans l’interface ; `GET /capabilities` le renvoie.
- Une modification ou une variation envoie `aspect_ratio: auto`, qui garde le cadre de la
  source ; une nouvelle image prend le format choisi, références ou non.
- Les balises `@ImageN` restent la notation du studio et sont vérifiées contre les images
  envoyées ; l’adaptateur les écrit `[image N]` pour un modèle qui ne les connaît pas.

## Conséquences

Ajouter un modèle d’image cadré par format = une entrée de `capabilities.yaml`, une de
`pricing.yaml` et un adaptateur qui lit `ratio` et `resolution`. Les dimensions exactes d’une
image ne sont connues qu’au téléchargement (sonde du média), plus avant l’appel. Nano Banana 3
produit au plus 4 images par appel : une planche de 6 cases ne tient pas en un appel, ce que
corrige ST-14 (une génération par case).
