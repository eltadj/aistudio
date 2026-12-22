# 0012 — L’Autopilot du Lab : une conduite, une enveloppe, des arrêts

- Statut : accepté
- Date : 2026-12-22
- Ticket : L2-09

## Contexte

Le plan (17.10) demande un mode où Claude mène le parcours d’un personnage, d’un lieu ou d’un
accessoire dans une limite de dépense, s’arrête quand il a besoin de la personne, et se laisse
interrompre. Le parcours existait, le mode n’était qu’une étiquette : rien ne le menait, rien ne
retenait la dépense d’une conduite, et un workflow lancé ne recevait que `cancel`.

## Décision

1. **Une conduite est une ligne** (`autopilot_runs`, migration 0010) : son enveloppe (budget, nombre
   d’actions, étapes, arrêts demandés), ses étapes avec prix prévu et prix réel, son arrêt, la consigne en
   cours. Une exploration a au plus une conduite ouverte. Le workflow `LabAutopilotWorkflow` ne garde
   aucun état du métier : il demande la décision suivante, lance, attend, recommence. S’arrêter, c’est
   finir le workflow ; continuer en lance un autre sur la même ligne.
2. **L’enveloppe est un plafond de `BudgetGuard`**, comme celui du jour : chaque réservation d’une
   conduite porte `autopilot_run_id` et passe aussi par ce plafond. La conduite s’arrête avant, à 80 %
   (`ui.autopilot.stop_at`), quand l’action suivante dépasserait ce seuil.
3. **Quatre étapes** : la fiche, les concepts (et le choix du meilleur par Claude, sans note chiffrée),
   la planche, les voix. L’Autopilot ne valide jamais une référence, ne choisit pas la référence
   officielle ni la voix, et ne fait rien entrer au canon (règle 11) : il s’arrête, et le dit.
4. **Un arrêt a une raison, une phrase et une suite** : références à valider, enveloppe, image douteuse
   (contrôles de composition ; identité si un comparateur est configuré), choix du concept, échec, refus du
   modèle, service absent, fin. L’arrêt paraît dans la barre du parcours, dans le panneau de Claude,
   dans « À valider » et en notification. « Continuer » n’est possible qu’une fois la raison levée.
5. **Les signaux ont une seule porte**, `POST /workflows/{id}/signal`, pour une conduite, une planche
   ou une génération, chacune avec les signaux qu’elle sait suivre (`WORKFLOW_SIGNALS`). `amend` ajoute
   la consigne aux générations pas encore parties : la requête et son empreinte sont recalculées avant
   l’envoi, jamais après. `replace_reference` et `regenerate` concernent un plan : ils arrivent avec M5.
6. « Auto » n’est proposé que dans un parcours guidé. Ailleurs il n’y a rien à mener.

## Conséquences

- L’API et le worker construisent les mêmes services depuis `studio_core/deps.py` (`StudioDeps`) et
  `studio_core/clients.py`.
- Sans clé Claude, une conduite qui aurait besoin de la fiche ou des concepts est refusée avant de partir.
- L’épisode aura sa propre conduite (M5) : le mode et les signaux sont les mêmes, l’enveloppe est le
  budget de l’épisode.
