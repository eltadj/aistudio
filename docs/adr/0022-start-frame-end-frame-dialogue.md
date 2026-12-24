# 0022 — Partir d’une image, finir sur une image, et faire parler sans perdre ni le dessin ni la voix

- Statut : accepté ; pour les dialogues, le 24 décembre 2026, après les essais 1 à 3 et le choix du créateur
  (« Appliquer la méthode F »)
- Date : 2026-12-23, dialogues le 2026-12-24
- Tickets : ST-37 à ST-43
- Branche : `claude/start-end-frames` jusqu’à la validation du créateur, le 24 décembre 2026 (« Mettre en ligne »)

## Contexte

Le créateur a comparé une image et la vidéo faite avec elle : dans l’image, le personnage et son décor
sont un seul dessin ; dans la vidéo, il a l’air collé dessus. Cause : la vidéo était demandée avec des
**références** (le personnage sur fond neutre d’un côté, le décor de l’autre), que le modèle vidéo
assemblait lui-même. Un modèle d’image sait dessiner les deux ensemble ; le modèle vidéo doit partir de ce
dessin, pas le refaire.

Il a validé le principe d’un pipeline conduit par une image de départ, avec une image de fin facultative,
à une condition : les scènes avec dialogue ne doivent pas y perdre leur cohérence.

## Décision

1. **Une image de départ par plan.** Le modèle d’image dessine les personnages et le décor ensemble, d’après
   les références du canon. Une personne valide cette image avant qu’une seconde de vidéo soit payée. Le clip
   part exactement d’elle : c’est `image_url` d’`image-to-video`, pas une référence de plus.
2. **Un plan est un clip**, demandé avec sa seule image, et avec la voix de ceux qui y parlent. Le
   personnage sur fond neutre et le lieu vide n’en font plus partie : c’est eux que le modèle assemblait.
3. **Une image de fin, au choix**, faite en retouchant l’image de départ (même cadre, même décor), validée
   de la même façon. Muse Video 2 n’en prend pas ; Seedance 2.5 oui (`end_image_url`), environ six fois plus
   cher la seconde. Elle sert donc aux plans dont l’arrivée compte, jamais par défaut.
4. **Les clips déjà faits gardent leur demande** (`rules-1`). Filmé de nouveau, un clip est demandé de la
   nouvelle façon (`rules-2`).

## Les dialogues : ce qui s’oppose

Aucune route vidéo de fal ne prend à la fois une première image exacte et la voix du personnage :

| Route | Première image exacte | Voix donnée | Image de fin |
| --- | --- | --- | --- |
| Muse `reference-to-video` (aujourd’hui) | non, une référence | oui | non |
| Muse `image-to-video` | oui | non, elle invente une voix | non |
| Muse `continue-video` | la dernière image du clip reçu | oui | non |
| Seedance `image-to-video` | oui | non, elle invente une voix | oui |
| Seedance `reference-to-video` | non, une référence | oui | non |

D’où l’idée de séparer trois choses qu’un seul appel fait aujourd’hui : **l’animation** (partir de l’image),
**la voix** (celle du personnage, la même partout) et **les lèvres** (d’accord avec elle).

## Les quatre familles étudiées

Prix publiés par fal le 23 décembre 2026, pour un plan de 6 secondes, la voix comprise, sans l’image de départ.

| Famille | Étapes | Prix | Dessin | Voix | Risque principal |
| --- | --- | --- | --- | --- | --- |
| **A. Voix convertie** | Muse anime l’image et joue la phrase → la voix est isolée → son timbre devient celui du personnage, au même rythme | 0,54 $ | exact au départ, jamais retouché ensuite | timbre du personnage, jeu de Muse | un mot mal dit ou un accent, que la conversion garde |
| **B. Lèvres recalées** | le même clip → la vraie voix posée dessus → la bouche redessinée | 0,98 à 1,30 $ | la bouche, parfois le bas du visage, redessinés | exacte | un trait qui change autour de la bouche |
| **C. Image animée par la voix** | la vraie voix fait bouger l’image | 0,49 à 0,70 $ | exact au départ | exacte | un plan qui vit peu, une seule personne, peu de caméra |
| **D. Suite d’une image fixe** | un clip immobile de l’image, que Muse continue avec la voix en référence | 0,81 $ | dernière image du clip reçu | en référence | un début figé |
| Aujourd’hui | tout est référence | 0,49 $ | assemblé par le modèle | en référence | le personnage collé sur son décor |

**Hypothèse à vérifier : la famille A.** C’est la seule où l’image n’est touchée qu’une fois, où les lèvres
sont d’origine et où la voix finit par être celle du personnage, pour le prix d’aujourd’hui ou presque. Une voix
créée au studio passe par une conversion d’après son extrait (Chatterbox HD), une voix prête par son nom
(ElevenLabs). Quand Scribe entend autre chose que le script, le clip est refait, ou ses lèvres recalées (B).

Trois précautions valent pour toutes :

- **Un plan, une personne qui parle.** Le champ-contrechamp est la grammaire de l’animation dialoguée, et il
  évite le cas le plus fragile. Deux voix dans un plan restent possibles (essai 3).
- **Une phrase entendue hors champ ou de dos** n’a pas besoin de lèvres : plan muet et vraie voix, au montage.
- **La voix reste séparée jusqu’au montage** : la changer ou la redire ne redemande pas l’image, sauf si les
  lèvres se voient.

## Les essais avant de généraliser

`config/evals/dialogue.yaml` décrit les méthodes étape par étape ; `scripts/compare_dialogue.py` les joue sur la
même image, la même phrase et la même voix, à la main, avec un prix annoncé et un plafond. Ce que deux méthodes
partagent est payé une fois.

| Essai | Ce qu’il tranche | Prix |
| --- | --- | --- |
| 1. Une phrase, visage de trois quarts, huit méthodes | Quelles familles écarter | 4,36 $ |
| 2. Un profil en plan large, caméra qui bouge, quatre méthodes au plus | Ce qui tient quand la bouche est petite | 2,53 $ au plus |
| 3. Deux personnes dans un plan, deux méthodes | Deux voix dans un seul clip | 1,46 $ |
| 4. Un plan muet, trois méthodes | Image de départ seule, ou avec image de fin | 3,22 $ |

L’essai 1 passe d’abord ; les autres ne gardent que les méthodes qui en sortent. La page de résultats cache la
méthode de chaque clip, met tous les sons au même niveau, et demande cinq notes : même dessin que le décor,
dessin stable, lèvres, voix, vie du plan. À côté, ce qui se mesure : ressemblance de la première image, part du
texte bien dite, prix, temps.

**Essai 1, fait le 24 décembre 2026 : 4,36 $, les huit méthodes ont donné un clip, tous les mots sont justes.**
Avis du créateur, donné à l’aveugle : « le clip F est très bien ». F est la route des références, avec **l’image clé
pour seule image** et un extrait de la voix. La page l’appelait « Aujourd’hui », à tort : le studio y joint
d’autres images (le personnage sur fond neutre, le lieu). L’hypothèse qui en sort : pour un plan parlé, ce ne sont
pas l’image et la voix qu’il faut séparer, ce sont ces autres images qu’il ne faut pas envoyer. Reste à le vérifier
sur un cas difficile et à deux voix (essais 2 et 3) ; le détail de ses notes est attendu, rien n’est choisi avant.
Défaut vu dans F : le décor devient flou quand la caméra approche ; les demandes suivantes disent qu’il reste net.

En chemin : Sync 3 refuse un son joint à la
demande, il lui faut une adresse ; Kling met six minutes quand les autres en mettent moins d’une ; Muse a refusé une
fois (service indisponible) et répondu à la seconde demande. Dans un workflow, chaque étape doit donc être reprise
seule.

**Essais 2 et 3, faits le 24 décembre 2026 : 1,03 $ et 0,72 $.** L’essai 2 oppose la méthode de F à la voix convertie,
toujours à l’aveugle ; l’essai 3 est la méthode de F avec un extrait de chaque voix. Les trois clips disent le bon
texte ; dans l’essai 3, la transcription entend deux personnes, dans le bon ordre. Le jugement du créateur est attendu.

**Choix du créateur, le 24 décembre 2026 : la méthode de F.** Il a tranché à l’œil, sans donner les notes que la
règle ci-dessous demandait ; c’est sa décision qui compte. Aucune des familles A à D n’est donc construite.

## Un plan parlé, tel qu’il est filmé

| Ce qui part | Détail |
| --- | --- |
| L’image clé validée, et aucune autre | Muse `reference-to-video` ; la demande dit d’ouvrir exactement dessus. Un plan muet passe par `image-to-video`, qui part de l’image au pixel près |
| Un extrait de la voix de chaque personnage qui parle | Sa voix approuvée ; sinon sa réplique du storyboard, pour qu’il garde la même voix d’un clip à l’autre, et l’écran le dit |
| La dernière image du clip d’avant, quand il le continue | Comme avant |
| Ce qu’une personne ajoute après le dessin | Une image ajoutée part avec le clip, l’écran prévient qu’il peut s’éloigner du dessin. Une référence changée avant le dessin y est déjà : elle ne repart pas |

La demande ajoute : seul celui qui parle remue les lèvres, un seul plan sans coupe, le décor reste net, ni
musique ni texte à l’image.

**Ce que ces essais ne diront pas.** Un clip par méthode montre un défaut, il ne donne pas un taux d’échec :
c’est le premier épisode fait ainsi qui le dira, par les décisions prises sur ses prises (« Qualité »). Personne
ne mesure ici la ressemblance d’une voix : c’est l’oreille du créateur qui juge.

**Règle de choix, posée avant de voir les clips.** Une méthode remplace celle d’aujourd’hui si elle a au moins 4
sur 5 en dessin, en lèvres et en voix aux essais 1 et 2, et fait mieux qu’elle sur le dessin. À égalité, la moins
chère. Si aucune n’y arrive, les plans parlés gardent la méthode d’aujourd’hui avec l’image clé en premier, et on
cadre les dialogues pour que les lèvres se voient moins.

## Conséquences

- Un clip parlé reste un seul appel : ni étape de voix, ni étape de lèvres, le workflow ne change pas. Le banc
  d’essai reste, pour rejouer la comparaison quand un modèle change.
- **Un clip par plan coûte plus cher quand les plans sont courts.** Muse facture 4 secondes au moins : un plan de
  3 secondes en paie 4, le surplus est coupé au montage. Environ un tiers de plus pour un épisode fait de plans de
  3 secondes, rien pour des plans de 4 secondes ou plus. Le prix est annoncé avant chaque lancement.
- Les réparations suivent la même règle : une fin de clip refaite est dessinée d’après l’image clé, sans y revenir.
- Qui est dans le plan se change en refaisant son image dans le storyboard, plus en changeant une référence du clip.
- Une image clé qui n’a pas le format de l’épisode ne peut pas ouvrir le clip : celui-ci garde ses références.
- L’essai des références (M9-06) n’a plus rien à choisir sur ces clips : il ne reçoit plus de nouveaux cas.
- Dans la voix, Muse suit un extrait, il ne la copie pas : si elle dérive d’un clip à l’autre, la conversion de la
  famille A s’ajoute après, sans toucher à l’image.
- fal facture aussi la vidéo reçue quand Muse modifie ou continue un clip (ST-42).
- Le contrat des défauts (`ir/qc.py`) a un code de plus, `COMPOSITE_LOOK` : quelqu’un semble collé sur son décor.
  C’est ce que cette méthode doit faire disparaître, et ce que « Qualité » permettra de compter. La colonne est du
  texte : pas de migration, seuls les types de l’interface sont régénérés.
