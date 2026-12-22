# Revue des parcours en conditions de production, 22 décembre 2026 (ST-05)

La première soirée du créateur sur le studio en ligne (tests T0 et T1 du rapport de passation
du déploiement), jouée de bout en bout avant de la lui proposer, sans appel payant.

## Comment

| Élément | En ligne | Dans la répétition |
| --- | --- | --- |
| Console | `next build` sur Vercel, `STUDIO_ENV=prod` | `next build` et `next start`, `STUDIO_ENV=prod` |
| API et worker | Deux processus, `STUDIO_ENV=prod` | Les mêmes, lancés par `scripts/e2e_prod.py` |
| Claude et fal | Adaptateurs réels | Les mêmes adaptateurs et les mêmes requêtes ; seul le transport HTTP répond depuis des enregistrements (`scripts/recorded_providers.py`) |
| Voix et mesure d'identité | Absentes (ni ElevenLabs, ni Modal) | Absentes |
| Base | Neon | Une base neuve : le studio est vide au départ |
| Médias | R2 | MinIO ; les requêtes du navigateur sont comparées à la règle CORS de R2 |

Le faux fal est exigeant : il refuse une requête hors du schéma publié, télécharge lui-même
chaque image de référence, répond une fois « occupé » (503) à la première vidéo, et refuse un
contenu signalé. Il tient aussi sa propre facturation, que le studio vient rapprocher.

Commande : `pnpm --filter web e2e:prod` (environ 1 min 30 s après la compilation), aussi dans
la CI.

## Ce qui est vérifié à chaque version

- **T0.** Connexion par Google seulement (la connexion de développement est refusée même si
  elle est activée par erreur), aucun outil de développement ni modèle de test, un studio vide
  mène à la création d'un univers, l'image de style est envoyée, affichée et retrouvée après
  rechargement, le budget du jour est visible.
- **T1.** Idée, fiche par Claude, 2 concepts, 12 images de planche une par une, étape voix sans
  service de voix, carte d'identité sans score inventé, canon, vidéo de 6 s du personnage malgré
  un premier refus de fal, deuxième scène avec le même personnage, animation de cette image.
  Chaque image et chaque vidéo à l'écran est comparée à la requête qui l'a produite.
- **Coûts.** Chaque dépense compte une fois, nouvelle tentative comprise ; le budget affiché
  correspond au registre, Claude inclus ; le rapprochement retrouve chaque appel chez fal sans
  rien corriger.
- Aucune erreur de script et aucune requête refusée pendant toute la soirée.

## Défauts trouvés

Tous corrigés dans ST-24, sauf mention contraire.

| # | Défaut | Effet pour le créateur | Correction |
| --- | --- | --- | --- |
| 1 | La couverture d'une exploration prenait la dernière sortie, même une vidéo ou un son | Image cassée sur l'accueil après la première vidéo | Une image gardée, sinon la dernière ; pour une vidéo, son affiche |
| 2 | Le refus de contenu de fal s'affichait en anglais brut | On ne sait ni pourquoi ni quoi faire | Phrase en français et conseil, détail technique replié ; de même pour les images illisibles, trop petites, et toute réponse inconnue |
| 3 | Sans service de voix, l'étape Voix proposait un bouton qui ne pouvait pas fonctionner | Parcours apparemment bloqué | L'étape dit que la voix viendra plus tard ; le bouton principal mène au canon |
| 4 | Les dépenses de Claude étaient dans le registre mais pas sur la page Coûts | Le total ne correspondait pas au budget du jour | Une tuile « Claude », en plus des générations |
| 5 | La page Coûts parlait de fichiers de configuration et d'identifiants internes | Page illisible | Noms des modèles, phrases sans fichier |
| 6 | Les nombres de jetons étaient masqués dans les journaux | Un coût ne pouvait pas être vérifié après coup | Seules les valeurs secrètes sont masquées |
| 7 | La barre disait « Aucune image pour l'instant » pendant la génération | On relance, donc on paie deux fois | « 2 images en cours » |
| 8 | Une génération échouée gardait son estimation en jaune | Elle semblait payée | « Rien de réglé » |
| 9 | « Ancre » et « référence officielle » pour la même chose | Deux mots à apprendre | « Référence officielle » partout |
| 10 | « ≈ 0,00 $ » pour la vérification sans service d'empreinte | Faux prix | « Gratuit » |
| 11 | Les images de style importées à la création n'apparaissaient plus nulle part | Elles semblaient perdues | Affichées dans World Engine, Direction artistique |
| 12 | Un plafond atteint renvoyait vers la page Coûts, qui ne permet pas de le changer | Impasse | Le message dit quand le budget repart et où il se règle |
| 13 | « Proposition sur main », « Univers courant » sans univers, page de connexion hors charte | Mots internes | Textes et couleurs repris |

## Limites de la répétition

- La fenêtre de connexion de Google n'est pas jouée : la session est créée directement.
- Les images sont des aplats de couleur : la répétition prouve que la bonne image arrive au bon
  endroit, pas que les modèles dessinent bien. C'est l'objet de la session de test réelle (ST-90).
- Les images de style sont conservées et affichées, mais elles ne sont pas envoyées aux modèles :
  c'est le texte de la direction artistique qui guide Claude.
- Une notification peut couvrir quelques secondes le bouton « Envoyer » du panneau Claude ;
  gêne mineure, à revoir avec le créateur.
