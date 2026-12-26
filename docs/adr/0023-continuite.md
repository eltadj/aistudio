# 0023 — La continuité, écrite avant de dessiner et vérifiée par quelqu’un qui voit tout l’épisode

- Statut : accepté ; en ligne seulement après l’accord du créateur
- Date : 2026-12-26
- Tickets : ST-44 à ST-49
- Branche : `claude/continuity`

## Contexte

Le premier épisode complet du créateur montrait des ruptures graves d’un plan à l’autre : une tenue qui
change au milieu d’une scène, des pieds nus puis des chaussures, une coiffeuse qui passe de droite à
gauche, une porte ouverte par son verrou. Chaque clip, pris seul, avait passé les contrôles.

Quatre causes, toutes dans le studio :

1. **Personne n’écrivait la continuité.** Le découpage disait qui est là et ce qui se passe, jamais ce
   qui est porté, tenu, posé, ni où sont les meubles. Chaque image l’inventait.
2. **Chaque image était dessinée seule**, quatre à la fois, sans voir les autres.
3. **Personne ne regardait l’ensemble.** Une planche se jugeait d’un coup d’œil, sans contrôle.
4. **Le contrôle d’un clip ne regardait que ce clip**, une image toutes les deux secondes, contre une
   seule image. Il ne pouvait voir ni une rupture avec le plan voisin, ni un geste raté entre deux
   images. Le plan demandait déjà deux images par seconde (section 15).

## Décision

**Une fiche de continuité** (`ContinuitySheet`, IR `continuity.py`, ST-44), écrite par Claude dès que
les plans existent et avant toute image. Il lit le script, les plans, le canon, les plateaux, et regarde
les images officielles. La fiche contient :

- les *tenues* (`Look`) : une personne de la tête aux pieds tant que rien ne la change ;
- les *lieux* (`RoomPlan`) : où est chaque meuble, vu d’un point nommé ;
- une ligne par plan (`ShotSheet`) : tenues, ce que tient chaque main au début et à la fin, objets,
  lumière, ce qu’on voit derrière, le geste étape par étape avec ses vrais contacts, et la raison d’un
  changement (montré, ellipse, voulu par l’histoire).

Des règles vérifient la réponse sans rien payer : une ligne par plan, une seule tenue par personne, pas
de changement sans raison, la tenue du canon respectée. Une tenue qu’aucune image validée ne montre
arrête l’épisode : la créer, ou accepter de la dessiner d’après les mots.

**Un storyboard dessiné dans l’ordre** (ST-45) : chaque image reçoit sa ligne de la fiche et les images
déjà dessinées qui montrent la même tenue ou le même lieu.

**Trois regards** : tout le storyboard avant les clips (ST-46), chaque clip avec la fiche et ses voisins
(ST-47), tout le film, son compris, avant la publication (ST-48). Ils parlent la même langue
(`ContinuityNote`) :

- `contradiction` : on le voit, et rien ne l’explique. Sérieuse, elle bloque ;
- `uncertain` : caché, dans un miroir, ou trop loin. Elle est dite et n’arrête personne ;
- ce qui est conforme n’est pas une remarque ; ce qui n’a pas pu être regardé est dit « non vérifié ».

Une personne répond à une remarque qui bloque : elle refait le plan, ou dit « c’est voulu ». Aucun
agent ne peut le dire à sa place, et l’Autopilote s’arrête là.

**Tout vit dans `episodes.build`**, comme le reste de l’état d’un épisode : pas de table, pas de
migration. La fiche appartient à son découpage ; un autre découpage, une autre fiche.

## Conséquences

- Un épisode commencé avant n’a pas de fiche : rien ne change pour lui, ni ses textes, ni ses clés, ni
  son prix. On peut demander sa fiche ou le contrôle de son film à la main.
- Le storyboard est plus lent : une image attend celle dont elle dépend.
- Ces regards coûtent. Chacun est annoncé avec l’étape qui le déclenche, passe par `BudgetGuard` et
  s’inscrit au registre comme les autres.
- Le contrôle ne vaut que ce que valent les yeux de Claude : le jeu d’essai (ST-49) les mesure, et
  l’épisode du créateur sert d’examen, hors du dépôt.

## Ce qui est vu, et par qui

Les dix essais viennent d’un audit extérieur du premier épisode du créateur (T01 à T10).

| Essai | Ce qui ne doit plus passer | Vu d’abord par | Mesuré par |
| --- | --- | --- | --- |
| T01 | Des chaussures qui apparaissent d’un plan à l’autre | fiche, storyboard | film `shoes` ; `shoes-shown` (on la voit les mettre) |
| T02 | Un vêtement porté, puis mis | fiche, storyboard | film `coat` |
| T03 | Un meuble qui change de côté | storyboard, clips | film `room` |
| T04 | Une main à côté de la poignée, une porte dans le mauvais sens | clips (deux images par seconde) | film `door` |
| T05 | Un visage qui n’est plus le même | storyboard, film | film `door` ; un visage triste n’en est pas un autre |
| T06 | Des pieds qui glissent | non mesuré : cela ne se voit pas sur des images fixes | jugement du clip (M6) |
| T07 | Une réplique qui n’est pas sur les lèvres | contrôle du dialogue (M6-03) | non mesuré ici : des dessins ne parlent pas |
| T08 | Un geste fait deux fois | fiche, film | film `letter` |
| T09 | Un plan retiré : les nouveaux voisins sont comparés | `production/continuity.py` | `tests/unit/test_comparing.py` |
| T10 | Le film compris sans connaître l’histoire | film (« ce qu’un spectateur en retient ») | lu par une personne |

`scripts/eval_continuity.py` note chaque regard : ce qu’il trouve, ce qu’il invente, son prix. Ses notes
manquent tant qu’une personne n’a pas accepté de le payer. Un épisode déjà publié se fait regarder depuis
l’interface (« Vérifier le film ») : rien n’y change.
