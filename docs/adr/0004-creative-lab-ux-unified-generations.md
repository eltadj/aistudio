# 0004 — Creative Lab, expérience utilisateur et modèle de génération unifié

- Statut : accepté (validé par le fondateur le 2026-12-19, avec les choix par défaut de la section 22 du plan)
- Date : 2026-12-19
- Ticket : PLAN-R2 (révision du plan) ; mis en œuvre par M3-09, M3-10, L1-01, L1-02

## Contexte

Le plan initial décrit un studio orienté vers la production automatisée d'épisodes. La
console est une couche d'affichage et de revue : tables, diffs, file d'exceptions. Le fondateur
demande un vrai studio d'animation assisté par IA, avec deux espaces connectés :

- un **Creative Lab** d'expérimentation libre, indépendant des épisodes ;
- un **Production Studio** pour les épisodes.

Les deux espaces partagent personnages, assets, références, identifiants et versions.
L'interface est traitée comme une partie de l'architecture, pas comme une présentation.

### Analyse des écarts

État au commit `b9c82ab` (M0 à M3-03 terminés, CI verte).

| Domaine | Acquis réutilisable tel quel | Écart avec la demande |
| --- | --- | --- |
| Canon (World Ledger) | Événements, branches, change sets, lint, projections, fusion à la publication | Rien n'existe avant le canon : une entité naît directement canonique (`EntityCreated` crée la ligne `entities`). Pas d'état brouillon, pas de cycle Draft → Candidate → Approved → Canonical. |
| Assets | Stockage adressé par contenu, sonde, vignettes, déduplication | Pas de provenance : on ne sait pas quelle génération a produit un asset. Pas de galerie, pas de tags au niveau de l'exploration. |
| Capsules | `candidate → approved → retired`, ancres réservées à l'humain, rôles, angles | Une capsule exige une entité canonique. Pas de métadonnées structurées (expression, pose, éclairage) ni de tags proposés. Pas de versions de capsule : impossible de dire quelles références étaient officielles à l'épisode 12. |
| Embeddings | DINOv2, pgvector, `nearest_views`, centroïde des ancres | Rien à ajouter. À réutiliser pour le score de cohérence des sorties du Lab et pour « plus comme celle-ci ». |
| Fournisseurs | Contrat, registre, erreurs normalisées, fakes | Les méthodes `build_*` ne savent construire une requête qu'à partir d'une unité d'épisode (`GenerationUnitIR`). Le Lab n'a ni prompt libre, ni prompt éditable, ni paramètres de modèle exposés à l'interface. |
| Coûts | `BudgetGuard` (réservations concurrentes, plafond quotidien, tokens) | Pas d'enveloppe propre au Lab. Pas d'estimation exposée avant un lancement. Les dépenses hors épisode n'ont que le plafond global. |
| Prises | Table `takes` (requête exacte, hash, coût, sortie) | Une prise appartient forcément à une unité d'épisode. Une génération du Lab n'a aucun enregistrement : requête, coût et sorties seraient perdus, ou dupliqués dans un second système. |
| Agents | Showrunner et spécialistes de production | Aucun agent d'atelier : rien pour reformuler un prompt, structurer une description, proposer des tags ou comparer des images. Le chat n'arrive qu'en M5, lié à un épisode. |
| Modes | Trois portes humaines dans `EpisodeBuildWorkflow` | Pas de mode Director / Copilot / Autopilot. On ne peut pas interrompre un workflow, modifier une consigne en cours ou remplacer une référence. |
| Références | Planificateur à règles prévu en M4 | Pas de mentions `@Entité` liées à un identifiant. On ne peut pas ajouter, retirer ou remplacer une référence à la main avant une génération. |
| Interface | Proxy authentifié, TanStack Query, pages de canon en lecture (M2-05) | C'est une console d'administration : tableau d'entités, aucune création depuis l'interface, aucun upload. Il manque aussi la génération, la galerie, la visionneuse, la comparaison, la sélection de zone, les mentions, le mode, le coût estimé et le suivi des jobs. Créer une entité exige l'API ou un script. |

Conclusion : le socle backend est juste et réutilisable. Il manque une couche « avant le canon »
(brouillons, explorations, générations libres) et une interface de création. Quatre contrats
sont touchés : le DDL, l'IR, l'interface fournisseur et le catalogue d'événements.

## Décision

**D1. Un seul modèle de données pour les deux espaces.**
- Le Lab et la production partagent `universes`, `entities`, `assets`, `capsule_items`,
  `generations` et `cost_ledger`.
- Aucun stockage, aucune table d'images ni aucun journal propre au Lab.

**D2. Brouillons dans `entities`, canon dans le ledger.**
- `entities` reçoit une colonne `lifecycle` : `draft | candidate | approved | canonical | archived`.
- Une entité garde le même UUID du premier croquis au canon : les mentions restent valides.
- Une entité `draft` ou `candidate` n'est pas du canon. Ni les projections, ni le lint, ni les
  outils du showrunner, ni le planificateur de production ne la voient.
- Le profil de travail d'un brouillon (description structurée, noyau et surface proposés,
  tags) est versionné dans `entity_profiles`, en ajout seulement.
- À l'entrée au canon, ce profil devient des événements (`EntityCreated`,
  `SurfaceAttributeSet`, `OutfitChanged`).
- Seuls `ChangeSetService.apply()` et `BranchService.publish()` écrivent le canon et font
  passer une entité à `approved` ou `canonical`.

**D3. Cycle de vie commun.**

| État | Entité | Référence (image, vidéo, voix) |
| --- | --- | --- |
| Draft | Existe dans le Lab, éditable librement | Sortie de génération dans la galerie (`generation_outputs`) |
| Candidate | Change set d'entrée au canon proposé, rapport de validation visible | `capsule_items.status = candidate` |
| Approved | Change set appliqué sur une branche d'épisode, en attente de publication | `capsule_items.status = approved` (validée une à une par un humain) |
| Canonical | Événements sur `main` | Item présent dans la version de capsule canonique courante |

- Un change set rejeté ramène l'entité à `draft`.
- Les anciennes versions restent accessibles : les assets sont immuables et les items ne sont
  jamais supprimés, seulement retirés.
- Les épisodes publiés gardent leurs références d'origine. La requête exacte et les SHA-256
  sont stockés dans `generations.request`, et chaque épisode est lié à la version de capsule
  qu'il a utilisée.

**D4. Versions de capsule dans le canon.**
- Nouvel événement `CapsuleVersionPublished {entity_id, version, manifest_sha256}`.
- Le manifeste (`CapsuleManifest`) est un asset JSON adressé par son contenu. Il liste les items
  approuvés par rôle, les ancres, la voix et le modèle d'embedding.
- `EntityState` gagne `capsule_version`. Le planificateur de références lit la capsule en
  vigueur au `story_pos` du plan. Exemple : une nouvelle tenue canonique à partir de
  l'épisode 20 ne change rien aux épisodes 1 à 19.

**D5. Table universelle des générations.**
- `generations` : un appel payant ou factice à un fournisseur. Elle porte la requête exacte et
  son hash, le job, l'état, le coût estimé et réel, l'erreur, le lignage (parent, sortie source,
  zone, consigne), le mode et l'auteur.
- `generation_outputs` : les N sorties d'une génération, avec leur état (`new | kept |
  rejected`), leurs tags et leurs scores.
- `takes` devient la vue de production d'une génération. Elle garde l'unité, l'opérateur, la
  profondeur de réparation, la machine à états et la confiance, et reçoit `generation_id`. Les
  colonnes de job passent dans `generations`.
- La table `takes` est vide aujourd'hui : aucune migration de données.
- Une génération du Lab peut ainsi devenir une prise d'épisode (« adopter », avec QC) sans
  copie.

**D6. `GenerationSpec`, seule entrée des adaptateurs.**
- Nouveau modèle IR figé : opérateur, type de média, texte final du prompt, références
  (asset, rôle, entité, source `auto | manual | pinned`, portée `approved | temporary`),
  paramètres, média source, zone, nombre de sorties.
- Le compilateur (production) et le compositeur du Lab produisent tous deux une
  `GenerationSpec`. L'adaptateur traduit une spec en `ProviderRequest`.
- Le prompt exact est donc visible partout et modifiable dans le Lab.
- Les prompts saisis sont des `PromptDoc` : segments de texte, mentions (`EntityRef` + libellé)
  et emplacements de référence. Le rendu remplace chaque mention par les balises `@ImageN` des
  références retenues.

**D7. Métadonnées et tags distincts.**
- `capsule_items` reçoit `attrs` (métadonnées structurées validées par `ReferenceAttrs` :
  expression, pose, cadrage, éclairage) en plus des colonnes typées existantes (angle, tenue).
- Elle reçoit aussi `suggested_tags` (propositions de Claude, non validées), `source_output_id`
  (provenance) et `scores`.
- Les `tags` restent des libellés libres de recherche.
- L'interface distingue visuellement :
  - tags descriptifs ;
  - métadonnées structurées ;
  - mentions d'entités ;
  - références approuvées ;
  - références temporaires (propres à une génération ou épinglées sur une exploration) ;
  - images candidates.

**D8. Budget du Lab et coût estimé.**
- `BudgetGuard` accepte une portée `lab` avec son plafond quotidien (`config/budgets.yaml`), en
  plus du plafond global.
- Il expose `estimate()`, calculé avec les tarifs de `capabilities.yaml`.
- `cost_ledger` reçoit `generation_id` et `scope` (`episode | lab | system`).
- Chaque action payante affiche son coût estimé avant lancement. Au-delà d'un seuil configuré,
  une confirmation explicite est demandée (`confirm_usd` côté API).

**D9. Modes Director, Copilot et Autopilot.**
- Le mode est une donnée : `explorations.mode` et `episodes.mode`, avec une valeur par défaut
  dans la configuration. Il est transmis aux agents (prompt système) et aux workflows (entrée et
  signal `set_mode`).
- Les lancements payants ne sont jamais automatiques hors Autopilot. En Autopilot, ils restent
  bornés par une enveloppe de budget et d'étapes.
- L'entrée au canon et le marquage d'une ancre restent humains dans tous les modes (P3).
- Tout workflow accepte les signaux `pause`, `resume`, `cancel`, `amend` (nouvelle consigne)
  et `replace_reference`.

**D10. Panneau Claude unique et précoce.**
- Le chat contextuel (`POST /chat` en SSE, sélection jointe) passe de M5 au vertical slice L1.
- L'agent change selon l'espace : directeur artistique dans le Lab, showrunner en production.
- Les actions « Claude » ponctuelles (structurer une description, améliorer un prompt, proposer
  des tags) sont des appels `POST /assist/*`. Comme le chat, ils sont appelés depuis l'API et
  passent par `BudgetGuard`.

**D11. Ordre des jalons.**
- Nouvel ordre : M3 (suite) → U1 (socle UX) → L1 (vertical slice) → L2 (Lab complet) → M4 → M5
  → M8 → M6 → M7 → M9.
- La création de la distribution, des lieux et des voix précède logiquement la production d'un
  épisode. Le planificateur de M4 a besoin de capsules remplies, que le Lab produit.

**D12. Direction artistique.**
- La direction artistique officielle reste dans `universes.style` (guide, palette, ancres de
  style).
- Seul un humain la modifie, depuis le Lab (exploration de type `style`).

## Conséquences

### Impact sur le code déjà développé

| Commit / module | Changement | Ampleur |
| --- | --- | --- |
| M1-02/M1-04 `ledger/store.py`, `changesets.py` | `EntityCreated` sur l'id d'un brouillon existant le promeut au lieu d'insérer. Transitions de `lifecycle` à la proposition, au rejet, à l'application et à la publication. | Moyenne, localisée dans `_register_entity` et l'application |
| M1-02 `ledger/events.py`, M1-03 `projections.py` | Événement `CapsuleVersionPublished`, réducteur, champ `EntityState.capsule_version` | Faible : ajout prévu par la section 8 |
| M1-07 `routers/entities.py`, `universes.py` | Filtre `lifecycle` (par défaut tout, avec le badge) ; `state` et `history` refusés pour un brouillon (`409 entity_is_draft`) ; création de brouillon et entrée au canon | Moyenne |
| M1-05 lint, futurs outils du showrunner | Ne lisent que les entités canoniques ou approuvées sur la branche | Faible |
| M2-03 `assets/capsules.py` | Édition des tags et `attrs`, promotion depuis une sortie, provenance ; règles d'ancre inchangées | Faible |
| M2-04 `assets/index.py` | Score de cohérence d'une sortie face aux ancres (réutilise le centroïde) | Faible |
| M2-05 web | Composants de canon réutilisés dans les onglets de la fiche d'entité. `EntityTable` remplacé par la grille de la bibliothèque. `/u/[u]/canon/*` redirige vers `/u/[u]/library/*`. Le test e2e garde ses assertions (ép. 11 / ép. 12). | Moyenne |
| M3-01 `providers/base.py`, `registry.py`, `capabilities.yaml` | Protocoles construits depuis `GenerationSpec`. Schéma `params` par modèle pour le sélecteur. Drapeaux `supports.mask_edit` et `supports.variations`. Entrées de conception de voix. | Moyenne |
| M3-02 `providers/budget.py` + migration | Portée `lab`, `estimate()`, colonnes `generation_id` et `scope` | Moyenne |
| M3-03 `providers/fake.py` | Construction depuis la spec. N sorties d'image. Couleur dérivée des références pour vérifier visuellement la chaîne ; voir la stratégie de tests, section 19. | Faible |
| M3-04 (non commité) | `build_generate/edit/continue` deviennent `build(spec)`. Le rendu Jinja reste dans `compiler/dialects` mais produit le texte de la spec. `normalize_video`, sondage et téléchargement inchangés. | Environ 20 % du travail en cours |
| DDL `takes` | Colonnes de job déplacées dans `generations` ; table vide, aucune donnée | Faible maintenant, forte si on attendait M5 |
| `CLAUDE.md` | La règle 7 vise `generations.request`. Ajout des règles d'interface (toute action principale depuis l'UI) et de vérification des médias. | Faible |

### Ce qui ne change pas

- Le ledger reste la seule source du canon.
- Les règles de lint, les branches et la fusion restent les mêmes.
- Le stockage adressé par contenu, les embeddings et les règles d'ancre sont inchangés.
- Les règles dures de `CLAUDE.md` 1 à 6 et 8 à 10 restent en vigueur.
- Aucun appel payant n'est ajouté dans les tests.

### Risques

- **Volume d'interface.** Les jalons U1, L1 et L2 représentent environ 5,5 semaines. Le premier
  épisode de bout en bout glisse de la semaine 10 à la semaine 15 environ. En échange, il est
  produit avec une distribution créée dans l'outil.
- **Brouillons abandonnés.** Ils encombrent les slugs. Mitigation : slug provisoire
  `draft-<court>`, archivage, et unicité vérifiée seulement entre entités non archivées.
- **Tests visuels instables.** Mitigation : fakes déterministes, horloge figée, animations
  coupées, polices embarquées, seuils de comparaison configurés.

## Alternatives écartées

- **Base séparée pour le Lab, synchronisée vers le canon.** Elle aurait créé un second système
  de vérité, des copies d'assets et des identifiants différents.
- **Brouillons comme événements sur une branche `lab`.** Toute expérience aurait pollué le
  ledger, et les conflits de fusion auraient bloqué l'expérimentation libre.
- **Garder `takes` et ajouter une table `lab_generations`.** Cela aurait doublé le code de
  requête exacte, de coût et de stockage, et rendu impossible l'adoption d'une génération du Lab
  comme prise.
- **Prompt du Lab passé comme une fausse unité d'épisode.** Le prompt aurait été enveloppé de
  « Shot 1, 0-6s » et l'utilisateur n'aurait pas contrôlé le texte envoyé.
