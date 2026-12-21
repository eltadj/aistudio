# Audit du retour du créateur, 21 décembre 2026 (ST-06)

Le créateur a fait ses premiers tests du studio en ligne avec les vraies API (Claude, Fal) et
envoyé un retour en douze points. Ce document donne, pour chaque point, le constat, la cause
trouvée dans le code ou dans la documentation du fournisseur, et le ticket qui le corrige
(jalon ST, [`plan.md`](../plan.md) section 20). « Vérifiée » veut dire que la cause est
lisible dans le code ou confirmée par la documentation officielle ; « probable » veut dire
qu'elle reste à confirmer sur les données réelles.

Sources consultées le 21 décembre 2026 : la documentation de fal pour chaque endpoint
utilisé (`https://fal.ai/models/<endpoint>/llms.txt` et le schéma OpenAPI de la file
d'attente), versionnée dans `packages/core/studio_core/providers/schemas/fal/` ; la
documentation des Platform APIs de fal (tarifs, estimation, événements de facturation).

## Priorités

1. **Des générations justes et des coûts vrais** (ST-10 à ST-13) : tant qu'une requête part
   avec de mauvais champs ou qu'un coût est faux, chaque test réel coûte de l'argent pour
   rien.
2. **Des références fiables et réutilisables** (ST-14 à ST-17) : les planches, les capsules
   et la mesure d'identité sont la base de la cohérence d'une série.
3. **Une expérience de studio** (ST-18 à ST-23) : visionneuse, références, lieux, refonte de
   l'espace de travail, Copilot contextuel, parcours complets testés dans un navigateur.

## 1. Facturation (ST-12)

**Constat.** Le studio compte 0,04 $ par image Muse Image 2 et 0,16 $ par seconde de Muse
Video 2. Fal affiche 0,01 $ par image et 0,08 $ par seconde.

**Cause vérifiée.** Les prix sont des valeurs fixes de `config/capabilities.yaml`, posées
avant tout tarif officiel (`cost_usd_per_image: 0.04 # à calibrer`,
`cost_usd_per_s: 0.16 # to confirm`). Ces prix sont aussi ceux de l'entrée Meta, que l'entrée
fal hérite (`extends`). Le règlement d'une génération enregistre ensuite l'estimation comme
coût réel : aucun montant ne vient du fournisseur.

**Ce que fal permet.**
- `GET https://api.fal.ai/v1/models/pricing?endpoint_id=…` donne le prix unitaire.
- `POST https://api.fal.ai/v1/models/pricing/estimate` chiffre une requête exacte : prix
  public ou prix du compte, avec un indice de confiance (`exact`, `approximate`,
  `unavailable`).
- `GET https://api.fal.ai/v1/models/billing-events` donne, par `request_id`, les unités
  facturées, le prix, la remise et le total.
- Nano Banana 3 renvoie son coût dans la réponse (`usage.cost`).

**Correction.** Les tarifs passent par fournisseur, modèle et endpoint, avec leurs unités et
leurs promotions datées. L'estimation vient de fal quand une clé est présente. Le registre
distingue le coût estimé, le coût réservé et le coût facturé. Une réconciliation rattache le
coût facturé à chaque génération. Les erreurs passées sont corrigées par des écritures
d'ajustement, sans réécrire le registre. La page Coûts donne les totaux par génération,
entité, épisode et projet.

## 2. Nano Banana 3 (ST-13)

**Constat.** La qualité de Muse Image 2 ne convient pas au créateur.

**Schéma réel** (`google/nano-banana-3`, `google/nano-banana-3/edit`) :
- entrée : `prompt` (requis), `num_images` (1 à 4), `aspect_ratio` (auto, 21:9 … 1:8),
  `resolution` (1K, 2K, 4K, 8K), `output_format`, `seed`, `safety_tolerance`,
  `thinking_level`, `limit_generations`, `background` ;
- en retouche s'ajoutent `image_urls` (les références) et `mask_url` ;
- sortie : `images[]`, `description` et `usage` (jetons et `cost`).

**Tarif.** Il est calculé sur les jetons : 1,764 $ par million de jetons d'entrée, texte ou
image ; 8,823 $ par million de jetons de sortie texte et de raisonnement ; 35,294 $ par
million de jetons de sortie image. La résolution change fortement le coût.

**Correction.** Un adaptateur Nano Banana 3, qui devient le modèle d'image par défaut ;
Muse Image 2 reste disponible. Le modèle et la résolution se choisissent dans tous les
parcours, avec l'estimation affichée avant de lancer.

## 3. Vidéo dans l'espace Concepts (ST-10, ST-11, ST-16)

**Constat.** Le Lab affiche :

```
fal.muse-video-2: GET …/requests/… -> 422: Value error, At least one reference image or audio clip is required
```

**Causes vérifiées.**
1. Mauvais noms de champs. L'adaptateur envoie les références dans `image_urls` et
   `audio_urls` ; l'endpoint `reference-to-video` attend `reference_image_urls` et
   `reference_audio_urls`. Fal ignore les champs inconnus : la requête arrive sans aucune
   référence et la validation du fournisseur échoue. Les références choisies dans l'interface
   ne sont donc jamais parvenues au modèle.
2. Pas de routage. Une génération vidéo passe toujours par `reference-to-video`, même sans
   référence. Fal propose :
   - `text-to-video`, le texte seul ;
   - `image-to-video`, avec `image_url` comme première image ;
   - `reference-to-video`, avec jusqu'à 20 images et 5 audios ;
   - `video-to-video`, avec `video_urls` (1 à 5) ;
   - `continue-video`, avec `video_url`.
3. Pour `video-to-video`, la vidéo source doit aller dans `video_urls`, pas dans
   `video_url`.
4. Muse Image 2 sur fal reçoit `image_size` en largeur et hauteur. Le schéma l'accepte, mais
   le modèle fixe lui-même sa résolution : c'est le ratio (`aspect_ratio`) qui compte.
5. L'erreur du fournisseur est montrée telle quelle, sans explication ni correction proposée.

**Correction.** Un routage par opération et par références, et un test de contrat qui valide
chaque requête construite contre le schéma OpenAPI versionné de son endpoint. Une validation
avant l'envoi avec un message en français. Une action « Animer cette image ». Un panneau des
références qui partiront avec la prochaine génération.

## 4. Planches de personnages (ST-14)

**Constat.** Chacune des six cases de vues contient les six angles, et chacune des six
cases d'expressions contient les six expressions.

**Cause vérifiée : à la génération, pas au découpage.**
- `CharacterSheetService.spec` fait une seule génération par jeu, avec
  `n_outputs = 6` et un prompt qui décrit les six cases : « character turnaround … 6
  separate images, one per item, in this order: 1. front view; 2. … ».
- Le fournisseur produit six échantillons indépendants du même prompt. Chacun dessine donc
  une planche complète de six angles.
- La sortie i est ensuite associée à la case i, et son tag et son angle sont connus « par
  construction ».
- Rien ne découpe les images, et rien ne vérifie qu'une image ne montre qu'un personnage
  dans une seule vue.

**Correction.**
- Une génération par case, avec un prompt qui ne décrit qu'une vue ou une expression et
  interdit la grille.
- Régénération d'une seule case, remplacement d'une image, conservation des cases déjà
  approuvées.
- Détection des doublons (empreinte perceptuelle) et des compositions suspectes.
- Les planches existantes sont signalées. Leur découpage n'est proposé que s'il est fiable,
  et il n'est gardé qu'après validation d'une personne.

## 5. Visionneuse (ST-18)

**Constat.** On ne peut pas consulter les images en grand.

**Cause vérifiée.** Il existe une visionneuse (`components/media/viewer.tsx`), mais seule la
galerie d'une exploration du Lab l'ouvre. Les planches, les références, la capsule, les
concepts et les comparaisons montrent des vignettes qui ne s'agrandissent pas. La visionneuse
n'a ni zoom, ni plein écran, ni actions de référence.

**Correction.** Une visionneuse unique, ouverte d'un clic sur n'importe quel média du studio,
avec zoom, plein écran, clavier, comparaison, téléchargement et actions (garder, rejeter,
ajouter aux références, variation, régénérer, animer).

## 6. Mesure d'identité (ST-17)

**Constat.** « Mesurer l'identité » ne fonctionne pas correctement.

**Cause vérifiée.** La mesure est une similarité cosinus entre l'empreinte d'une image et
celle des ancres. L'empreinte est calculée par un service GPU (Modal) que le déploiement n'a
pas. Sans ce service, la capsule affiche une phrase technique (« Aucun modèle d'empreinte
n'est configuré ») et rien d'autre. Elle ne dit ni ce qui serait mesuré, ni avec quelles
images, et ne propose aucune comparaison visuelle. Même avec le service, un nombre seul ne
dit pas ce qui diffère (visage, coiffure, vêtements, style).

**Correction.**
- Le panneau expose les images comparées, ce qui est mesuré et ses limites.
- Pas de score sans service de mesure.
- Une comparaison côte à côte avec les références officielles.
- Une analyse par Claude, estimée avant lancement, qui décrit les différences aspect par
  aspect, sans score de confiance inventé.

## 7. Persistance des capsules et des références (ST-15)

**Constat.** Des planches validées ne se retrouvent pas dans la capsule d'identité.

**Causes.**
- *Vérifiée.* Le parcours compte quatre gestes distincts : garder une sortie, la « proposer »
  comme référence (étape 10), approuver la référence une par une, puis vérifier la capsule
  (étape 12). Approuver une image dans la planche ne la met pas dans la capsule : seule une
  référence approuvée y entre.
- *Vérifiée.* La liste de contrôle ne compte une référence que si son angle ou son expression
  correspond à une case. Une référence approuvée sans ces métadonnées n'apparaît dans aucune
  ligne.
- *Probable.* Les images à planche complète (point 4) ont été approuvées sur des cases dont
  elles ne sont pas la vue, ce qui a brouillé la couverture.

**Correction.**
- Approuver une case de planche en fait directement une référence approuvée de la capsule.
- La capsule montre toutes ses références approuvées, même hors liste de contrôle.
- Un test de persistance après rechargement, nouvelle connexion et redéploiement.

## 8. Validation des références (ST-19)

**Constat.** Le parcours n'est pas intuitif.

**Cause vérifiée.** Quatre états (gardée, candidate, approuvée, au canon) sont exposés sous
des boutons de vocabulaire technique, sur des écrans différents.

**Correction.**
- Un geste « Ajouter aux références » depuis n'importe quelle image : entité, rôle, puis
  approuver.
- Les références actives et celles de la prochaine génération sont visibles.
- Glisser-déposer d'une référence dans le prompt, et mention `@`.

## 9. Lieux (ST-20)

**Constat.** Quatre concepts de lieux presque identiques, et aucune suite après « Garder ».

**Causes vérifiées.**
- Les concepts sont N sorties d'un même prompt : le modèle varie peu.
- La configuration n'a ni planche ni liste de contrôle de capsule pour les lieux
  (`config/lab_presets.yaml` et `config/capsules.yaml` ne connaissent que `character`). Le
  parcours guidé n'a donc aucune étape après le choix d'un concept : le parcours est
  incomplet, pas seulement mal présenté.

**Correction.**
- Une exploration divergente : Claude propose des directions distinctes, avec une génération
  par direction.
- Un parcours de construction du lieu : concept validé, caractéristiques permanentes,
  perspectives, éléments fixes, références, capsule, canon, puis utilisation dans une scène.

## 10 et 11. Expérience et parcours (ST-21, ST-22, ST-23)

**Constat.** L'interface ressemble à un outil de débogage. Les actions sont difficiles à
trouver et les parcours ne disent pas la prochaine étape.

**Causes vérifiées.**
- Les écrans montrent des identifiants, des sha256 et des statuts internes au premier plan.
- Les médias sont petits.
- Le parcours du personnage compte 14 étapes nommées par leur fonction technique.
- Claude ne connaît pas l'image sélectionnée.

**Correction.**
- Un audit heuristique et des maquettes, puis la refonte de l'espace de travail : Creative
  Lab, World Engine, Production, Bibliothèque, Copilot.
- Un Copilot qui reçoit la sélection.
- Des parcours complets testés dans Playwright, avec les captures relues.

## 12. Méthode

- Chaque ticket a ses critères d'acceptation dans le plan. Les tests utilisent des
  fournisseurs factices.
- Aucun appel payant n'est lancé sans l'accord du créateur.
- Les données existantes (références, générations, registre des coûts) sont conservées :
  les corrections ajoutent, elles n'effacent pas.
