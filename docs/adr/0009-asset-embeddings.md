# 0009 — Un vecteur par image, quelle que soit son origine

- Statut : accepté
- Date : 2026-12-22
- Ticket : L2-04

## Contexte

Les vecteurs d’identité vivent dans `capsule_items.embedding` : seule une référence en a un. La
comparaison de deux sorties (L2-04), « plus comme celle-ci » dans la galerie (L2-11) et le contrôle
qualité des prises (M6) mesurent des images qui ne sont pas, ou pas encore, des références.

## Décision

Une table `asset_embeddings (asset_id, model, embedding vector(1024), created_at)`, clé
`(asset_id, model)`, index HNSW cosinus. Le vecteur appartient à l’image, pas à son usage : une image
mesurée une fois ne l’est plus jamais (l’objet est adressé par contenu). `capsule_items.embedding`
reste ce qu’il est pour les références ; `AssetVectors` lit les deux et ne paie que ce qui manque,
par `BudgetGuard`.

## Conséquences

- Migration `0009_asset_embeddings`, additive ; aucune donnée existante ne change.
- Sans service d’embedding configuré, la table reste vide et aucune note n’est affichée (ST-17).
