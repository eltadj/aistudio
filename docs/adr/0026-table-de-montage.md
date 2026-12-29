# 0026 — La table de montage : le film entre les mains d'une personne

- Statut : accepté
- Date : 2026-12-28
- Ticket : TM-01 à TM-07

## Contexte

Le montage (M8, ADR 0015) est une fonction : les clips gardés entrent, le film sort, plan après plan,
coupé net à la durée du storyboard. La personne ne pouvait choisir que le plan du moment fort. Retour du
créateur : « si le montage est juste coller les scènes entre elles ce n'est pas bon », « la première scène
est coupée trop tôt », puis « tu dois créer un vrai studio où j'ai vraiment la main sur la vidéo, où je peux
ajouter des choses, couper un plan, le rallonger ».

## Décision

**Un document, `FilmEdit` (`ir/edit.py`).** Des morceaux d'image à la suite, sans trou (`Piece` : un bout de clip,
une image fixe ou une couleur, avec sa vitesse, son cadrage, ses couleurs, son volume, le son qui déborde avant
ou après, et la façon dont il remplace le précédent), des sons posés sur le film (`Sound`) et des titres (`Title`). Tout est
compté en images du film. Un morceau plus long que ce qui reste de son clip tient sa dernière image.

**Le montage du studio reste le point de départ.** `post/cutting.document` l'écrit sous cette forme. Tant que
personne n'a rien mis en service, rien ne change : même code, mêmes clés, mêmes fichiers. Un document identique
au montage du studio est enregistré comme tel (contenu nul), et ses films sont retrouvés.

**Un brouillon, puis des versions** (table `film_edits`, migration 0020). Le numéro 0 est le brouillon, enregistré
au fil du travail avec un numéro de révision : un enregistrement parti d'une copie plus ancienne est refusé
(`stale_revision`), jamais fondu en silence. « Utiliser ce montage » en fait une version, qui ne change plus ; la
dernière est le film. Seule une personne écrit (`HumanDep`).

**Un morceau suit l'épisode** (`follow`) : une autre prise gardée prend sa place, un plan ajouté depuis revient à
son endroit, un plan retiré par la personne reste retiré.

**Le navigateur joue le montage avant qu'il soit fabriqué**, avec les mêmes calculs que le serveur : bandes de
son, baisse de la musique sous les voix, sous-titres, couleurs. Les deux côtés lisent `tests/fixtures/film-edit.json`.
Les couleurs sont une matrice 3 × 4 : `colorchannelmixer` d'un côté, le dessin WebGL du lecteur (`film-screen.ts`)
de l'autre, qui fait du même coup les fondus et le cadrage.

**Le son est mixé à l'échantillon** (`post/mix.py`, numpy) au lieu d'être collé morceau par morceau : les sons se
chevauchent, bouclent, s'effacent sous une réplique.

**Un épisode publié peut être remonté.** Ses fichiers sont refaits et remplacent les anciens dans
`episodes.build.release`. Le canon ne bouge pas, et ce qui est déjà parti vers les réseaux, ou préparé, garde le
fichier exact qui avait été confirmé (ADR 0025).

**Un montage fait par une personne n'est pas regardé de nouveau par Claude** : le contrôle du film (ADR 0023)
compare des clips, et ce sont les mêmes. Elle peut le demander.

**Le studio coupe sur l'action** (TM-05). Trois changements, sans rien acheter de plus :

- La demande d'un clip dit sa vraie durée (`rules-3`, `units.settle_s`) : le geste se finit un peu avant la fin, puis
  la vie continue sans rien de nouveau. Avant, elle ne disait que la durée du plan, plus courte que le clip acheté.
- Claude dit, dans la réponse qu'il donne déjà sur chaque clip, à quelle image le geste de chaque plan est fini
  (`JudgeAnswer.action_over`). Aucun appel de plus.
- La coupe attend ce moment, plus `post.hold_s` : jamais avant la durée du storyboard, ni pendant une réplique, ni au-delà
  du clip. Un clip contrôlé avant garde sa coupe. Sur la table, « Couper à la fin du geste » le fait d'un clic.

Un clip déjà lancé garde sa demande et sa clé : il n'est pas à refaire pour cela.

**Accorder les couleurs est un point de départ, pas une correction cachée** (TM-06). Le navigateur mesure les images
montrées (moyenne, contraste, force des couleurs) et en tire les cinq réglages qu'une personne a déjà en main. Elle
accorde un plan à son voisin, ou les plans du même décor à celui qu'elle choisit, et dose l'accord (60 % au départ).
Les limites sont dans `post.table.match`. Rien ne s'applique tout seul : sur l'épisode 1, l'accord complet
rapprochait les plans mais brunissait les chemises blanches.

## Conséquences

- `Cut.shot_id` peut être nul (ce qu'une personne a ajouté) : qui lit une ligne de temps le vérifie.
- `CutOut.shot_id` devient facultatif, et `MontageOut` dit quelle version est en service et si un brouillon attend.
- Un fichier OpenTimelineIO exporté contient les vitesses, les fondus, les sons et les médias ajoutés ; les titres y
  sont des repères, le cadrage et les couleurs des métadonnées : chaque logiciel a les siens.
- Rien de tout cela n'est payant. Faire durer un plan au-delà de son clip tient une image ; le filmer plus long
  reste une prise, avec son prix d'abord.
