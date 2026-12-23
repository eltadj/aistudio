# 0019 — Ce que le studio apprend des décisions

- Statut : accepté
- Date : 2026-12-23
- Tickets : M9-04, M9-05, M9-06, M9-07

## Contexte

Le plan (sections 11, 13 et 15) prévoit quatre apprentissages : la confiance dans un clip, une tête
d’identité, le choix des références et le choix du moteur. Tous partent de la même matière : les clips
qu’une personne a gardés ou refusés. Au début, il y en a très peu, et le studio doit marcher sans rien
avoir appris. Il fallait dire ce qui est appris, quand, à partir de combien de décisions, et comment une
personne voit si c’est utile.

## Décision

1. **Une seule source : les verdicts.** `learning/outcomes.py` lit `reviews`, `takes` et `generations`. Ce
   que le studio a gardé seul (`agent:qc`) n’apprend rien au studio : seules les décisions d’une personne
   comptent, la dernière pour chaque prise.
2. **Une seule nuit.** `NightlyWorkflow` (3 h 17, fuseau du budget) lance ces lectures l’une après
   l’autre. Le worker crée ou met à jour ce rendez-vous Temporal en démarrant ; une personne peut le
   mettre en pause, et il le reste. Une personne peut aussi tout relire tout de suite dans « Qualité ».
   Rien de cela n’appelle un fournisseur.
3. **Rien n’est appris sans preuve.** Chaque apprentissage a un nombre minimal de décisions, se mesure sur
   des clips qu’il n’a pas vus, et n’est utilisé que s’il fait mieux que l’existant. Avant cela, le studio
   se comporte exactement comme sans lui. Les réglages sont dans `config/learning.yaml`.
4. **La confiance est corrigée, pas remplacée** (M9-05, migration `0015`). `takes.raw_confidence` garde ce
   que le contrôle qualité a dit ; `take_confidence` est cette valeur passée dans la courbe en vigueur, une
   régression isotone : deux clips gardent leur ordre, et leur valeur devient la part de clips gardés. La
   courbe et ses mesures sont une ligne de `calibrations`, jamais modifiée. Les prises en attente sont
   dites à la nouvelle manière ; une prise décidée garde ce qui avait été dit ce jour-là.
5. **L’écart est mesuré sur des clips non vus** (cinq tours) : c’est l’erreur de calibration attendue, en
   points, avant et après. La page « Qualité » (S18) la montre, avec la courbe et ses chiffres.
6. **Un clip imaginaire par marche** (`prior`) : trois clips gardés de suite ne sont pas une certitude.
   Sans lui, le pilote automatique garderait tout dès que la dernière marche est pleine.
7. **L’audit au hasard existe depuis M6** (`verdict.audit`, 10 %) : la page dit combien de ces clips, que
   le studio aurait gardés seul, étaient vraiment bons.

## Conséquences

- La régression et la mesure sont écrites en Python simple (`learning/calibration.py`) : quarante lignes
  vérifiées par des propriétés, plutôt que scikit-learn dans l’image du worker.
- « Qualité » porte sur tous les univers : ce sont les yeux du studio qu’on mesure, pas une histoire.
