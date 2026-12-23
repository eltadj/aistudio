# 0020 — Quel modèle de vidéo filme quoi

- Statut : accepté
- Date : 2026-12-23
- Tickets : M9-07

## Contexte

Le plan (section 11, passe `route`, et section 15) demande de choisir le moteur de vidéo clip par clip,
d’après ce qu’il vaut sur chaque type de plan, et de juger un nouveau modèle sans écrire de code. Ses
clips dans les épisodes disent ce que vaut un modèle, mais un modèle qui n’a rien filmé n’aura jamais de
clips. Il faut donc lui en faire filmer d’autres, et cela coûte de l’argent.

## Décision

1. **Six plans d’essai, les mêmes pour tous** (`config/evals/canaries.yaml`) : un visage, un geste, deux
   personnages, une marche, un objet, un lieu vide, de 4 secondes, sur les personnages dessinés de
   l’évaluation de Claude (M6-03). Aucune personne réelle.
2. **Un essai est demandé comme un clip d’épisode** (`emit`, dans le dialecte du modèle) et jugé avec les
   questions de la production. Un modèle ajouté à `config/capabilities.yaml` est donc essayé tel quel. Il
   lui faut un adaptateur et un dialecte existants : un fournisseur nouveau reste du code.
3. **Rien ne se lance tout seul.** Une personne lance les essais depuis « Qualité », le prix affiché
   d’abord, ou autorise un montant par nuit (`studio_settings`, au plus `max_night_usd`). La nuit essaie
   alors ce qui ne l’a jamais été, puis ce qui l’a été il y a plus de 30 jours, dans la limite du montant.
   Un modèle trop cher pour être choisi (point 6) attend une personne : ses essais ne changeraient rien.
   Tout passe par `BudgetGuard`, sur le budget du Lab.
4. **Les clips d’essai ont leur propre univers**, qu’aucune liste ne montre : la bibliothèque du créateur
   n’est pas encombrée, et leur coût a sa ligne dans « Coûts ».
5. **`model_evals` garde les notes** : `first_pass_accept` (les clips d’épisodes gardés du premier coup) et
   `canary_right` (les essais sans défaut), par modèle et par type de plan, recalculées chaque nuit et
   après chaque essai. Seuls comptent les deux derniers essais de chaque plan, du modèle tel qu’il est
   aujourd’hui : un autre modèle derrière le même nom repart de zéro.
6. **Le premier modèle de la configuration filme tout** tant qu’un autre ne fait pas nettement mieux
   (`min_gain`, 10 points) à un prix proche (`max_cost`, une fois et demie). Un essai compte pour un
   demi-clip. Quelques clips d’un type de plan sont lus à côté de tous les autres clips du modèle
   (`prior`), sinon trois réussites feraient une certitude. Sous `needed` clips, rien n’est comparé.
7. **Un clip déjà lancé garde son modèle.** Changer de modèle change la demande, donc sa clé : un clip
   approuvé redeviendrait à faire. Seuls les clips jamais lancés changent de modèle.
8. **Le découpage en clips suit le premier modèle.** Un autre modèle n’est proposé que s’il accepte la
   durée et le format du clip déjà formé.

## Conséquences

- Avec les modèles d’aujourd’hui, Muse Video 2 filme tout : Seedance 2.5 coûte près de six fois plus cher.
  Il est essayé si on le demande, et « Qualité » dit pourquoi il n’est pas choisi.
- Un essai complet d’un modèle coûte ses 24 secondes de film, plus le regard de Claude sur six clips.
- Une évaluation ne remplace pas l’avis du créateur : ses clips comptent double.
