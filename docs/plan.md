# AI Animation Studio : plan d’exécution du développement

Dec 18, 2026 · @Hello

Ce document est la spécification d’implémentation du studio décrit dans « AI animation studio: system design ». Il est écrit pour qu’un agent de code (Claude Code ou équivalent) puisse construire le MVP ticket par ticket.

> **Révision 2 (19 décembre 2026) : Creative Lab et expérience utilisateur.** Le studio a deux espaces connectés : un Creative Lab d’expérimentation libre et un Production Studio pour les épisodes. Ils partagent un même World Engine : canon, entités, assets, capsules, générations.
>
> - L’interface est une partie de l’architecture, au même titre que le ledger.
> - Analyse des écarts, décisions et impact sur le code déjà écrit : [ADR 0004](adr/0004-creative-lab-ux-unified-generations.md).
> - Sections modifiées : 1, 2, 3, 6, 7, 8, 9, 10, 11, 12, 14, 16, 17 (réécrite), 19, 20 (jalons réordonnés), 21, 22.
> - Maquettes visuelles : [`docs/ux/wireframes.html`](ux/wireframes.html).
> - Les tickets M0 à M3-03 sont faits et restent valides.

## 1. Mode d’emploi pour l’agent de code

Lis ce document dans l’ordre pour comprendre le produit, puis exécute les tickets de la section 20 dans l’ordre du graphe des jalons. Chaque ticket est petit, testable et indépendant du réseau payant.

1. **Lis les sections 2 et 3 avant d’écrire du code.** Elles fixent l’intention et le vocabulaire ; les noms de classes, tables et fonctions en découlent.
2. **Un ticket = une branche = une pull request.** Ne mélange pas deux tickets. Le message de commit commence par l’identifiant du ticket (`M3-04: ...`).
3. **Un ticket est terminé quand ses critères d’acceptation sont vérifiés par des tests qui passent en CI.** Pas de critère sans test, sauf ceux marqués « vérification manuelle ».
4. **Aucun appel payant dans les tests.** Utilise `FakeVideoBackend`, `FakeImageBackend`, `FakeLLM` et des réponses enregistrées (cassettes). Les appels réels ne passent que par `scripts/smoke_*.py`, lancés à la main.
5. **Les schémas IR (section 9), le DDL (section 7) et l’interface fournisseur (section 10) sont des contrats.** Pour les modifier, écris d’abord une ADR courte dans `docs/adr/NNNN-titre.md`, puis modifie code, migration et types générés dans la même PR.
6. **En cas d’ambiguïté,** choisis l’option la plus simple compatible avec les principes de la section 2, note-la en une ligne dans `docs/decisions.md`, et continue. Ne bloque pas.
7. **Les valeurs marquées « à calibrer »** (seuils, budgets, nombres de prises) sont des points de départ. Mets-les dans la configuration, jamais en dur.
8. **Identifiants en anglais, documentation en français ou en anglais.** Le code, les tables, les colonnes et les événements sont en anglais.
9. **Tiens `CLAUDE.md` à jour** (section 21) quand une convention change.
10. **L’interface fait partie du produit.** Toute action principale doit pouvoir se faire depuis l’interface, sans script Python, sans SQL et sans appel d’API à la main. Un ticket backend qui crée une action utilisateur n’est terminé que lorsque son écran existe ou qu’un ticket d’interface nommé le suit dans le même jalon. Les objets créatifs (personnages, images, vidéos, voix) s’affichent visuellement : jamais un tableau de JSON.

## 2. L’idée : ce que l’on construit et pourquoi

On construit un studio d’animation natif IA : une application unique où un créateur seul produit en continu des séries animées originales de 30 à 60 secondes pour TikTok, Instagram Reels et YouTube Shorts, avec des personnages, des lieux et une histoire qui restent cohérents sur des centaines d’épisodes.

### Le problème

Les générateurs vidéo actuels (Muse Video 2, Seedance 2.5, Veo…) produisent d’excellents clips isolés. Mais ils n’ont **aucune mémoire** : chaque appel repart de zéro, le visage d’un personnage dérive, une pièce se réorganise d’un plan à l’autre, un accessoire change de main. Produire une *série* exige de l’état (le canon), de la sélection (quelles références envoyer), de la vérification (le résultat est-il juste ?) et de la réparation. C’est ce que ce logiciel apporte.

### La solution en une phrase

**Une série est traitée comme du code** : le canon est une base de données versionnée, chaque épisode est une *compilation* de ce canon vers des requêtes de génération, les générateurs sont des back ends interchangeables, et la continuité est une suite de tests qui s’exécute sur chaque prise.

### Deux espaces, un monde

Le studio n’est pas une chaîne de production à sens unique : c’est un atelier où l’on crée, essaie, compare et décide, avec Claude à côté. Il a deux espaces de travail connectés à un même moteur de monde.

| Espace | Ce qu’on y fait | Ce qu’il ne fait jamais |
| --- | --- | --- |
| **Creative Lab** | Créer des personnages, accessoires, lieux, tenues et voix à partir d’un prompt ou d’images importées. Faire reformuler un prompt par Claude. Générer plusieurs concepts, comparer, garder, rejeter, modifier une zone, régénérer. Produire planches, vues, expressions, poses et références de mouvement. Tester des scènes à plusieurs personnages, des vidéos et des directions artistiques. Choisir le modèle et ses paramètres. Voir l’historique, le coût, le prompt et les références de chaque résultat. Fonctionne seul, sans épisode. | Modifier le canon automatiquement. Une expérience reste un brouillon tant qu’un humain ne l’a pas fait entrer au canon. |
| **Production Studio** | Épisodes : intention, script, scènes, plans, storyboard, génération vidéo, prises, corrections, montage, export. | Inventer une identité hors du canon : il lit les capsules canoniques au bon instant de l’histoire. |
| **World Engine** (socle commun) | Univers, entités et leurs identifiants, World Ledger, capsules d’identité versionnées, assets, générations, coûts. | Mélanger brouillon et canon : un brouillon n’est visible que dans le Lab et la bibliothèque, avec son badge. |

Un même personnage (`@Mira`) a le même identifiant du premier croquis du Lab jusqu’au dernier épisode publié. Une image du Lab peut devenir une référence officielle ; un plan d’épisode peut s’ouvrir dans le Lab pour y être expérimenté sans toucher l’épisode.

### Ce que vit l’utilisateur

1. **Il crée sa distribution dans le Lab.** « Nouveau personnage » : il décrit Arthur ou importe des croquis ; Claude structure la description ; le studio génère quatre concepts ; il compare, choisit, fait générer vues et expressions, ajuste les tags, valide les références une à une, choisit une voix. Il fait entrer Arthur au canon (section 17.7).
2. **Il expérimente librement.** « @Arthur et @Mira au comptoir de la laverie, la nuit » : le Reference Planner propose les références, il en retire une, en ajoute une, voit le coût estimé, génère des images puis une vidéo test. Rien de tout cela ne change le canon.
3. **Il lance un épisode.** Il écrit une intention en une phrase : « Épisode 14 : Gus retrouve la chaussette perdue de l’épisode 3, transformée en écharpe. » Le showrunner (Claude Opus) interroge le canon, propose un script et signale les conflits.
4. **Il valide le script (porte 1), puis le storyboard et l’animatique (porte 2).** À chaque plan, il peut changer la caméra, remplacer une référence, régénérer une image clé ou ouvrir le plan dans le Lab.
5. **Le système compile, estime le coût total, génère en parallèle, vérifie chaque prise et répare ce qui est faux.** L’utilisateur peut interrompre, modifier une consigne ou régénérer un plan à tout moment.
6. **Il ne revoit que les exceptions (porte 3).** Le système assemble et exporte en 9:16.
7. **À la publication,** les faits de l’épisode entrent dans le canon, les nouvelles références candidates arrivent dans la bibliothèque, et ses verdicts entraînent le système.

### Trois modes de travail

| Mode | Qui décide | Exemple dans le Lab | Exemple en production |
| --- | --- | --- | --- |
| **Director** | L’utilisateur, à chaque action. Claude répond quand on lui parle. | Il écrit le prompt, choisit le modèle et lance chaque génération. | Il valide chaque plan et chaque prise. |
| **Copilot** (par défaut) | Claude propose sous forme de cartes ; l’utilisateur valide d’un clic. | Claude reformule, propose trois variantes chiffrées et des tags ; rien n’est lancé sans clic. | Le showrunner propose ; trois portes humaines ; les exceptions remontent. |
| **Autopilot** | Le système enchaîne dans une enveloppe (budget, étapes) et s’arrête sur incertitude. | « Génère 4 concepts puis les vues des 2 meilleurs, 2 $ max » ; arrêt avant la validation des références. | La porte animatique passe seule sans avertissement de lint ; arrêt sur défaut, budget ou politique de contenu. |

Dans tous les modes :

- l’utilisateur peut interrompre un workflow, modifier une consigne, remplacer une référence ou régénérer un plan ;
- chaque génération payante affiche son coût estimé, respecte le `BudgetGuard` et reste traçable ;
- l’entrée au canon et le choix d’une ancre restent des décisions humaines.

### Principes non négociables

- **P1 — L’état appartient au studio.** Canon, assets, lignage et labels vivent dans Postgres et notre stockage objet. Meta ne conserve les vidéos générées que 30 jours : on copie chaque sortie immédiatement.
- **P2 — Les générateurs sont interchangeables.** Tout passe par une représentation intermédiaire (IR) et un adaptateur par fournisseur.
- **P3 — Rien ne modifie le canon sans change set validé.** Les attributs du noyau d’identité exigent une approbation humaine.
- **P4 — Tout artefact est adressé par son contenu (SHA-256) et traçable** jusqu’à la ligne de script et la décision qui l’ont produit.
- **P5 — Chaque appel payant passe par le `BudgetGuard`.** Un épisode a un budget plafond ; le dépasser arrête le workflow.
- **P6 — Révision par exception.** L’humain ne voit que ce qui est incertain, plus un échantillon d’audit.
- **P7 — Orchestration déterministe.** Le non-déterminisme (LLM, générateurs, réseau) est confiné aux activités Temporal.
- **P8 — Le développement ne coûte rien en génération.** Fakes et cassettes partout dans les tests.
- **P9 — Expérimenter ne modifie jamais le canon.** Tout ce qui naît dans le Lab est un brouillon (`draft`). Il ne devient canonique que par un change set validé du World Ledger : Draft → Candidate → Approved → Canonical. Les anciennes versions restent accessibles ; un épisode publié garde ses références d’origine.
- **P10 — L’interface est une partie de l’architecture.** Toute action principale se fait depuis l’interface. Chaque objet visuel a une vignette, un aperçu agrandi, un historique, un coût et une provenance. L’interface se teste comme le backend, y compris sur les médias réellement affichés.
- **P11 — Un seul monde, pas de système parallèle.** Le Lab et la production partagent entités, identifiants, assets, capsules, générations et coûts. Une mention `@Mira` désigne un identifiant d’entité, jamais une chaîne.
- **P12 — Le coût se voit avant la dépense.** Toute action payante affiche son estimation et le budget restant avant lancement. Au-delà d’un seuil configurable, elle demande une confirmation explicite.

### Périmètre du MVP

| Inclus (phases 0 à 3 de la feuille de route) | Exclu du MVP |
| --- | --- |
| Un univers, une série, un utilisateur | Multi-utilisateur, rôles, partage (phase 4) |
| Creative Lab : explorations, générations libres image, vidéo et voix, comparaison, édition par zone, planches de personnage, voix, entrée au canon | Peinture numérique, retouche image manuelle, montage vidéo libre |
| Bibliothèque visuelle, mentions `@`, panneau Claude contextuel, modes Director, Copilot et Autopilot | Agents autonomes sans enveloppe de budget |
| World Ledger, change sets, lint du canon | Base de graphe dédiée |
| Capsules d’identité, embeddings, index vectoriel | Fine-tuning de modèles (LoRA) |
| Compilateur IR, regroupement en beats, planificateur de références à règles | Planificateur appris (phase 3, après 200 prises labellisées) |
| Adaptateurs Muse Video 2, Muse Image 2, Fake ; Seedance 2.5 en second | Contrôle profondeur et pose (Wan VACE, phase 4) |
| Workflows Temporal avec trois portes humaines | Publication automatique sur les plateformes |
| Perception : identité, contrats, dialogue ; réparation edit, continue, régénération | Détection fine d’artefacts de mouvement |
| Production Studio : script, storyboard, bande de plans, prises, boîte de validation, carte de l’histoire | Éditeur de timeline complet, graphe de nœuds |
| Stage 3D simple et plaques de point de vue (phase 3) | Reconstruction 3D automatique des personnages |
| Export 9:16 avec sous-titres et trois variantes d’accroche | Télémétrie de rétention des plateformes |

### Mesures de succès

| Mesure | Cible MVP (à calibrer) |
| --- | --- |
| Minutes humaines par épisode de 45 s | Moins de 60, puis moins de 30 |
| Taux d’unités acceptées sans réparation | Plus de 50 % |
| Coût de génération par épisode | Plafond configurable, par défaut 50 $ |
| Erreurs de continuité trouvées après publication | Zéro bloquante |
| Épisodes par semaine, une série | 10 en fin de phase 3 |
| Temps pour créer un personnage canonique, du clic à la capsule validée | Moins de 20 minutes |
| Actions principales faisables depuis l’interface | 100 % (aucun script ni appel d’API manuel) |

## 3. Glossaire du domaine

Ces termes sont le vocabulaire du code : chaque ligne donne le nom à utiliser dans les classes, tables et événements.

| Terme | Nom dans le code | Définition |
| --- | --- | --- |
| Univers | `Universe` | Monde fictif complet : bible, règles, entités, canon. Peut porter plusieurs séries. |
| Série | `Series` | Suite d’épisodes dans un univers, avec un format (ratio, durée cible). |
| Épisode | `Episode` | Unité publiée (30–60 s). Se construit sur une branche du canon. |
| Scène, beat | `Scene`, `Beat` | Découpage narratif. Un beat est un moment dramatique de 5 à 15 s. |
| Plan | `Shot` | Unité de montage : un cadrage, une durée, un contenu. |
| Unité de génération | `GenerationUnit` | Groupe de plans consécutifs générés en un seul appel (10–30 s), même lieu et même distribution. |
| Prise | `Take` | Une tentative de génération (ou de réparation) d’une unité. Plusieurs prises par unité. |
| Canon | `canon` | Ensemble des faits vrais de l’univers, à un instant de l’histoire. |
| World Ledger | `ledger` | Journal append-only des événements du canon. Seule source de vérité. |
| Événement | `Event` | Fait atomique daté en temps d’histoire (`story_pos`) et en temps de décision (`decided_at`). |
| Projection | `Projection` | Vue calculée en rejouant les événements : état d’une entité, relations, connaissances. |
| Branche | `branch` | Version du canon. `main` est publiée ; chaque épisode travaille sur `ep-<n>`. |
| Change set | `ChangeSet` | Lot d’événements proposé contre une révision de base ; validé, approuvé, puis appliqué. |
| Golden record | `golden record` | Fiche de référence d’une entité, avec la provenance de chaque attribut. |
| Noyau d’identité / surface | `core` / `surface` | Attributs qui ne changent jamais sans approbation (visage, silhouette, palette) / attributs mobiles (tenue, blessure, humeur). |
| Capsule d’identité | `Capsule` | Ensemble des références d’une entité : vues, expressions, tenues, mouvements, voix, exemples négatifs. |
| Ancre | `anchor` | Image canonique approuvée d’une capsule ; jamais remplacée automatiquement. |
| Stage | `Stage` | Proxy 3D d’un lieu récurrent (glTF) avec échelle, lumières et marques. |
| Marque | `Mark` | Point nommé d’un stage (« comptoir », « sécheuse 3 »). |
| Plaque de point de vue | `ViewpointPlate` | Image rendue depuis la caméra exacte d’un plan sur le stage, utilisée comme référence. |
| Contrat de plan | `ShotContract` | Préconditions et postconditions sur l’état du monde, vérifiées après génération. |
| Package de références | `ReferencePackage` | Liste ordonnée des références envoyées dans une requête, avec leur rôle. |
| Back end / adaptateur | `VideoBackend`, `ImageBackend` | Traduit l’IR en requête d’un fournisseur et gère son cycle de job. |
| Registre de capacités | `CapabilityRegistry` | Fichier YAML des limites, coûts et scores de chaque modèle. |
| Défaut | `Defect` | Écart typé et horodaté entre l’IR attendue et la prise perçue. |
| Opérateur de réparation | `RepairOperator` | Action corrective : édition, continuation, re-doublage, régénération. |
| Clé de cache | `cache_key` | SHA-256 de toutes les entrées d’un artefact. |
| Context pack | `ContextPack` | Extrait de canon compilé pour une tâche d’agent (2 000 à 5 000 tokens). |
| Porte | `Gate` | Point d’approbation humaine : script, animatique, final. |
| Chips de raison | `reasons` | Raisons standard d’un rejet (« visage hors modèle », « mauvaise tenue »…). |
| Creative Lab | `lab` | Espace d’expérimentation libre, indépendant des épisodes. N’écrit que des brouillons. |
| Production Studio | `production` | Espace des épisodes : script, storyboard, génération, revue, montage, export. |
| World Engine | `world` | Socle commun : univers, entités, ledger, capsules, assets, générations. Pas un service séparé : c’est `studio_core`. |
| Exploration | `Exploration` | Planche de travail du Lab (personnage, lieu, accessoire, tenue, voix, scène, style, libre) qui regroupe des générations. |
| Génération | `Generation` | Un appel à un fournisseur, réel ou factice, depuis le Lab ou la production : requête exacte, coût, état, lignage. Une prise est la vue de production d’une génération. |
| Sortie | `GenerationOutput` | Un des N fichiers produits par une génération (image, vidéo, audio), avec son état `new`, `kept` ou `rejected`. |
| Spécification de génération | `GenerationSpec` | Entrée unique des adaptateurs : opérateur, prompt final, références, paramètres, source, zone. |
| Document de prompt | `PromptDoc` | Prompt saisi par l’utilisateur : texte, mentions et emplacements de référence. |
| Mention | `Mention` | `@Mira` dans un prompt ou un message : pointe vers un identifiant d’entité, rendue avec vignette et badge. |
| Cycle de vie | `lifecycle` | `draft` → `candidate` → `approved` → `canonical` (et `archived`). Seul le ledger fait passer à `approved` ou `canonical`. |
| Profil d’entité | `EntityProfile` | Description structurée d’un brouillon (noyau, surface, tags, prompt, interdits), versionnée dans `entity_profiles`. |
| Tag | `tags` | Libellé libre de recherche (« écharpe rouge », « nuit »). Proposé par Claude (`suggested_tags`), validé par l’humain. |
| Métadonnée structurée | `attrs` | Champ typé et validé, utilisé par le planificateur : angle, tenue, expression, pose, cadrage, éclairage. |
| Référence temporaire | `temporary` | Référence attachée à une seule génération ou épinglée sur une exploration, sans entrer dans une capsule. |
| Version de capsule | `CapsuleVersion` | Manifeste figé des références approuvées d’une entité, publié dans le canon par `CapsuleVersionPublished`. |
| Mode | `mode` | `director`, `copilot` ou `autopilot` : qui décide de lancer et de valider. |
| Enveloppe | `envelope` | Limites d’un travail en Autopilot : budget, nombre d’étapes, seuils d’arrêt. |

## 4. Stack technique complète

Python porte tout ce qui touche à l’IA, aux données et à l’orchestration ; TypeScript porte l’interface. Postgres est l’unique base de données. Utilise la dernière version stable de chaque outil et fige-la dans les lockfiles (`uv.lock`, `pnpm-lock.yaml`).

### Backend et données

| Besoin | Choix | Rôle dans le studio |
| --- | --- | --- |
| Langage | Python 3.12+ | API, workers, perception, agents |
| Paquets Python | uv (workspace) | Monorepo Python, lockfile unique |
| API HTTP | FastAPI + Uvicorn | REST et Server-Sent Events |
| Schémas | Pydantic v2 | IR, DTO d’API, validation des sorties LLM ; export JSON Schema |
| ORM et migrations | SQLAlchemy 2 (async) + Alembic, driver psycopg 3 | Accès base, migrations versionnées |
| Base de données | PostgreSQL 16+ avec pgvector | Ledger, production, lignage, embeddings |
| Hébergement base | Neon ou Supabase (pgvector disponible) ; Docker en local | Base managée |
| Stockage objet | S3 compatible : Cloudflare R2 en prod, MinIO en local ; client boto3 | Assets adressés par contenu, URLs présignées pour les fournisseurs |
| Orchestration | Temporal (SDK Python `temporalio`) ; `temporal server start-dev` en local, Temporal Cloud en prod | Workflows durables, reprises, signaux des portes humaines |
| Templates de prompts | Jinja2 | Dialectes des fournisseurs, prompts d’agents |
| HTTP sortant | httpx (async) + tenacity | Appels fournisseurs, retries |
| Logs | structlog (JSON) | Logs corrélés par `episode_id`, `take_id` |

### IA et génération

| Besoin | Choix | Détail |
| --- | --- | --- |
| Agent showrunner | Anthropic API, `claude-opus-5-5` | Planification, script, change sets ; tool use + validation Pydantic ; cache de prompt pour la bible |
| Agents spécialistes | `claude-sonnet-5-5` | Continuité, cinématographie, dialogues |
| Questions QC en volume | `claude-sonnet-5-5` (vision ; Haiku avant ST-47) | Questions oui/non sur des images échantillonnées |
| Vidéo principale | Meta Model API, modèle `muse-video-2.0` | Base `https://api.meta.ai/v1`, `POST /v1/videos` en JSON, sondage du job, téléchargement MP4 |
| Vidéo, secours | fal : `meta/muse-video-2/text-to-video`, `image-to-video`, `reference-to-video`, `continue-video`, `video-to-video` (routage ST-10) | Même modèle via file d’attente fal |
| Vidéo, second back end | Seedance 2.5 (fal ou Together) | Jusqu’à 30 images, 10 vidéos, 10 audios ; première et dernière image |
| Images | Muse Image 2 (Meta Model API, endpoints compatibles OpenAI Images ; ou fal `meta/muse-image-2`, `meta/muse-image-2/edit`) | Turnarounds, keyframes, restylage des plaques |
| Voix temporaires et design de voix | ElevenLabs v3 et Qwen 3 TTS sur fal ; ElevenLabs API en option (ADR 0010) | Animatique, références de voix, re-doublage |
| Contrôle structurel (phase 4) | Wan VACE (fal ou auto-hébergé) | Profondeur, pose, inpainting |

### Perception (GPU)

| Besoin | Choix | Détail |
| --- | --- | --- |
| Exécution GPU | Modal (fonctions serverless) | Aucune machine GPU à gérer ; appelé depuis les activités Temporal |
| Embeddings d’identité | DINOv2 ViT-L/14 (1 024 dimensions) via `transformers` ; tête apprise par univers, avec numpy (ADR 0019) | Score de ressemblance par personnage |
| Détection | Grounding DINO (vocabulaire ouvert) | Trouver personnages et accessoires par description |
| Segmentation et suivi | SAM 2 | Masques et pistes par personnage dans un clip |
| Profondeur | Depth Anything V2 | Positions relatives approximatives |
| Parole | WhisperX (horodatage par mot) | Comparer les répliques au script |
| Locuteurs | pyannote.audio | Diarisation et empreinte de voix |
| Coupes | PySceneDetect | Découper une unité en plans |

### Média et post-production

| Besoin | Choix |
| --- | --- |
| Encodage, montage, normalisation | FFmpeg (appelé en sous-processus), PyAV pour lire les frames |
| Timeline d’échange | OpenTimelineIO |
| Loudness | pyloudnorm (mesure) + filtre FFmpeg `loudnorm` |
| Sous-titres | SRT et ASS générés depuis le script, incrustés par FFmpeg (libass) |
| Upscaling 720p vers 1080×1920 | Upscaler via fal (à choisir) ou Real-ESRGAN sur Modal |

### Frontend

| Besoin | Choix |
| --- | --- |
| Framework | Next.js (App Router) + React + TypeScript strict |
| Style et composants | Tailwind CSS + shadcn/ui |
| Données serveur | TanStack Query ; client généré par `openapi-typescript` |
| État local | Zustand |
| Formulaires | react-hook-form + zod |
| Stage 3D | three + @react-three/fiber + @react-three/drei ; modèles glTF |
| Audio | wavesurfer.js |
| Types IR partagés | JSON Schema exporté depuis Pydantic, converti par `json-schema-to-typescript` |
| Temps réel | EventSource (SSE) |
| Auth MVP | Auth.js, un seul utilisateur autorisé par e-mail |

### Qualité, tests, livraison

| Besoin | Choix |
| --- | --- |
| Lint et format | ruff, mypy (strict sur `packages/core`), ESLint, Prettier, pre-commit |
| Tests Python | pytest, pytest-asyncio, hypothesis, testcontainers (Postgres), vcrpy (cassettes), environnement de test Temporal |
| Tests web | Vitest, Playwright |
| CI | GitHub Actions |
| Déploiement | Vercel (web) ; Fly.io ou Render (API et workers, images Docker) ; Modal (GPU) |
| Observabilité | OpenTelemetry, Langfuse (traces LLM), Sentry (erreurs), Temporal UI |
| Optimisation (phase 3) | OR-Tools (contraintes) ; calibration isotone écrite dans `learning/calibration.py` (ADR 0019) |

### Prix à surveiller

fal affiche Muse Video 2 à 0,08 $ par seconde et annonce en même temps une remise de lancement de 50 % jusqu’au 1er janvier. Le prix normal pourrait donc être le double : configure le budget avec 0,16 $/s tant que la grille officielle de Meta n’est pas confirmée.

## 5. Architecture des services

Trois services à déployer (console, API, worker), Temporal pour la durabilité, deux stockages qui portent tout l’état, un service GPU, et des fournisseurs loués appelés uniquement depuis le worker (et depuis l’API pour le chat).

*Diagram: Le worker fait le travail ; l’état reste dans Postgres et R2 (architecture des services · 3 services déployés, 3 stockages, 4 fournisseurs)*

Le worker lit et écrit Postgres et R2 et appelle Modal pour le GPU ; la console envoie et lit les fichiers directement sur R2 via des URLs présignées fournies par l’API.

| Service | Responsabilité | Ne fait jamais |
| --- | --- | --- |
| Console | Affichage, saisie, revue, Stage 3D, rendu des plaques | Appeler un fournisseur ou la base |
| API | Validation des entrées, lecture des projections, propositions de change sets, démarrage et signaux de workflows, chat | Longs traitements, génération |
| Worker | Toute exécution longue ou payante, en activités Temporal idempotentes | Logique dans le code de workflow (déterministe uniquement) |
| Modal | Inférence GPU sans état | Stocker quoi que ce soit |

**Lab et production passent par les mêmes services.**

- Une génération du Lab est une activité du worker (workflow `LabGenerationWorkflow`), comme une prise d’épisode.
- L’API n’appelle un fournisseur que pour les appels LLM courts et interactifs : chat et actions `POST /assist/*`. Ces appels passent aussi par le `BudgetGuard`.
- La console reçoit la progression par SSE (`/stream`) et n’appelle jamais un fournisseur.

**Idempotence des activités** : chaque activité qui écrit reçoit une clé (`take_id`, `cache_key`) et vérifie avant d’agir si le résultat existe déjà. Une activité relancée par Temporal ne doit jamais soumettre deux fois le même job payant : `submit` enregistre `provider_job_id` avant de rendre la main, et une relance reprend le sondage de ce job.

## 6. Structure du dépôt

Un seul dépôt, un workspace uv pour Python et un workspace pnpm pour le web. Toute la logique métier vit dans `packages/core` ; l’API et le worker ne sont que des adaptateurs fins autour de cette librairie.

```text
studio/
├── CLAUDE.md                     # conventions pour l'agent de code (section 21)
├── README.md
├── pyproject.toml                # workspace uv
├── pnpm-workspace.yaml
├── .env.example                  # toutes les variables, aucune valeur secrète
├── docs/
│   ├── adr/                      # décisions d'architecture numérotées
│   ├── decisions.md              # petites décisions prises pendant le code
│   ├── ux/wireframes.html        # maquettes des écrans principaux (section 17)
│   └── plan.md                   # export de ce document
├── infra/
│   ├── docker-compose.yml        # postgres+pgvector, minio, temporal dev, langfuse
│   ├── Dockerfile.api
│   ├── Dockerfile.worker
│   └── modal/                    # apps Modal GPU (perception, upscale)
├── config/
│   ├── capabilities.yaml         # registre des modèles (section 10)
│   ├── qc_thresholds.yaml        # seuils de QC à calibrer
│   ├── budgets.yaml              # plafonds par épisode, par jour, plafond du Lab
│   ├── lab_presets.yaml          # planches : angles, expressions, poses, éclairages par type d'entité
│   ├── ui.yaml                   # seuil de confirmation de coût, mode par défaut, tailles de galerie
│   └── reasons.yaml              # chips de raison de la revue
├── packages/
│   ├── core/                     # librairie Python « studio_core »
│   │   └── studio_core/
│   │       ├── ir/               # modèles Pydantic de l'IR (section 9)
│   │       ├── db/               # modèles SQLAlchemy, session, repositories
│   │       ├── ledger/           # events, store, projections, branches, changesets, lint
│   │       ├── assets/           # stockage adressé par contenu, capsules, embeddings
│   │       ├── stages/           # stages, marques, caméras, plaques
│   │       ├── lab/              # explorations, générations libres, sorties, profils, planches, compositeur
│   │       ├── compiler/         # lowering, passes, refplanner, dialects/ ; produit des GenerationSpec
│   │       ├── providers/        # base.py, registry.py, budget.py, meta_muse_video.py,
│   │       │                     # meta_muse_image.py, fal_muse.py, seedance.py, fake.py
│   │       ├── agents/           # showrunner, specialists, tools, context_packs, prompts/
│   │       ├── perception/       # sampling, identity, vlm_checks, asr, speakers, defects
│   │       ├── repair/           # operators, planner
│   │       ├── post/             # otio, assemble, captions, loudness, presets
│   │       ├── production/       # épisodes, plans, unités, machine à états des prises
│   │       ├── buildgraph/       # cache keys, artifacts, invalidation
│   │       ├── learning/         # outcomes, calibration, reference policy (phase 3)
│   │       └── settings.py       # pydantic-settings, lit .env
│   └── ts-types/                 # types TypeScript générés (ne pas éditer)
├── services/
│   ├── api/                      # FastAPI : routers/, deps.py, sse.py, main.py
│   └── worker/                   # Temporal : workflows/, activities/, main.py
├── apps/
│   └── web/                      # Next.js
│       ├── app/                  # routes (section 17)
│       ├── components/           # shell, media (galerie, visionneuse), lab, library, production, claude, canon
│       └── lib/                  # client API généré, hooks, stores Zustand
├── migrations/                   # Alembic
├── tests/
│   ├── unit/
│   ├── integration/              # Postgres et MinIO via testcontainers
│   ├── workflows/                # environnement de test Temporal
│   ├── golden/                   # épisode doré de bout en bout avec fakes
│   ├── cassettes/                # réponses fournisseurs enregistrées
│   └── fixtures/media/           # petits MP4, PNG, WAV libres de droits
└── scripts/
    ├── export_schemas.py         # Pydantic -> JSON Schema -> TypeScript
    ├── seed_demo_universe.py     # univers « Moon Laundromat » de démonstration
    ├── run_golden_episode.py
    └── smoke_muse_video.py       # appel réel, lancé à la main uniquement
```

Règle de dépendance : `services/*` et `apps/web` dépendent de `packages/*`, jamais l’inverse. Dans `studio_core`, `ir` ne dépend de rien ; `providers` ne connaît pas `ledger` ; seuls `compiler`, `lab` et `agents` lisent le ledger, et seul `lab` écrit des brouillons (jamais d’événements).

## 7. Modèle de données

Une seule base Postgres porte le canon, la production, le lignage et les embeddings. Le DDL ci-dessous est la première migration Alembic (ticket M0-04) ; les liens entre groupes passent par `assets` (capsules et prises), `branches` (épisodes) et `change_sets` (événements).

*Diagram: 23 tables en trois groupes : canon, production, stockage et lignage (modèle de données · 23 tables, clés étrangères indiquées dans chaque boîte)*

```sql
create extension if not exists vector;
create extension if not exists pgcrypto;

-- ===== Canon =====
create table universes (
  id uuid primary key default gen_random_uuid(),
  slug text unique not null,
  name text not null,
  bible_md text not null default '',
  style jsonb not null default '{}',
  config jsonb not null default '{}',          -- règles de lint (YAML parsé), seuils propres à l'univers
  created_at timestamptz not null default now()
);

create table entities (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  kind text not null check (kind in ('character','location','prop','outfit','voice','creature','faction')),
  slug text not null,
  name text not null,
  description_short text not null default '',  -- utilisée par la détection (Grounding DINO)
  created_at timestamptz not null default now(),
  unique (universe_id, slug)
);

create table branches (
  universe_id uuid not null references universes(id),
  name text not null,                         -- 'main', 'ep-14'
  base_seq bigint not null default 0,
  status text not null default 'open' check (status in ('open','merged','abandoned')),
  created_at timestamptz not null default now(),
  primary key (universe_id, name)
);

create table change_sets (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  branch text not null,
  base_seq bigint not null,
  author_kind text not null check (author_kind in ('agent','human','perception')),
  author text not null,
  summary text not null,
  ops jsonb not null,                          -- liste d'événements proposés
  status text not null check (status in ('proposed','invalid','awaiting_approval','approved','applied','rejected','conflicted')),
  validation jsonb not null default '{}',
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  foreign key (universe_id, branch) references branches(universe_id, name)
);

create table events (
  id uuid primary key,                         -- UUIDv7
  seq bigint generated always as identity unique,
  universe_id uuid not null references universes(id),
  branch text not null,
  type text not null,
  subject_id uuid references entities(id),
  story_pos bigint not null,
  payload jsonb not null,
  source jsonb not null,                       -- {"kind":"script|human|agent|perception","ref":"..."}
  change_set_id uuid references change_sets(id),
  decided_at timestamptz not null default now(),
  superseded_by uuid references events(id),
  foreign key (universe_id, branch) references branches(universe_id, name)
);
create index events_subject_idx on events (universe_id, branch, subject_id, story_pos);
create index events_type_idx on events (universe_id, type);
create index events_payload_idx on events using gin (payload jsonb_path_ops);

create table entity_state_snapshots (
  universe_id uuid not null,
  branch text not null,
  entity_id uuid not null references entities(id),
  story_pos bigint not null,
  last_seq bigint not null,
  state jsonb not null,
  primary key (universe_id, branch, entity_id, story_pos)
);

-- ===== Stockage =====
create table assets (
  id uuid primary key default gen_random_uuid(),
  sha256 char(64) unique not null,
  kind text not null check (kind in ('image','video','audio','mesh','splat','text','json','timeline')),
  mime text not null,
  bytes bigint not null,
  width int, height int, duration_ms int, fps numeric(6,3),
  storage_key text not null,                   -- cas/sha256/ab/cd/<sha256>.<ext>
  meta jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create table capsule_items (
  id uuid primary key default gen_random_uuid(),
  entity_id uuid not null references entities(id),
  asset_id uuid not null references assets(id),
  role text not null check (role in ('anchor','view','expression','outfit','detail','motion','voice','negative','style','plate')),
  tags text[] not null default '{}',
  view_yaw smallint, view_pitch smallint,      -- degrés, pour nearest_views
  outfit_slug text,
  is_anchor boolean not null default false,
  status text not null default 'candidate' check (status in ('candidate','approved','retired')),
  embedding vector(1024),
  embedding_model text,
  approved_at timestamptz,
  created_at timestamptz not null default now()
);
create index capsule_embedding_idx on capsule_items using hnsw (embedding vector_cosine_ops);

create table stages (
  id uuid primary key default gen_random_uuid(),
  location_entity_id uuid not null references entities(id),
  version int not null default 1,
  scene_asset_id uuid references assets(id),   -- glTF
  marks jsonb not null default '[]',           -- [{name, x, y, z}]
  cameras jsonb not null default '[]',         -- [{id, shot_id, position, target, lens_mm}]
  lights jsonb not null default '[]',
  meters_per_unit numeric not null default 1,
  scenery jsonb not null default '{}',         -- {room, blocks} : maquette grise, en mètres (ADR 0018)
  unique (location_entity_id, version)
);

-- ===== Production =====
create table series (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  slug text not null, name text not null,
  format jsonb not null default '{"aspect":"9:16","target_seconds":45}',
  unique (universe_id, slug)
);

create table episodes (
  id uuid primary key default gen_random_uuid(),
  series_id uuid not null references series(id),
  number int not null,
  title text not null default '',
  branch text not null,
  status text not null default 'draft' check (status in ('draft','planning','script_review','blocking','animatic_review','generating','paused_budget','final_review','publishing','published','abandoned')),
  intent text not null default '',
  story_ir jsonb,
  budget_usd numeric(10,2) not null default 50,
  spent_usd numeric(10,2) not null default 0,
  reserved_usd numeric(10,2) not null default 0,
  workflow_id text,
  created_at timestamptz not null default now(),
  published_at timestamptz,
  unique (series_id, number)
);

create table shots (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid not null references episodes(id) on delete cascade,
  key text not null,                           -- 'ep14.sh04'
  ordinal int not null,
  ir_version int not null default 1,
  shot_ir jsonb not null,
  status text not null default 'planned' check (status in ('planned','blocked','animatic_ok','generating','candidate','needs_review','approved','rejected')),
  approved_take_id uuid,
  unique (episode_id, ordinal), unique (episode_id, key)
);

create table generation_units (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid not null references episodes(id) on delete cascade,
  key text not null,                           -- 'ep14.uA'
  shot_ids uuid[] not null,
  backend_id text not null,
  unit_ir jsonb not null,
  reference_package jsonb not null,
  cache_key char(64) not null,
  status text not null default 'pending',
  unique (episode_id, key)
);

create table takes (
  id uuid primary key default gen_random_uuid(),
  unit_id uuid not null references generation_units(id) on delete cascade,
  parent_take_id uuid references takes(id),
  operator text not null default 'generate' check (operator in ('generate','edit','trim_continue','redub','regenerate_shot','regenerate_unit')),
  repair_depth int not null default 0,
  backend_id text not null,
  model text not null,
  provider_job_id text,
  request jsonb not null,
  request_hash char(64) not null,
  status text not null default 'queued',      -- voir section 13
  attempts int not null default 0,
  cost_usd numeric(10,4) not null default 0,
  output_asset_id uuid references assets(id),
  take_confidence real,          -- corrigée par la courbe en vigueur (ADR 0019)
  raw_confidence real,           -- ce que le contrôle qualité avait dit (migration 0015)
  error jsonb,
  created_at timestamptz not null default now(),
  submitted_at timestamptz, finished_at timestamptz
);
create index takes_status_idx on takes (status);
alter table shots add foreign key (approved_take_id) references takes(id);

create table qc_checks (
  id uuid primary key default gen_random_uuid(),
  take_id uuid not null references takes(id) on delete cascade,
  shot_id uuid references shots(id),
  check_type text not null,                    -- identity, predicate, dialogue, speaker, intent, duration
  entity_id uuid references entities(id),
  predicate_id text,
  score real, passed boolean,
  t_start_ms int, t_end_ms int,
  details jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create table defects (
  id uuid primary key default gen_random_uuid(),
  take_id uuid not null references takes(id) on delete cascade,
  shot_id uuid references shots(id),
  code text not null,
  severity text not null check (severity in ('low','medium','high','blocker')),
  confidence real not null,
  t_start_ms int not null, t_end_ms int not null,
  description text not null,
  evidence jsonb not null default '{}',
  origin text not null default 'perception' check (origin in ('perception','human')),
  status text not null default 'open' check (status in ('open','repairing','fixed','accepted','wontfix'))
);

create table repairs (
  id uuid primary key default gen_random_uuid(),
  defect_ids uuid[] not null,
  operator text not null,
  instruction text not null default '',
  input_take_id uuid not null references takes(id),
  output_take_id uuid references takes(id),
  predicted_success real,
  succeeded boolean,
  cost_usd numeric(10,4) not null default 0,
  created_at timestamptz not null default now()
);

create table reviews (
  id uuid primary key default gen_random_uuid(),
  item_type text not null check (item_type in ('take','shot','change_set','capsule_item','episode')),
  item_id uuid not null,
  verdict text not null check (verdict in ('accept','reject','fix')),
  reasons text[] not null default '{}',
  note text,
  note_anchor jsonb,                           -- {t_ms, x, y}
  was_audit boolean not null default false,
  reviewer text not null,
  created_at timestamptz not null default now()
);

-- ===== Lignage, coûts, évaluations =====
create table artifacts (
  cache_key char(64) primary key,
  kind text not null,
  inputs jsonb not null,
  asset_id uuid references assets(id),
  created_at timestamptz not null default now()
);
create table artifact_edges (
  parent_key char(64) not null references artifacts(cache_key),
  child_key char(64) not null references artifacts(cache_key),
  primary key (parent_key, child_key)
);

create table cost_ledger (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid references episodes(id),
  take_id uuid references takes(id),
  provider text not null,
  kind text not null check (kind in ('reservation','settlement','release')),
  units numeric not null, unit text not null,  -- secondes, images, tokens
  usd numeric(10,4) not null,
  created_at timestamptz not null default now()
);

create table model_evals (
  backend_id text not null,
  shot_class text not null,                    -- 'cu_single', 'ms_two_chars', 'ws_location'
  metric text not null,                        -- 'first_pass_accept', 'canary_right' (ADR 0020)
  value real not null, n int not null,
  updated_at timestamptz not null default now(),
  primary key (backend_id, shot_class, metric)
);

create table model_trials (                    -- un plan d’essai filmé par un modèle (ADR 0020)
  id uuid primary key default gen_random_uuid(),
  backend_id text not null, model text not null,
  canary text not null, version int not null,  -- config/evals/canaries.yaml
  shot_class text not null,
  generation_id uuid not null unique references generations(id),
  status text not null default 'filming',      -- 'filming', 'judged', 'failed'
  is_right boolean, answers int not null default 0, wrong jsonb not null default '[]',
  created_by text not null,
  created_at timestamptz not null default now(), judged_at timestamptz
);

create table studio_settings (                 -- ce qu’une personne règle pour tout le studio
  key text primary key, value jsonb not null,
  updated_by text not null, updated_at timestamptz not null default now()
);

create table distribution_accounts (           -- comptes connectés chez un prestataire (ADR 0025)
  id uuid primary key default gen_random_uuid(),
  network text not null,                       -- 'tiktok','instagram','youtube','facebook','x'
  provider text not null, external_id text not null,   -- jamais de jeton
  name text not null, url text,
  state text not null default 'connected',     -- 'connected','reconnect','blocked','gone'
  detail jsonb not null default '{}',
  checked_at timestamptz not null default now(), created_at timestamptz not null default now(),
  unique (provider, external_id)
);

create table publications (                    -- un épisode, un fichier exact, un compte
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  episode_id uuid not null references episodes(id),
  account_id uuid not null references distribution_accounts(id),
  file_key text not null, asset_id uuid not null references assets(id), file_sha256 char(64) not null,
  round int not null default 1,                -- 2 : renvoyé exprès au même compte
  title text not null default '', body text not null default '',
  settings jsonb not null default '{}',        -- mots-clés, visibilité, déclarations, miniature
  thumbnail_asset_id uuid references assets(id),
  due_at timestamptz,
  state text not null default 'draft',         -- 'draft','scheduled','sending','sent','published',
                                               -- 'failed','attention','cancelled'
  attempt int not null default 1, key text not null unique,   -- la clé contre les doublons
  external_ref text, url text, problem jsonb,
  confirmed_by text, confirmed_at timestamptz, confirmed_hash char(64),
  sent_at timestamptz, published_at timestamptz,
  created_by text not null,
  created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  unique (episode_id, account_id, file_sha256, round),
  check (state in ('draft','cancelled') or confirmed_hash is not null)
);

create table publication_events (              -- le journal, en ajout seul
  id bigint generated always as identity primary key,
  publication_id uuid references publications(id),
  kind text not null,                          -- 'decision','exchange','message','state'
  provider text, external_id text,             -- un message reçu deux fois ne compte qu’une fois
  actor text not null, data jsonb not null default '{}',
  created_at timestamptz not null default now(),
  unique (provider, external_id)
);

create table film_edits (                      -- le montage fait par une personne (ADR 0026)
  id uuid primary key default gen_random_uuid(),
  episode_id uuid not null references episodes(id),
  number int not null check (number >= 0),      -- 0 : le brouillon ; puis les versions, jamais modifiées
  content jsonb,                                -- FilmEdit ; null : le montage du studio
  revision int not null default 1 check (revision >= 1),  -- un enregistrement plus ancien est refusé
  created_by text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (episode_id, number)
);

create table chat_messages (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  episode_id uuid references episodes(id),
  role text not null check (role in ('user','assistant','tool')),
  content jsonb not null,
  selection jsonb,
  created_at timestamptz not null default now()
);
```

### Révision 2 : Creative Lab et générations unifiées (ADR 0004)

Migration `0005_creative_lab` (ticket L1-01) ; `cost_ledger` est modifié par M3-10 (migration `0004_cost_ledger_scope` : colonnes `generation_id` et `scope`), et sa clé étrangère vers `generations` est posée par L1-01 avec la table. Les tables `takes`, `explorations` et `generations` sont vides au moment de la migration : aucune donnée à déplacer.

```sql
-- ===== Brouillons : même table, même identifiant du croquis au canon =====
alter table entities
  add column lifecycle text not null default 'canonical'
    check (lifecycle in ('draft','candidate','approved','canonical','archived')),
  add column created_by text not null default 'system',     -- e-mail ou 'agent:<nom>'
  add column thumbnail_asset_id uuid references assets(id),  -- image principale (bibliothèque, mentions)
  add column tags text[] not null default '{}';
alter table entities drop constraint entities_universe_id_slug_key;
create unique index entities_slug_live_idx on entities (universe_id, slug) where lifecycle <> 'archived';
create index entities_lifecycle_idx on entities (universe_id, lifecycle, kind);

create table entity_profiles (                 -- révisions du profil d'un brouillon (append-only)
  id uuid primary key default gen_random_uuid(),
  entity_id uuid not null references entities(id),
  revision int not null,
  profile jsonb not null,                      -- EntityProfile (section 9)
  source text not null,                        -- 'human:<email>' | 'agent:<nom>'
  created_at timestamptz not null default now(),
  unique (entity_id, revision)
);

-- ===== Creative Lab =====
create table explorations (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  kind text not null check (kind in ('character','location','prop','outfit','voice','scene','style','free')),
  title text not null,
  entity_id uuid references entities(id),      -- entité travaillée (brouillon ou canonique), si une seule
  brief jsonb not null default '{}',           -- PromptDoc + assets importés
  pinned_refs jsonb not null default '[]',     -- références temporaires épinglées (ReferenceItem[])
  mode text not null default 'copilot' check (mode in ('director','copilot','autopilot')),
  envelope jsonb,                              -- Autopilot : {budget_usd, max_steps, stop_on[]}
  status text not null default 'active' check (status in ('active','archived')),
  step smallint check (step between 1 and 14), -- étape du parcours S5 à rouvrir (ADR 0005)
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- ===== Une génération = un appel fournisseur, Lab ou production =====
create table generations (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  exploration_id uuid references explorations(id),
  episode_id uuid references episodes(id),
  media text not null check (media in ('image','video','audio')),
  operator text not null check (operator in ('generate','edit','continue','variation','tts','voice_design','upscale')),
  backend_id text not null,
  model text not null,
  spec jsonb not null,                         -- GenerationSpec (section 9), sans URL
  prompt_doc jsonb,                            -- ce que l'utilisateur a écrit, mentions comprises
  request jsonb,                               -- requête exacte envoyée (URLs présignées comprises)
  request_hash char(64),                       -- écrits AVANT submit
  provider_job_id text,
  status text not null default 'queued'
    check (status in ('queued','submitted','running','completed','failed','cancelled','budget_blocked')),
  attempts int not null default 0,
  estimated_usd numeric(10,4) not null default 0,
  cost_usd numeric(10,4) not null default 0,
  error jsonb,
  parent_generation_id uuid references generations(id),   -- variation, édition, continuation
  source_output_id uuid,                                  -- sortie éditée (FK ajoutée plus bas)
  region jsonb,                                           -- Region (section 9)
  instruction text not null default '',
  mode text not null default 'copilot',
  sheet jsonb,                                            -- planche : {sheet_id, set, cells[]} (ADR 0005)
  created_by text not null,                               -- e-mail ou 'agent:<nom>'
  created_at timestamptz not null default now(),
  submitted_at timestamptz, finished_at timestamptz
);
create index generations_feed_idx on generations (universe_id, created_at desc);
create index generations_exploration_idx on generations (exploration_id, created_at desc);
create index generations_status_idx on generations (status);
create index generations_sheet_idx on generations ((sheet->>'sheet_id')) where sheet is not null;

create table generation_outputs (
  id uuid primary key default gen_random_uuid(),
  generation_id uuid not null references generations(id) on delete cascade,
  index smallint not null,
  asset_id uuid not null references assets(id),
  state text not null default 'new' check (state in ('new','kept','rejected')),
  rating smallint check (rating between 1 and 5),
  tags text[] not null default '{}',
  suggested_tags text[] not null default '{}',
  attrs jsonb not null default '{}',           -- ReferenceAttrs connues ou détectées
  scores jsonb not null default '{}',          -- {identity: {entity_id: cos}, aesthetic?: …}
  note text,
  created_at timestamptz not null default now(),
  unique (generation_id, index)
);
alter table generations add foreign key (source_output_id) references generation_outputs(id);

-- ===== Une prise = la vue de production d'une génération =====
alter table takes
  add column generation_id uuid unique references generations(id),
  drop column backend_id, drop column model, drop column provider_job_id,
  drop column request, drop column request_hash, drop column attempts,
  drop column cost_usd, drop column output_asset_id, drop column error,
  drop column submitted_at, drop column finished_at;
alter table takes alter column generation_id set not null;
alter table takes drop constraint takes_operator_check;
alter table takes add constraint takes_operator_check
  check (operator in ('generate','edit','trim_continue','redub','regenerate_shot','regenerate_unit','adopt'));

-- ===== Références : métadonnées structurées, tags proposés, provenance =====
alter table capsule_items
  add column attrs jsonb not null default '{}',              -- ReferenceAttrs (section 9)
  add column suggested_tags text[] not null default '{}',
  add column source_output_id uuid references generation_outputs(id),
  add column scores jsonb not null default '{}';             -- cohérence face aux ancres, etc.

-- ===== Revue, chat, modes, surcharges =====
alter table reviews drop constraint reviews_item_type_check;
alter table reviews add constraint reviews_item_type_check
  check (item_type in ('take','shot','change_set','capsule_item','episode','generation_output'));
alter table chat_messages
  add column exploration_id uuid references explorations(id),
  add column workspace text not null default 'production' check (workspace in ('lab','world','production'));
alter table episodes add column mode text not null default 'copilot'
  check (mode in ('director','copilot','autopilot'));
alter table generation_units add column reference_overrides jsonb not null default '[]';  -- ReferenceOverride[]
alter table generation_units add column manner jsonb not null default '{}';  -- réglages du modèle qui filme (ST-51, migration 0018)

-- ===== Coûts (M3-10, migration 0004 ; la clé étrangère arrive avec generations, L1-01) =====
alter table cost_ledger
  add column generation_id uuid references generations(id),
  add column scope text not null default 'episode' check (scope in ('episode','lab','system'));
```

Règles attachées :

- **Lifecycle.** `entities.lifecycle` n’est écrit à `approved` ou `canonical` que par `ChangeSetService.apply()` et `BranchService.publish()`. `draft` et `archived` sont écrits par `lab` (création, archivage) ; le ledger fait passer de `draft` à `candidate` et retour avec le statut du change set (proposition, rejet).
- **Lectures du canon.** Projections, lint, outils d’agent et planificateur de production ignorent les entités `draft` et `candidate`.
- **Champs écrits avant submit.** `generations.request` et `generations.request_hash` sont écrits avant `submit`. C’est la règle 7 de `CLAUDE.md`, qui s’appliquait avant à `takes.request`.
- **Sorties et stockage.** Une sortie n’existe qu’après copie dans notre stockage (règle 6) : `generation_outputs.asset_id` n’est jamais nul.
- **Rejet.** Une sortie `rejected` est masquée par défaut, jamais supprimée.

## 8. World Ledger : événements, projections, branches, change sets

Le canon est un journal d’événements append-only dans la table `events`. Tout le reste (état d’une entité, relations, connaissances, emplacement des accessoires) est une projection recalculée à partir de ce journal.

### Temps de l’histoire

Chaque événement porte `story_pos`, un entier `bigint` triable :

```python
def story_pos(episode: int, scene: int = 0, beat: int = 0, shot: int = 0) -> int:
    # 16 bits par niveau ; episode jusqu'à 32 767 (bigint signé)
    return (episode << 48) | (scene << 32) | (beat << 16) | shot
```

Les faits fondateurs de l’univers (avant l’épisode 1) utilisent `episode = 0`. `decided_at` enregistre le moment de la décision (temps réel).

### Catalogue des événements (v1)

| Type | Payload (champs) | Effet sur les projections |
| --- | --- | --- |
| `EntityCreated` | `kind, slug, name, core{}` | Crée la fiche ; `core` = noyau d’identité |
| `CoreAttributeSet` | `attr, value` | Modifie le noyau. Exige approbation humaine |
| `SurfaceAttributeSet` | `attr, value` | Coiffure, saleté, humeur visible, etc. |
| `OutfitChanged` | `outfit_slug` | Tenue courante du personnage |
| `ConditionChanged` | `condition, body_part, side, visible, active` | Blessure, bandage, objet porté |
| `Moved` | `location_id, mark?` | Position courante dans un lieu |
| `PropTransferred` | `prop_id, from_ref, to_ref` | Détenteur ou lieu d’un accessoire |
| `PropTransformed` | `prop_id, into_slug, description` | Nouvelle forme ; l’ancienne reste dans l’historique |
| `FactDeclared` | `fact_id, statement, truth` | Fait du monde (vrai ou faux) |
| `KnowledgeGained` | `character_id, fact_id, belief` | Ce que croit un personnage |
| `RelationshipChanged` | `a, b, kind, value` | Arête typée (confiance, rivalité…) entre -1 et 1 |
| `EmotionSet` | `character_id, label, valence, arousal` | État émotionnel en début de scène |
| `ThreadOpened` | `thread_id, setup` | Promesse narrative à tenir |
| `ThreadPaidOff` | `thread_id, payoff` | Ferme le fil |
| `AnomalyRecorded` | `rule_id, description` | Exception assumée à une règle (ex. « sécheuse 7 ») |
| `EpisodePublished` | `episode_id` | Marque la fusion d’une branche dans `main` |
| `Retcon` | `supersedes, reason` | Remplace explicitement un événement antérieur |
| `CapsuleVersionPublished` | `entity_id, version, manifest_sha256` | Nouvelle version canonique de la capsule à partir de ce `story_pos` ; `EntityState.capsule_version` (révision 2) |

Chaque payload est un modèle Pydantic dans `ledger/events.py`, discriminé par `type`. Ajouter un type = ajouter un modèle, un réducteur de projection et un test.

### Projections

- **`EntityState`** : `fold(events where subject_id = X and story_pos <= t and branch visible)`. Instantané stocké dans `entity_state_snapshots` à la fin de chaque épisode publié ; on rejoue depuis l’instantané le plus proche.
- **`RelationshipGraph`**, **`KnowledgeView`** (qui sait quoi), **`PropLocations`**, **`OpenThreads`** : même mécanique, réducteurs dédiés.
- Les réducteurs sont des fonctions pures `reduce(state, event) -> state`, testées par propriétés (hypothesis) : rejouer dans l’ordre donne toujours le même état.

### Branches

- `main` contient le canon publié. Chaque épisode crée `ep-<n>` à partir de `main` (`base_seq` = dernier `seq` de `main`).
- Une lecture sur `ep-<n>` voit les événements de `main` jusqu’à `base_seq`, plus ceux de la branche.
- **Fusion à la publication** : dans une transaction, pour chaque événement de la branche, vérifier qu’aucun événement de `main` postérieur à `base_seq` ne touche le même `(subject_id, attribut)` ; sinon statut `conflicted` et proposition de résolution à l’humain. Sans conflit, copier les événements dans `main` et émettre `EpisodePublished`.

### Cycle de vie d’un change set

1. **`proposed`** : un agent ou l’humain soumet `ops` (liste d’événements) contre `base_seq`.
2. **Validation automatique** : schéma Pydantic → entités référencées existantes → lint du canon → détection de conflit. Échec : `invalid`, avec un rapport lisible renvoyé à l’agent.
3. **`awaiting_approval`** si un op touche le noyau d’identité, la branche `main`, ou si une règle de lint de sévérité `blocker` a été marquée « assumée ». Sinon passage direct à `approved`.
4. **`applied`** : insertion des événements en transaction ; si `head_seq` de la branche a bougé et touche les mêmes sujets, `conflicted`.
5. **`rejected`** : décision humaine, avec raison.

### Cycle de vie d’une entité et de ses références (révision 2)

Le Lab crée des brouillons ; seul le ledger fait entrer au canon.

| Transition | Déclencheur | Écrit par |
| --- | --- | --- |
| ∅ → `draft` | « Nouveau personnage » (ou lieu, accessoire, tenue) | `lab.EntityDraftService` : ligne `entities`, slug provisoire `draft-<6 car.>`, profil révision 1 |
| `draft` → `candidate` | « Proposer au canon » : change set avec `EntityCreated` (même `subject_id`), attributs de surface, `CapsuleVersionPublished` | `ChangeSetService`, quand la validation passe (même transaction) |
| `candidate` → `draft` | Change set `rejected`, ou `conflicted` à l’application ; branche d’épisode abandonnée (`approved` → `draft`) | `ChangeSetService`, `BranchService.abandon()` |
| `candidate` → `approved` | Change set appliqué sur une branche d’épisode (personnage qui apparaît dans l’épisode en cours) | `ChangeSetService.apply()` |
| `candidate`/`approved` → `canonical` | Change set appliqué sur `main`, ou fusion de la branche à la publication | `ChangeSetService.apply()`, `BranchService.publish()` |
| `draft` → `archived` | Brouillon abandonné ; un candidat se rejette d’abord, une entité canonique n’est jamais archivée | `lab` |

Les références suivent le même chemin, avec les états de capsule existants :

1. une sortie de génération (brouillon) est promue en `capsule_items.status = candidate` ;
2. un humain l’approuve, une par une (`approved`) ;
3. elle devient canonique quand une version de capsule qui la contient est publiée (`CapsuleVersionPublished`).

Une version de capsule est un manifeste JSON (`CapsuleManifest`, section 9) stocké comme asset adressé par son contenu. Changer les références officielles d’un personnage canonique revient à publier une nouvelle version, par change set. La version précédente reste en vigueur pour tous les `story_pos` antérieurs, si bien que les épisodes publiés gardent leurs références.

Après l’entrée au canon, modifier le noyau d’identité passe par un change set (`CoreAttributeSet`, approbation humaine), comme avant. Le Lab peut toujours expérimenter sur l’entité : il produit des brouillons et des candidates, jamais des changements directs.

### Règles de lint du canon

Les règles sont des données, stockées par univers (`config` en base, éditables dans la console) :

```yaml
rules:
  - id: gus-cannot-climb
    kind: forbidden_action        # vérifié par LLM sur le script
    subject: character:gus
    actions: [climb, jump onto shelf]
    severity: blocker
  - id: laundromat-six-dryers
    kind: stage_invariant         # vérifié contre le stage et le script
    location: location:laundromat
    statement: "There are exactly six dryers."
    severity: high
  - id: gus-height-ratio
    kind: proportion              # vérifié par perception sur les prises
    a: character:gus
    b: character:mira
    ratio: 0.6
    tolerance: 0.08
    severity: medium
  - id: mira-left-hand-bandage
    kind: derived                 # générée depuis ConditionChanged actif
    severity: high
```

Trois exécuteurs : `structured` (SQL et Python sur les projections), `llm` (Claude reçoit la règle et l’extrait de script, répond en JSON `{violated, evidence, confidence}`), `perception` (appliqué aux prises, section 15).

## 9. Schémas IR (Pydantic)

L’IR a trois niveaux (Story → Scene → Shot), plus les objets de génération et de QC. Ces modèles vivent dans `studio_core/ir/` ; ce sont les seuls objets que les agents produisent, que le compilateur consomme et que l’interface affiche. Ils sont exportés en JSON Schema puis en TypeScript par `scripts/export_schemas.py`.

```python
# studio_core/ir/base.py
from __future__ import annotations
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

class IRModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ir_version: Literal["1"] = "1"

class EntityRef(IRModel):
    entity_id: UUID
    slug: str                      # lisible dans les prompts et les logs

class StoryTime(IRModel):
    episode: int
    scene: int
    beat: int = 0
    shot: int = 0

# studio_core/ir/story.py
class DialogueLine(IRModel):
    line_id: str                   # "ep14.s2.l3", stable : clé de lignage
    speaker: EntityRef
    text: str
    delivery: str = ""             # "deadpan", "whispered"

class BeatIR(IRModel):
    beat_id: str
    purpose: Literal["hook", "setup", "turn", "payoff", "cliffhanger", "other"]
    summary: str
    location: EntityRef
    cast: list[EntityRef]
    dialogue: list[DialogueLine] = []
    proposed_events: list[dict] = []   # validés par ledger.events avant usage

class SceneIR(IRModel):
    scene_id: str
    location: EntityRef
    time_of_day: Literal["dawn", "day", "dusk", "night"]
    weather: str = ""
    beats: list[BeatIR]

class StoryIR(IRModel):
    episode_number: int
    title: str
    logline: str
    target_seconds: int = Field(ge=15, le=90)
    aspect: Literal["9:16", "16:9", "1:1"] = "9:16"
    scenes: list[SceneIR]
    threads_opened: list[str] = []
    threads_paid_off: list[str] = []

# studio_core/ir/shot.py
class Framing(StrEnum):
    ECU = "extreme_close_up"; CU = "close_up"; MCU = "medium_close_up"
    MS = "medium"; MWS = "medium_wide"; WS = "wide"; INSERT = "insert"

class CameraSpec(IRModel):
    framing: Framing
    yaw_deg: float = 0           # 0 = face au sujet principal
    pitch_deg: float = 0         # négatif = plongée
    lens_mm: float = 35
    move: Literal["static", "push_in", "pull_out", "pan_left", "pan_right",
                  "tilt_up", "tilt_down", "handheld", "orbit"] = "static"
    stage_camera_id: str | None = None   # caméra posée sur le Stage

class Placement(IRModel):
    entity: EntityRef
    mark: str | None = None      # nom de marque du Stage
    facing: Literal["camera", "left", "right", "away", "other"] = "camera"
    action: str = ""

class Predicate(IRModel):
    """Assertion vérifiable sur l'image ou le son."""
    predicate_id: str
    subject: EntityRef
    kind: Literal["present", "absent", "wears", "holds", "condition",
                  "at_mark", "left_of", "says", "expression"]
    value: str = ""              # "left_hand", "rain_outfit", "That's the sock…"
    severity: Literal["low", "medium", "high", "blocker"] = "high"

class ShotContract(IRModel):
    pre: list[Predicate] = []
    post: list[Predicate] = []
    invariants: list[Predicate] = []   # vrai pendant tout le plan

class ShotIR(IRModel):
    shot_id: str                 # "ep14.sh04"
    time: StoryTime
    duration_s: float = Field(gt=0.5, le=30)
    camera: CameraSpec
    location: EntityRef
    placements: list[Placement]
    dialogue: list[DialogueLine] = []
    description: str             # action visible, une ou deux phrases
    intent: str = ""             # ce que le spectateur doit ressentir ou ne pas voir
    contract: ShotContract = ShotContract()
    continuous_with_previous: bool = False

# studio_core/ir/generation.py
class RefRole(StrEnum):
    IDENTITY = "identity"; OUTFIT = "outfit"; DETAIL = "detail"; PROP = "prop"
    LOCATION_PLATE = "location_plate"; KEYFRAME = "keyframe"; STYLE = "style"
    CONTINUITY = "continuity"; VOICE = "voice"; MOTION = "motion"

class ReferenceItem(IRModel):
    asset_id: UUID
    sha256: str
    media: Literal["image", "video", "audio"]
    role: RefRole
    entity: EntityRef | None = None
    label: str                   # texte injecté dans le prompt ("Mira, three-quarter left")
    reason: str                  # pourquoi le planificateur l'a choisie (traçabilité)

class ReferencePackage(IRModel):
    items: list[ReferenceItem]   # l'ordre fixe @Image1, @Image2…
    planner_version: str
    dropped: list[str] = []      # candidats écartés et raison, pour le debug

class GenerationUnitIR(IRModel):
    unit_id: str                 # "ep14.uA"
    shot_ids: list[str]
    duration_s: int = Field(ge=4, le=30)
    aspect: Literal["9:16", "16:9", "1:1", "4:3", "3:4", "21:9"]
    shots: list[ShotIR]
    previous_unit_id: str | None = None   # pour une continuation

# studio_core/ir/qc.py
class DefectCode(StrEnum):
    ID_DRIFT = "ID_DRIFT"; ID_SWAP = "ID_SWAP"; MISSING_ENTITY = "MISSING_ENTITY"
    EXTRA_ENTITY = "EXTRA_ENTITY"; OUTFIT_MISMATCH = "OUTFIT_MISMATCH"
    CONTRACT_VIOLATION = "CONTRACT_VIOLATION"; PROP_WRONG = "PROP_WRONG"
    SPATIAL_MISMATCH = "SPATIAL_MISMATCH"; DIALOGUE_MISMATCH = "DIALOGUE_MISMATCH"
    WRONG_SPEAKER = "WRONG_SPEAKER"; LIPSYNC_OFFSET = "LIPSYNC_OFFSET"
    STYLE_DRIFT = "STYLE_DRIFT"; COMPOSITE_LOOK = "COMPOSITE_LOOK"; INTENT_MISMATCH = "INTENT_MISMATCH"
    CONTINUITY_BREAK = "CONTINUITY_BREAK"
    ARTIFACT = "ARTIFACT"; DURATION_MISMATCH = "DURATION_MISMATCH"

class Defect(IRModel):
    code: DefectCode
    shot_id: str
    entity: EntityRef | None = None
    predicate_id: str | None = None
    t_start_ms: int
    t_end_ms: int
    severity: Literal["low", "medium", "high", "blocker"]
    confidence: float = Field(ge=0, le=1)
    evidence: dict               # frames, scores, transcription, réponse VLM
    description: str             # phrase lisible, aussi utilisée dans le prompt d'édition

class RepairStep(IRModel):
    operator: Literal["edit", "trim_continue", "redub", "regenerate_shot",
                      "regenerate_unit", "accept"]
    defect_codes: list[DefectCode]
    instruction: str             # ex. "Move the bandage to her left hand. Change nothing else."
    expected_cost_usd: float
    predicted_success: float

class RepairPlan(IRModel):
    take_id: UUID
    steps: list[RepairStep]
```

Règles : `extra="forbid"` partout (une sortie LLM avec un champ inconnu est rejetée), objets immuables, identifiants lisibles et stables (`ep14.sh04`) en plus des UUID de base de données. Tout changement de schéma incrémente `ir_version` et ajoute un convertisseur.

### Révision 2 : objets du Creative Lab et spécification de génération (ADR 0004)

```python
# studio_core/ir/prompt.py
class TextSegment(IRModel):
    kind: Literal["text"] = "text"
    text: str

class MentionSegment(IRModel):
    kind: Literal["mention"] = "mention"
    entity: EntityRef            # identifiant stable ; le libellé affiché suit le nom courant
    label: str                   # nom au moment de la saisie (lisible dans les logs)

class RefSegment(IRModel):
    kind: Literal["ref"] = "ref"
    asset_id: UUID               # « cette image » glissée dans le texte

class PromptDoc(IRModel):
    segments: list[Annotated[TextSegment | MentionSegment | RefSegment, Field(discriminator="kind")]]
    language: str = "en"

# studio_core/ir/lab.py
class EntityProfile(IRModel):
    """Description structurée d'un brouillon ; devient des événements à l'entrée au canon."""
    kind: Literal["character", "location", "prop", "outfit", "voice", "creature", "faction"]
    name: str
    logline: str = ""
    core: dict[str, str] = {}            # noyau d'identité proposé : silhouette, visage, palette, proportions
    surface: dict[str, str] = {}         # tenue par défaut, coiffure, accessoires
    palette: list[str] = []              # couleurs hexadécimales
    personality: str = ""
    voice_brief: str = ""
    donts: list[str] = []                # interdits visuels (« jamais de lunettes »)
    tags: list[str] = []
    generation_prompt: PromptDoc         # prompt de base, en anglais, prêt pour le dialecte

class ReferenceAttrs(IRModel):
    """Métadonnées structurées d'une référence ; utilisées par le planificateur."""
    view_yaw: int | None = None          # -180..180, 0 = face caméra (même sens que capsule_items.view_yaw)
    expression: str | None = None        # neutral, joy, anger, sadness, surprise, fear, ou libre
    pose: str | None = None              # idle, walk, run, sit, point, ou libre
    framing: Framing | None = None
    lighting: Literal["day", "night", "dusk", "interior", "neutral"] | None = None
    preset: str | None = None            # entrée de config/lab_presets.yaml qui l'a produite

class Region(IRModel):
    """Zone visée par une modification : boîte normalisée ou masque, et intervalle pour une vidéo."""
    box: tuple[float, float, float, float] | None = None   # x, y, w, h dans [0, 1]
    mask_asset_id: UUID | None = None                      # PNG noir et blanc à la taille de la source
    t_start_ms: int | None = None
    t_end_ms: int | None = None

class ReferenceOverride(IRModel):
    """Modification manuelle du package proposé par le planificateur."""
    op: Literal["add", "remove", "replace", "pin"]
    target_asset_id: UUID | None = None  # pour remove, replace
    item: ReferenceItem | None = None    # pour add, replace, pin
    note: str = ""

class SpecReference(IRModel):
    item: ReferenceItem                  # asset, sha256, rôle, entité, libellé, raison
    source: Literal["auto", "manual", "pinned"]
    scope: Literal["canonical", "approved", "candidate", "temporary"]

class GenerationSpec(IRModel):
    """Entrée unique des adaptateurs. Aucune URL : elles sont résolues juste avant build()."""
    media: Literal["image", "video", "audio"]
    operator: Literal["generate", "edit", "continue", "variation", "tts", "voice_design", "upscale"]
    backend_id: str
    prompt: str                          # texte final, balises @ImageN déjà posées
    references: list[SpecReference] = []
    params: dict[str, Any] = {}          # validés contre capabilities.yaml (params)
    n_outputs: int = Field(default=1, ge=1, le=10)
    source_asset_id: UUID | None = None  # édition, continuation, variation, upscale
    region: Region | None = None
    instruction: str = ""                # consigne d'édition, si distincte du prompt
    dialect: str | None = None           # template utilisé, pour la traçabilité
    planner_version: str | None = None

class CapsuleManifest(IRModel):
    entity: EntityRef
    version: int = Field(ge=1)
    items: list[ReferenceItem]           # seulement des items approuvés
    anchors: list[UUID]                  # asset_id des ancres
    voice_asset_id: UUID | None = None
    voice_settings: dict[str, Any] = {}  # fournisseur, voice_id, réglages
    embedding_model: str | None = None
```

Ces modèles sont exportés en TypeScript comme les autres. La console manipule `PromptDoc`, `ReferenceOverride` et `Region` directement. `GenerationSpec` est affichée dans l’inspecteur : c’est « ce qui part chez le fournisseur », avant résolution des URLs.

## 10. Couche fournisseurs

Chaque générateur est un adaptateur qui implémente la même interface. Le reste du code ne connaît ni URL, ni format de requête, ni nom de champ propre à un fournisseur.

### Interface

```python
# studio_core/providers/base.py
class JobState(StrEnum):
    QUEUED = "queued"; RUNNING = "running"; COMPLETED = "completed"; FAILED = "failed"

class JobHandle(BaseModel):
    backend_id: str
    provider_job_id: str
    submitted_at: datetime

class JobStatus(BaseModel):
    state: JobState
    error_code: str | None = None      # normalisé : content_policy, overloaded, invalid, rate_limited, unknown
    retryable: bool = False
    raw: dict = {}

class ProviderRequest(BaseModel):
    backend_id: str
    body: dict                         # requête exacte envoyée, stockée dans generations.request
    estimated_cost_usd: float
    request_hash: str                  # sha256 du JSON canonique (clés triées)

class VideoBackend(Protocol):
    backend_id: str                    # "meta.muse-video-2"
    def capabilities(self) -> ModelCapabilities: ...
    def build_generate(self, unit: GenerationUnitIR, refs: ResolvedReferences) -> ProviderRequest: ...
    def build_edit(self, source: ResolvedVideo, instruction: str, refs: ResolvedReferences) -> ProviderRequest: ...
    def build_continue(self, previous: ResolvedVideo, unit: GenerationUnitIR, refs: ResolvedReferences) -> ProviderRequest: ...
    async def submit(self, req: ProviderRequest) -> JobHandle: ...
    async def poll(self, handle: JobHandle) -> JobStatus: ...
    async def download(self, handle: JobHandle, dest: Path) -> Path: ...

class ImageBackend(Protocol):
    backend_id: str
    def capabilities(self) -> ModelCapabilities: ...
    async def generate(self, prompt: str, refs: ResolvedReferences, n: int, size: str) -> list[Path]: ...
    async def edit(self, image: Path, instruction: str, refs: ResolvedReferences) -> list[Path]: ...
```

`ResolvedReferences` transforme chaque `ReferenceItem` en URL présignée (R2, validité 2 h) ou en data URL base64 pour les petits fichiers. Les méthodes `build_*` sont pures et testées par snapshot ; seules `submit`, `poll` et `download` font du réseau.

**Révision 2 : les adaptateurs construisent depuis une `GenerationSpec` (ADR 0004, ticket M3-09).**

- Le compilateur (production) et le compositeur du Lab produisent la même spec. Les adaptateurs n’ont plus de méthode propre à une unité d’épisode.
- Le texte du prompt est rendu en amont, par le dialecte Jinja (production) ou par l’éditeur du Lab. On voit donc exactement le même prompt dans l’inspecteur, quel que soit l’espace.

```python
class VideoBackend(Protocol):
    backend_id: str
    def capabilities(self) -> ModelCapabilities: ...
    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest: ...  # generate | edit | continue
    async def submit(self, req: ProviderRequest) -> JobHandle: ...
    async def poll(self, handle: JobHandle) -> JobStatus: ...
    async def download(self, handle: JobHandle, dest: Path) -> Path: ...

class ImageBackend(Protocol):
    backend_id: str
    def capabilities(self) -> ModelCapabilities: ...
    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest: ...  # generate | edit | variation
    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]: ...             # appel synchrone, N sorties

class AudioBackend(Protocol):                                                             # tts | voice_design
    backend_id: str
    def capabilities(self) -> ModelCapabilities: ...
    def build(self, spec: GenerationSpec, refs: ResolvedReferences) -> ProviderRequest: ...
    async def run(self, req: ProviderRequest, dest_dir: Path) -> list[Path]: ...
```

- `build` vérifie la spec contre les capacités : opérateur supporté, nombre de références, durée, ratio, taille, nombre de sorties. Il vérifie aussi que chaque balise `@ImageN` a son média.
- `ResolvedReferences` porte, en plus des références dans l’ordre de la spec, la source résolue (`source` : `ResolvedVideo` ou `ResolvedImage`, pour `source_asset_id`) et le masque (`mask`). `build` refuse des références résolues qui ne sont pas exactement celles de la spec.
- Paramètres vidéo : `params.duration` et `params.ratio` ; une édition garde la durée et le cadre de la source, une continuation prend par défaut le cadre du clip qu’elle prolonge. Paramètre image : `params.size`, ou la taille de la source pour une édition ou une variation.
- Une zone (`Region`) part en masque si `supports.mask_edit` est vrai. Sinon, elle part en consigne textuelle localisée accompagnée du recadrage en référence ; ce repli est noté dans `spec.instruction`. La fonction pure `region_fallback(caps, spec)` produit cette spec : `build` l’applique (idempotente) et l’appelant stocke la spec qu’elle renvoie, si bien que la requête envoyée est exactement celle de la spec stockée.

### Adaptateur Muse Video 2 (Meta Model API)

| Élément | Valeur |
| --- | --- |
| Base et auth | `https://api.meta.ai/v1`, en-tête `Authorization: Bearer $META_MODEL_API_KEY` |
| Créer | `POST /v1/videos` en JSON (pas de multipart) ; réponse immédiate `status: "queued"` |
| Sonder | `GET /v1/videos/{id}` toutes les 10 à 20 s jusqu’à `completed` ou `failed` ; rendu typique 1 à 4 min |
| Télécharger | `GET /v1/videos/{id}/content` (MP4 H.264, 24 fps, AAC). **Copier tout de suite** : supprimé après 30 jours |
| Champs | `model: "muse-video-2.0"`, `prompt`, `reference_images` (≤ 20, `{image_url}` ou `{file_id}`), `reference_videos` (≤ 5), `reference_audios` (≤ 5, total ≤ 128 Mio, WAV conseillé), `previous_video`, `duration` (entier 4–30), `ratio`, `resolution: "720p"`, `safety_identifier` |
| Balises de prompt | `@Image1`, `@Video1`, `@Audio1`, sensibles à la casse, numérotées dans l’ordre des tableaux ; une balise sans média renvoie 400 |
| Édition | Passer la vidéo source dans `reference_videos` et décrire le changement |
| Continuation | `previous_video` ; la sortie ne contient que le nouveau clip, à raccorder soi-même ; copier la bande-son du clip précédent n’est pas supporté |
| Vidéos en entrée | MP4 ou MOV, taille exacte d’une sortie (9:16 = 720×1280), 24 fps exactement, sans rotation, ≥ 4 s par clip, ≤ 30 s au total |
| Absent | Pas de `seed`, pas de champ première image (passer l’image en référence) |
| Erreurs | 400 `content_policy_violation` ; `failed` avec `error.retryable` ; `service_overloaded` ; 429 |

Normalisation des vidéos d’entrée avant envoi :

```bash
ffmpeg -y -i in.mp4 -vf "scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,fps=24" \
  -metadata:s:v rotate=0 -c:v libx264 -pix_fmt yuv420p -c:a aac out.mp4
```

Template du prompt (Jinja2, `compiler/dialects/muse_video.j2`), un bloc par plan de l’unité :

```jinja
{% for shot in unit.shots -%}
Shot {{ loop.index }}, {{ shot.start_s }}-{{ shot.end_s }}s: {{ shot.camera.framing | human }}{% if shot.camera.move != 'static' %}, {{ shot.camera.move | human }}{% endif %}.
{{ shot.description }}
{% for p in shot.placements %}{{ p.entity.slug | title }} {{ refs.tags_for(p.entity) }}{% if p.action %} {{ p.action }}{% endif %}. {% endfor %}
Setting: {{ refs.tags_for(shot.location) }}.
{% for line in shot.dialogue %}{{ line.speaker.slug | title }}{% if line.delivery %}, {{ line.delivery }}{% endif %}, voice {{ refs.voice_tag(line.speaker) }}: "{{ line.text }}"
{% endfor %}
{% endfor -%}
Style: {{ refs.tags_for_role('style') }}. Keep every character exactly as in their reference images.
```

### Autres adaptateurs

- **`FalMuseVideoBackend`** : mêmes entrées via `meta/muse-video-2/text-to-video`, `image-to-video`, `reference-to-video`, `continue-video` et `video-to-video` sur la file fal, choisis selon ce que porte la génération (ST-10) (client `fal-client`). Activé si l’API Meta est indisponible ou en quota.
- **`MetaMuseImageBackend`** : endpoints compatibles OpenAI Images (`/v1/images/generations`, `/v1/images/edits`), jusqu’à 10 images d’entrée, 1 à 10 sorties. Côtés multiples de 16, entre 262 144 et 4 608 000 pixels.
- **`SeedanceBackend`** (phase 2) : 30 images, 10 vidéos, 10 audios ; première et dernière image ; script multi-plans `Shot 1:`.
- **`FakeVideoBackend` / `FakeImageBackend`** : renvoient des fichiers de `tests/fixtures/media`, latence et échecs configurables (`fail_rate`, `error_code`), coût simulé. Obligatoires dans tous les tests.

### Registre de capacités

```yaml
# config/capabilities.yaml
models:
  meta.muse-video-2:
    kind: video
    adapter: studio_core.providers.meta_muse_video:MetaMuseVideoBackend
    model: muse-video-2.0
    max_ref_images: 20
    max_ref_videos: 5
    max_ref_audios: 5
    duration_s: {min: 4, max: 30}
    ratios: ["16:9", "9:16", "4:3", "3:4", "1:1", "21:9"]
    resolution: 720p
    fps: 24
    supports: {edit: true, continue: true, first_frame_param: false, last_frame: false, seed: false, audio_out: true}
    cost_usd_per_s: 0.16        # à confirmer ; 0,08 affiché sur fal pendant la promotion
    output_retention_days: 30
    concurrency: 4              # à calibrer selon les quotas
    prompt_dialect: muse_video
  fal.muse-video-2:
    extends: meta.muse-video-2
    adapter: studio_core.providers.fal_muse:FalMuseVideoBackend
  fake.video:
    kind: video
    adapter: studio_core.providers.fake:FakeVideoBackend
    max_ref_images: 20
    duration_s: {min: 4, max: 30}
    supports: {edit: true, continue: true, seed: true, audio_out: true}
    cost_usd_per_s: 0.0
```

Les scores d’évaluation par classe de plan (gros plan, deux personnages, plan large…) sont en base (`model_evals`) et non dans le YAML.

**Paramètres exposés à l’interface (révision 2, ticket M3-11).** Chaque modèle déclare les paramètres que l’utilisateur peut régler dans le sélecteur de modèle du Lab. `GET /capabilities` les renvoie avec les limites et la formule de coût. Seuls les back ends dont les secrets sont configurés sont listés (plus les fakes hors production).

```yaml
  meta.muse-image-2:
    # …
    supports: {edit: true, mask_edit: false, variations: true, seed: false}
    params:
      size:       {type: enum, values: ["1024x1024", "832x1216", "720x1280", "1280x720"], default: "832x1216", label: "Taille"}
      n_outputs:  {type: int, min: 1, max: 10, default: 4, label: "Nombre d’images"}
  meta.muse-video-2:
    # …
    params:
      duration:   {type: int, min: 4, max: 30, default: 6, label: "Durée (s)"}
      ratio:      {type: enum, values: ["9:16", "16:9", "1:1", "4:3", "3:4", "21:9"], default: "9:16", label: "Format"}
```

Une clé inconnue dans `params` est une erreur au démarrage, comme une borne que le modèle ne peut pas tenir (durée, format, taille, nombre de sorties). Une valeur hors bornes est refusée par l’API (422) avant toute estimation. Un paramètre peut ne viser que certains opérateurs (`operators: [generate]` : la durée d’une édition est celle de la source). Chaque back end réel nomme sa variable secrète (`secret: META_MODEL_API_KEY`) ; `supports.tts` distingue une voix qui parle d’une entrée de conception de voix (ADR 0002, complément M3-11).

### BudgetGuard

- Avant chaque `submit` : `reserve(episode_id, estimated_cost)` dans une transaction avec `SELECT … FOR UPDATE` sur l’épisode. Refus si `spent + reserved + estimated > budget`. Exception `BudgetExceeded`, non retentable.
- Après le job : `settle(reservation_id, actual_cost)` écrit dans `cost_ledger`.
- Plafond quotidien global (`config/budgets.yaml`) en plus du plafond par épisode.
- Le guard est le seul chemin vers `submit` : les adaptateurs ne sont jamais appelés directement par le workflow.
- **Révision 2 (M3-10) : portée `lab`.**
  - Une génération sans épisode réserve sur le plafond quotidien du Lab (`lab_daily_cap_usd`) et sur le plafond global.
  - Un appel sans épisode ni Lab (embeddings, maintenance) est de portée `system` : il ne compte que sur le plafond global.
  - En Autopilot, elle réserve aussi sur l’enveloppe de l’exploration (L2-09, avec la table `generations`).
  - `estimate(request)` renvoie le coût prévu, le budget restant de chaque plafond concerné et `requires_confirmation` (au-delà de `ui.confirm_above_usd`). `request` sort de `backend.build(spec, refs)`, qui est pur ; son `estimated_cost_usd` est le montant même que la réservation retient.
  - L’API refuse un lancement dont le `confirm_usd` est inférieur à l’estimation quand une confirmation est requise.

## 11. Compilateur et planificateur de références

Le compilateur transforme une `StoryIR` approuvée en requêtes de fournisseurs, par une suite de passes pures et testées une par une. Il ne fait aucun appel réseau lui-même : il lit le ledger, l'index d'assets et le registre de capacités.

### Passes, dans l'ordre

1. **`lower_story`** : `StoryIR` → liste de `ShotIR` (via l'agent cinématographe, section 14), avec `StoryTime` et durées dont la somme respecte `target_seconds` ± 2 s.
2. **`derive_contracts`** : pour chaque plan, lire `EntityState` des personnages présents à `story_pos` et générer les prédicats : conditions visibles actives (`condition`), tenue (`wears`), accessoires détenus (`holds`), répliques (`says`), présence (`present`).
3. **`lint_shots`** : règles du canon sur les plans (ex. nombre de sécheuses contre le Stage).
4. **`group_units`** : regrouper en `GenerationUnitIR` (algorithme ci-dessous).
5. **`plan_references`** : un `ReferencePackage` par unité (algorithme ci-dessous).
6. **`route`** : choisir le back end par unité (le plus fiable sur la classe de plan d'après `model_evals`, à coût borné ; sans preuve suffisante, le premier de la configuration ; un clip déjà lancé garde le sien, ADR 0020).
7. **`emit`** : appeler `backend.build_generate(unit, refs)` et calculer la clé de cache.
8. **`cache_lookup`** : si `artifacts[cache_key]` existe avec une prise approuvée, réutiliser sans générer.

### Regroupement en unités

> Depuis ST-37 (ADR 0022), un clip tient un seul plan (`units.max_shots: 1` dans `config/production.yaml`) : il part de l’image validée de ce plan. L’algorithme reste, pour les clips filmés avant et pour un modèle qui ferait mieux avec plusieurs plans.

```python
def group_units(shots: list[ShotIR], caps: ModelCapabilities) -> list[GenerationUnitIR]:
    units, current = [], []
    for shot in shots:
        same_place = current and shot.location == current[-1].location
        same_cast = current and cast(shot) <= cast_union(current) | {at_most_one_new}
        fits = sum(s.duration_s for s in current) + shot.duration_s <= caps.duration_s.max
        if current and not (same_place and same_cast and fits and len(current) < 5):
            units.append(make_unit(current, caps))
            current = []
        current.append(shot)
    if current:
        units.append(make_unit(current, caps))
    return units
# make_unit arrondit la durée à l'entier supérieur, au minimum caps.duration_s.min
```

### Planificateur de références (MVP, à règles)

> Depuis ST-43 (ADR 0022), cet algorithme choisit les références des images du storyboard. Une fois l’image d’un plan validée, son clip n’emporte qu’elle, un extrait de la voix de chaque personnage qui parle, et ce qu’une personne a ajouté depuis le dessin. Une vidéo qui ne part pas d’une image prend d’abord, pour chaque personnage, ses images dans un décor (planche « En situation », images tirées d’un épisode) ; ses autres vues sur fond uni restent, sauf l’officielle (ST-41).

```python
def plan_references(unit, caps, index, ledger) -> ReferencePackage:
    budget_img = caps.max_ref_images
    chosen: list[ReferenceItem] = []
    # 1. Contraintes dures, dans cet ordre de priorité
    for entity in characters_in(unit):                       # triés par temps d'écran décroissant
        state = ledger.entity_state(entity, unit.story_pos)
        cam_yaws = [yaw_to_entity(s.camera, entity) for s in unit.shots if entity in s]
        chosen += index.anchors(entity, outfit=state.outfit, limit=1)                       # ancre de face
        chosen += index.nearest_views(entity, yaws=cam_yaws, outfit=state.outfit, limit=1)  # vue la plus proche
        for cond in state.visible_conditions:                                             # bandage, cicatrice
            chosen += index.detail(entity, cond, limit=1)
    for prop in props_in(unit):
        chosen += index.anchors(prop, limit=1)
    chosen += plates_for(unit, limit=2)                       # plaques de point de vue (phase 3) ou ancre du lieu
    if unit.shots[0].continuous_with_previous:
        chosen.append(last_frame_of(previous_approved_take(unit)))
    chosen += index.style_anchor(limit=1)
    # 2. Complément par score tant qu'il reste des places
    candidates = index.candidates(unit) - chosen
    for item in sorted(candidates, key=lambda c: score(c, unit), reverse=True):
        if len(chosen) >= budget_img - 2:                     # garder 2 places de marge
            break
        if not leaks_attributes(item, chosen):                # pas deux tenues pour le même perso
            chosen.append(item)
    # 3. Audio : une voix par locuteur de l'unité (max caps.max_ref_audios)
    voices = [index.voice(spk) for spk in speakers_in(unit)][: caps.max_ref_audios]
    return ReferencePackage(items=dedupe(chosen)[:budget_img] + voices, planner_version="rules-1")

def score(c, unit) -> float:
    return (0.5 * angle_match(c, unit) + 0.3 * c.approval_rate + 0.2 * recency(c)) * (0 if c.role == "negative" else 1)
```

En phase 3, `score` est remplacé par une politique apprise (Thompson sampling sur des manières de remplir les places restantes ; récompense = score QC × acceptation humaine au premier passage), essayée sur la moitié des clips et gardée si elle fait au moins aussi bien que `rules-1` (ADR 0019). Les contraintes dures restent.

**Révision 2 : capsules versionnées, surcharges manuelles et usage dans le Lab.**

- **Capsule en vigueur.** `index.anchors`, `nearest_views` et `detail` lisent la version de capsule en vigueur au `story_pos` de l’unité (`EntityState.capsule_version`). Une branche d’épisode voit les versions publiées avant sa création, plus celles proposées sur la branche.
- **Surcharges.** Après le calcul, les `generation_units.reference_overrides` de l’utilisateur sont appliquées dans l’ordre (`remove`, `replace`, `add`, `pin`). Elles sont saisies dans le plateau de références du storyboard.
  - Une référence ajoutée garde `source = manual`.
  - Les surcharges entrent dans `cache_key` : modifier une référence invalide l’unité et ses descendants, et rien d’autre.
  - Une surcharge peut violer une contrainte douce (marge de 2 places, score), jamais une limite dure du modèle. Le plateau l’indique avant le lancement.
- **Dans le Lab.** `plan_lab_references(prompt_doc, camera_preset, outfit, caps)` applique les mêmes contraintes dures à chaque entité mentionnée.
  - Il n’y a pas d’instant d’histoire : la tenue vient du sélecteur et la caméra d’un préréglage (face, trois-quarts, profil, dos ; cadrage).
  - Il accepte les références `approved` des brouillons, en plus des références canoniques. Les brouillons n’existent que dans le Lab.
  - L’interface montre chaque référence proposée avec sa raison (« ancre de face », « vue la plus proche du trois-quarts gauche ») avant tout lancement. L’utilisateur retire, remplace ou ajoute, et tout est stocké dans `GenerationSpec.references` avec `source` et `scope`.

### Clé de cache et graphe de construction

```python
def cache_key(kind: str, inputs: dict) -> str:
    # inputs d'une unité : ce que le fournisseur reçoit, rien d'autre (M4-06) :
    #          back end, modèle, opérateur, texte du prompt, sha256 et rôle de chaque référence
    #          dans l'ordre, paramètres
    return sha256(json.dumps({"kind": kind, **inputs}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
```

Chaque artefact enregistre ses parents dans `artifact_edges` (réplique → audio → unité → plan → épisode → export). Modifier une réplique invalide uniquement ses descendants : `buildgraph.invalidate(key)` retourne l'ensemble des unités à reconstruire.

## 12. Orchestration Temporal

Un épisode est un `EpisodeBuildWorkflow` de longue durée (des heures à des jours) qui enchaîne des activités et attend trois signaux humains. Chaque unité de génération est un workflow enfant `GenerateUnitWorkflow` ; son cycle de prises est décrit à la section 13.

*Diagram: Trois portes humaines ; tout le reste est rejouable par Temporal (EpisodeBuildWorkflow · 8 activités, 3 portes, 1 groupe de workflows enfants)*

Une révision à une porte relance l’étape précédente avec les notes de l’humain ; à la porte finale, seules les unités des plans cités sont regénérées (le cache sert le reste).

### Squelette du workflow parent

```python
# services/worker/workflows/episode_build.py
@workflow.defn
class EpisodeBuildWorkflow:
    def __init__(self) -> None:
        self.gates: dict[str, GateDecision | None] = {"script": None, "animatic": None, "final": None}
        self.phase = "planning"

    @workflow.signal
    def gate(self, name: str, decision: GateDecision) -> None:  # {approve: bool, notes: str, shot_keys: list[str]}
        self.gates[name] = decision

    @workflow.query
    def status(self) -> dict:
        return {"phase": self.phase, "gates": self.gates}

    @workflow.run
    async def run(self, episode_id: str) -> str:
        notes = ""
        while True:                                            # porte 1
            self.phase = "planning"
            story = await act(plan_story, episode_id, notes, timeout=10 * MIN)
            await act(validate_story, episode_id, story, timeout=2 * MIN)
            decision = await self._wait_gate("script")
            if decision.approve:
                break
            notes = decision.notes
        notes = ""
        while True:                                            # porte 2
            self.phase = "blocking"
            await act(lower_and_block, episode_id, notes, timeout=10 * MIN)
            await act(build_animatic, episode_id, timeout=20 * MIN)
            decision = await self._wait_gate("animatic")
            if decision.approve:
                break
            notes = decision.notes
        redo: list[str] = []
        while True:                                            # porte 3
            self.phase = "generating"
            units = await act(compile_units, episode_id, redo, timeout=5 * MIN)
            await asyncio.gather(*[
                workflow.execute_child_workflow(GenerateUnitWorkflow.run, u, id=f"unit-{u}")
                for u in units
            ])
            self.phase = "final_review"
            await act(assemble_episode, episode_id, timeout=30 * MIN)
            decision = await self._wait_gate("final")
            if decision.approve:
                break
            redo = decision.shot_keys
        self.phase = "publishing"
        await act(publish_episode, episode_id, timeout=5 * MIN)
        return "published"

    async def _wait_gate(self, name: str) -> GateDecision:
        self.gates[name] = None
        await workflow.wait_condition(lambda: self.gates[name] is not None)
        return self.gates[name]
```

- `act` est un petit helper qui appelle `workflow.execute_activity` avec la `RetryPolicy` du diagramme ci-dessus et `non_retryable_error_types=["BudgetExceeded", "ContentPolicyViolation", "InvalidIR"]`.
- `BudgetExceeded` dans un enfant arrête tout l’épisode : statut `paused_budget`, visible dans la console, reprise possible après hausse du budget (signal `resume`).
- Le parallélisme des enfants est limité par un sémaphore dans l’activité `submit_take` (valeur `concurrency` du registre), pas dans le workflow.
- Chaque mise à jour d’état écrite en base par une activité publie un événement SSE (`workflow.progress`) via Postgres `NOTIFY` écouté par l’API.

### Révision 2 : workflows du Lab, modes et interruptions

| Workflow | Rôle | Signaux |
| --- | --- | --- |
| `LabGenerationWorkflow(generation_id)` | Une génération du Lab : `reserve` (portée `lab`), résolution des URLs, `build`, écriture de `request` + `request_hash`, `submit`/`run`, sondage, copie de chaque sortie dans le stockage, vignettes, embeddings des sorties (si l’exploration vise une entité avec ancres), `settle` | `cancel` |
| `CharacterSheetWorkflow(exploration_id, sets)` | Planche : une génération enfant par ensemble (vues, expressions, poses, tenues, mouvements), références = concept choisi. Les métadonnées viennent du préréglage (angle, expression), puis tags proposés par l’agent archiviste | `pause`, `resume`, `cancel`, `amend` |
| `LabAutopilotWorkflow(exploration_id, envelope)` | Enchaîne les étapes du parcours (section 17.7) dans l’enveloppe ; s’arrête sur incertitude | `pause`, `resume`, `cancel`, `amend`, `set_mode` |
| `EpisodeBuildWorkflow` (existant) | Ajoute les signaux génériques et lit `episodes.mode` | `pause`, `resume`, `cancel`, `amend(target, instruction)`, `replace_reference(unit_id, override)`, `regenerate(shot_id)`, `set_mode` |

- **Signaux génériques.** L’API les relaie par `POST /workflows/{workflow_id}/signal`. Le code de workflow reste déterministe : un signal ne fait que modifier l’état du workflow (file de consignes, drapeau de pause). Les effets (nouvelle génération, recompilation) sont des activités.
- **`pause`.** Laisse finir les jobs déjà soumis (déjà payés) et n’en soumet plus aucun. `amend` s’applique à la prochaine génération de la cible, jamais à un job en cours.
- **Arrêts de l’Autopilot.** L’Autopilot s’arrête dans six cas :
  - cohérence d’identité sous `qc_thresholds.lab_identity_min` ;
  - `content_policy` ;
  - enveloppe consommée à 80 % ;
  - avertissement de lint ;
  - étape qui exige un humain (validation de références, entrée au canon, ancre) ;
  - confiance d’une prise sous le seuil.
- **Notification d’un arrêt.** Il crée un item dans la boîte de validation et une carte dans le panneau Claude, avec la raison et les choix possibles.
- **Coûts du Lab.** Les générations du Lab ne passent jamais par le code d’épisode. Leurs coûts portent `scope = 'lab'` et `generation_id`.

## 13. Cycle de vie d’une prise

Une prise (`takes.status`) suit une machine à états stricte, implémentée dans `studio_core/production/take_state.py` : toute transition non listée lève une exception. Une réparation ne modifie jamais une prise ; elle crée une prise enfant qui repart de `queued`.

*Diagram: Une prise finit acceptée, rejetée, abandonnée ou remplacée par sa réparation (machine à états d'une prise · 14 états, 4 fins possibles)*

| État | Condition d’entrée | Écrit avant la transition |
| --- | --- | --- |
| `queued` | Prise créée par `compile_units` ou une réparation | `request`, `request_hash`, `parent_take_id` |
| `submitted` | `BudgetGuard.reserve` OK et `submit` a répondu | `provider_job_id`, `submitted_at`, réservation |
| `budget_blocked` | Réservation refusée | Raison ; l’épisode passe en `paused_budget` |
| `running` | Premier sondage avec état `queued` ou `running` côté fournisseur | — |
| `provider_failed` | Job `failed` | `error` normalisé, `attempts + 1` |
| `abandoned` | Erreur non retentable ou 3 échecs | Libération de la réservation |
| `stored` | MP4 téléchargé, haché, copié dans R2 | `output_asset_id`, `cost_usd`, règlement du coût |
| `perceiving` | Activité de perception démarrée | — |
| `failed_qc` | Au moins un défaut `high` ou `blocker` au-dessus de son seuil | `qc_checks`, `defects` |
| `needs_review` | Incertitude, escalade, ou audit aléatoire | `take_confidence` |
| `accepted` | Confiance ≥ seuil sans défaut bloquant, ou verdict humain | Mise à jour de `shots.status` en `candidate` |
| `repairing` | Plan de réparation choisi | Ligne `repairs` |
| `rejected` | Verdict humain | Ligne `reviews` |
| `superseded` | Prise enfant créée, ou meilleure prise acceptée pour la même unité | Lien vers la remplaçante |

Règle de sélection : si plusieurs prises d’une unité sont acceptées, celle de plus forte `take_confidence` devient la prise retenue des plans de l’unité ; les autres passent en `superseded`. Tous les changements d’état publient un événement SSE `take.updated`.

### Squelette du workflow enfant

```python
# services/worker/workflows/generate_unit.py
@workflow.defn
class GenerateUnitWorkflow:
    @workflow.run
    async def run(self, unit_id: str) -> str:
        cfg = await act(load_unit_config, unit_id, timeout=30 * SEC)        # max_takes, max_depth, backend
        takes_started = 0
        queue: list[str] = [await act(create_take, unit_id, "generate", None, timeout=30 * SEC)]
        while queue:
            take_id = queue.pop(0)
            takes_started += 1
            await act(submit_take, take_id, timeout=2 * MIN)                  # BudgetGuard + submit
            await act(poll_until_done, take_id, timeout=20 * MIN, heartbeat=30 * SEC)
            await act(store_output, take_id, timeout=5 * MIN)                 # télécharge, hache, copie R2
            verdict = await act(perceive_take, take_id, timeout=15 * MIN)     # qc_checks, defects, confiance
            if verdict.status == "accepted":
                await act(select_take, unit_id, take_id, timeout=30 * SEC)
                return take_id
            if verdict.status == "needs_review":
                return take_id                                                # la file de revue reprend la main
            plan = await act(plan_repair, take_id, timeout=5 * MIN)
            if plan.escalate or takes_started >= cfg.max_takes:
                await act(mark_needs_review, take_id, timeout=30 * SEC)
                return take_id
            for step in plan.steps:
                queue.append(await act(create_take, unit_id, step.operator, take_id, timeout=30 * SEC))
        return "exhausted"
```

Une prise `provider_failed` retentable est resoumise par l’activité `poll_until_done` elle-même (même prise, `attempts + 1`) ; une erreur non retentable fait passer la prise en `abandoned` et l’activité lève une erreur non retentable qui remonte au parent.

**Réalisation (M5-02, ADR 0014).** Le workflow enfant ne garde aucun état : `unit_next` lit la dernière prise du clip et répond quoi faire (lancer sa génération par `LabGenerationWorkflow`, la percevoir, s’arrêter). Le squelette ci-dessus décrit l’enchaînement, pas le code. Une personne peut revenir sur un choix : `rejected` et `superseded` mènent à `accepted`.

**Révision 2 : une prise est la vue de production d’une génération.**

- Les champs de job (requête, hash, `provider_job_id`, tentatives, coût, sortie, erreur) vivent dans `generations` et `generation_outputs`. La prise y pointe par `generation_id`.
- Dans le tableau des états ci-dessus, « écrit avant la transition » s’applique donc à la génération liée. La machine à états de la prise (QC, réparation, revue) est inchangée.
- **Opérateur `adopt`.** Il crée une prise à partir d’une génération du Lab déjà produite, si son format et sa durée correspondent à l’unité. La prise entre en `stored` puis suit la perception normale. Le lignage garde l’exploration d’origine.

## 14. Agents IA

Un agent showrunner (Claude Opus) planifie et propose ; des agents spécialistes plus petits vérifient ; aucun agent n’écrit l’état directement. Tous passent par des outils typés et leurs sorties sont validées par Pydantic.

### Agents et modèles

| Agent | Modèle | Entrée | Sortie validée |
| --- | --- | --- | --- |
| Showrunner | `claude-opus-5-5` | Intention, context pack, historique du chat | `StoryIR` + `ChangeSet` proposé |
| Cinématographe | `claude-sonnet-5-5` | `StoryIR`, Stage (marques), style de la série | Liste de `ShotIR` |
| Continuité | `claude-sonnet-5-5` | Script + règles `llm` du lint + états d’entités | Liste de violations `{rule_id, evidence, confidence}` |
| Dialogue | `claude-sonnet-5-5` | Répliques + fiches de voix des personnages | Répliques révisées + justification |
| Juge QC | `claude-sonnet-5-5` (vision) | Frames échantillonnées + prédicats + fiche et plans voisins (ST-47) | `{predicate_id, verdict, frame_index, confidence}` |
| Rédacteur d’édition | `claude-sonnet-5-5` | Défauts d’une prise | Instruction d’édition courte et précise |
| Directeur artistique (Lab, révision 2) | `claude-opus-5-5` | Brief, images importées, sélection, profil courant, style de l’univers | `EntityProfile`, prompts reformulés, cartes de génération proposées, comparaison argumentée |
| Archiviste (révision 2) | `claude-haiku-5-5` (vision) | Sorties d’une génération + métadonnées attendues du préréglage | Tags proposés, `ReferenceAttrs` détectées, écarts signalés (`{output_id, expected, seen, confidence}`) |
| Directeur de voix (révision 2) | `claude-sonnet-5-5` | Profil du personnage | Description de voix pour la conception, répliques de test dans le ton |

Les noms de modèles sont dans la configuration (`AGENT_MODELS`), jamais en dur.

### Outils du showrunner (tool use Anthropic)

| Outil | Paramètres | Retour |
| --- | --- | --- |
| `get_entity_state` | `entity_slug, at: StoryTime, branch` | État projeté (noyau, surface, tenue, conditions, lieu) |
| `who_knows` | `fact_id` | Personnages et croyance |
| `open_threads` | `before_episode?` | Fils ouverts avec leur épisode d’origine |
| `props_at` | `location_slug, at` | Accessoires et détenteurs |
| `search_canon` | `query, k` | Recherche plein texte et vectorielle sur bible, résumés et événements |
| `list_rules` | `subject?` | Règles de lint applicables |
| `episode_summary` | `episode_number` | Résumé versionné |
| `submit_story_ir` | `story_ir: StoryIR` | Rapport de validation (schéma + lint) |
| `propose_change_set` | `summary, ops: list[Event]` | Identifiant et statut du change set |

Les outils de lecture sont des fonctions de `ledger` exposées tel quel ; les deux outils d’écriture ne font que *proposer*.

### Outils du directeur artistique (Lab, révision 2)

| Outil | Paramètres | Retour |
| --- | --- | --- |
| `search_library` | `query, kind?, lifecycle?` | Entités et sorties (vignettes, identifiants) |
| `get_profile` / `propose_profile` | `entity_id` / `profile: EntityProfile` | Profil courant / nouvelle révision proposée (carte « Appliquer ») |
| `improve_prompt` | `prompt_doc, goal` | `PromptDoc` reformulé + différences expliquées |
| `plan_references` | `prompt_doc, camera_preset?, outfit?` | Références proposées avec raisons |
| `propose_generation` | `spec_draft, rationale` | Carte avec prompt, références, modèle, coût estimé et bouton « Lancer » |
| `launch_generation` | `spec_draft, confirm_usd` | **Autopilot uniquement**, dans l’enveloppe ; identifiant de génération |
| `compare_outputs` | `output_ids[], criteria` | Analyse visuelle argumentée (l’agent reçoit les images) |
| `propose_tags` | `output_ids[]` | Tags et métadonnées proposés (délégués à l’archiviste) |
| `propose_canon_entry` | `entity_id, story_pos?, branch?` | Change set proposé (carte de diff), jamais appliqué |

Le directeur artistique ne voit que le canon et les brouillons de l’univers. Il ne peut ni approuver une référence, ni marquer une ancre, ni appliquer un change set.

**Le mode fait partie du prompt système.**

- Director : répondre et proposer seulement si on le demande.
- Copilot : proposer des cartes, ne rien lancer.
- Autopilot : agir dans l’enveloppe et s’arrêter sur les incertitudes listées en section 12.

### Boucle d’exécution d’un agent

1. Construire le context pack (ci-dessous) et le prompt système depuis `agents/prompts/<agent>.md` (Jinja2).
2. Appeler l’API Anthropic avec les outils ; exécuter les appels d’outils ; itérer jusqu’à `end_turn` ou 12 tours maximum.
3. Valider la sortie finale avec Pydantic. En cas d’erreur, renvoyer l’erreur exacte à l’agent ; 3 tentatives maximum, puis échec visible dans la console.
4. Journaliser chaque appel dans Langfuse (prompt, outils, tokens, coût, latence) avec `episode_id` en métadonnée.
5. Mettre la bible de l’univers et les règles en tête du prompt avec cache de prompt, pour réduire coût et latence.

### Context pack

```python
def build_context_pack(task: AgentTask, budget_tokens: int = 5000) -> ContextPack:
    parts = [
        series_format(task.series),                          # toujours
        rules_for(task.entities),                            # toujours
        states_at(task.entities, task.story_time),           # toujours
        open_threads(limit=10),
        last_episode_summaries(n=3),
        relationships_among(task.entities),
        knowledge_of(task.entities, relevant_to=task.query),
        search_canon(task.query, k=8),                       # complément
    ]
    return truncate_by_priority(parts, budget_tokens)       # l'ordre de la liste = priorité
```

### Squelette du prompt système du showrunner

```markdown
You are the showrunner of the animated series "{{ series.name }}".
Your job: turn the creator's intent into a StoryIR for episode {{ n }} that respects canon.

Hard rules
- Canon is only what the tools return. Never invent past events; query them.
- Every new fact you introduce must appear as an event in propose_change_set.
- Identity-core attributes never change unless the creator explicitly asks.
- Target {{ target_seconds }} s, {{ aspect }}, 4 beats: hook (0-3 s), setup, turn, cliffhanger or payoff.
- If the intent conflicts with canon, say so and offer two options; do not silently resolve it.

Format
- Call submit_story_ir with valid JSON. Fix every validation error you get back.
- Then call propose_change_set. Then reply to the creator in 3 sentences max, in their language.

Canon context
{{ context_pack }}
```

### Chat dans la console

Le chat est un flux SSE (`POST /chat`) ; chaque réponse peut contenir des cartes : aperçu de `StoryIR`, diff de change set (+ / − par événement), boutons Approuver / Modifier / Rejeter. Un message envoyé avec une sélection (plan, prise, entité) reçoit cette sélection dans son contexte.

**Révision 2 : un seul panneau Claude, permanent dans les deux espaces (ticket L1-12).**

- L’agent dépend de l’espace : directeur artistique dans le Lab et la bibliothèque, showrunner dans la production, assistant de canon dans l’Univers.
- La sélection envoyée avec chaque message peut contenir :
  - des entités ;
  - des sorties (jusqu’à 8 images, envoyées à Claude en vision) ;
  - une zone (`Region`) ;
  - un plan ou une prise.
- Une demande sur une zone (« rends les oreilles plus pointues ici ») devient une carte de génération `edit` avec la zone pré-remplie.
- Les mentions `@` fonctionnent dans le chat comme dans les prompts.
- L’historique est conservé par exploration ou par épisode (`chat_messages.exploration_id`, `episode_id`).

## 15. Perception, QC et réparation

Après chaque prise, la perception relit l’image et le son, les compare à l’IR attendue et produit des `Defect` typés. Le planificateur de réparation choisit ensuite l’opérateur le moins cher qui a une bonne chance de corriger.

### Pipeline de perception d’une prise

1. **Normaliser** : sonder le MP4 (durée, fps, résolution) ; `DURATION_MISMATCH` si l’écart dépasse 0,5 s.
2. **Découper** : PySceneDetect trouve les coupes ; aligner les segments sur les plans de l’unité (programmation dynamique sur les durées prévues).
3. **Échantillonner** : 2 images par seconde, plus la première et la dernière de chaque plan.
4. **Détecter et suivre** (Modal GPU) : Grounding DINO avec les descriptions courtes des entités présentes (« small rust-orange vending machine robot »), puis SAM 2 pour masques et pistes.
5. **Identité** : embedding DINOv2 de chaque crop ; similarité cosinus au centroïde des ancres de chaque personnage (MVP), puis tête apprise (phase 2). Assignation par algorithme hongrois entre pistes et personnages attendus. Courbe de dérive par personnage.
6. **Prédicats** : pour chaque prédicat du contrat non couvert par une mesure, une question au juge VLM avec 3 à 6 images, réponse JSON stricte.
7. **Audio** : WhisperX transcrit avec horodatage par mot ; distance d’édition normalisée avec chaque réplique attendue ; pyannote attribue les segments aux voix de référence.
8. **Intention** : une question au juge sur `intent` (« la créature doit rester non identifiable »).
9. **Agréger** : écrire `qc_checks` (une ligne par mesure) et `defects` ; calculer `take_confidence` = probabilité calibrée que l’humain accepte.

### Taxonomie des défauts

| Code | Détection | Seuil par défaut (à calibrer) | Opérateurs, par ordre de préférence |
| --- | --- | --- | --- |
| `ID_DRIFT` | Similarité d’identité sous le seuil sur ≥ 1 s | cos < 0,80 | `trim_continue` si la dérive est tardive ; sinon `regenerate_unit` avec un autre package |
| `ID_SWAP` | Assignation hongroise contradictoire avec le placement attendu | — | `regenerate_unit` |
| `MISSING_ENTITY` | Personnage attendu absent de toutes les pistes | — | `regenerate_shot` |
| `EXTRA_ENTITY` | Piste sans correspondance avec un score élevé de « personnage » | conf > 0,6 | `edit` (« remove … ») |
| `OUTFIT_MISMATCH` | Juge VLM sur `wears` | conf > 0,7 | `edit` |
| `CONTRACT_VIOLATION` | Juge VLM ou mesure sur un prédicat | conf > 0,7 | `edit` |
| `PROP_WRONG` | Grounding DINO + juge | conf > 0,7 | `edit` |
| `SPATIAL_MISMATCH` | Positions relatives (profondeur + boîtes) contraires au placement | — | `regenerate_shot` avec plaque |
| `DIALOGUE_MISMATCH` | Distance d’édition normalisée | > 0,15 | `redub` ; sinon `regenerate_shot` |
| `WRONG_SPEAKER` | Locuteur pyannote ≠ locuteur attendu | — | `redub` |
| `LIPSYNC_OFFSET` | Décalage audio-vidéo mesuré (phase 2) | > 120 ms | `redub` |
| `STYLE_DRIFT` | Similarité à l’ancre de style | cos < 0,75 | `regenerate_unit` |
| `COMPOSITE_LOOK` | Juge VLM : quelqu’un semble collé sur son décor (trait, lumière, fond flou ; ST-40) | conf > 0,7 | `regenerate_unit` |
| `CONTINUITY_BREAK` | Juge VLM, deux images par seconde : ce que disent la fiche (mains, objets, meubles, lumière, ordre du geste) et les plans voisins (ST-47) ; les vêtements restent `OUTFIT_MISMATCH` | conf > 0,7 | `edit`, puis `regenerate_shot` |
| `INTENT_MISMATCH` | Juge VLM sur `intent` | conf > 0,7 | `edit` |
| `ARTIFACT` | Juge VLM (membres, morphing, texte illisible) | conf > 0,8 | `edit` ; sinon `regenerate_shot` |
| `DURATION_MISMATCH` | Sonde FFmpeg | > 0,5 s | découpe au montage |

### Planificateur de réparation

```python
def plan_repair(take, defects, caps, outcomes, budget_left) -> RepairPlan:
    blocking = [d for d in defects if d.severity in ("high", "blocker") and d.confidence >= THRESH[d.code]]
    if not blocking:
        return RepairPlan(take_id=take.id, steps=[RepairStep(operator="accept", ...)])
    steps = []
    for group in group_by_preferred_operator(blocking):          # une édition peut corriger plusieurs défauts
        options = [op for op in OPERATORS_FOR[group.codes] if caps.supports(op)]
        best = min(options, key=lambda op: expected_cost(op, take) / max(outcomes.success_rate(op, group.codes, caps.model), 0.05))
        steps.append(RepairStep(operator=best, defect_codes=group.codes,
                                instruction=edit_writer(group) if best == "edit" else "",
                                expected_cost_usd=expected_cost(best, take),
                                predicted_success=outcomes.success_rate(best, group.codes, caps.model)))
    if sum(s.expected_cost_usd for s in steps) > budget_left or take.repair_depth >= MAX_REPAIR_DEPTH:
        return escalate_to_human(take, defects)                  # file de revue
    return RepairPlan(take_id=take.id, steps=steps)
```

- `MAX_REPAIR_DEPTH = 2` et `MAX_TAKES_PER_UNIT = 4` au départ (à calibrer).
- `success_rate` vaut 0,5 tant qu’il y a moins de 10 observations, puis la moyenne bayésienne (Beta(1,1)) des résultats.
- Une instruction d’édition est courte, décrit un seul changement et se termine par « Change nothing else. »
- `trim_continue` : couper la prise au dernier instant sain (courbe de dérive), extraire la dernière image, normaliser, puis `build_continue` pour la durée manquante (≥ 4 s, contrainte du fournisseur).
- Chaque réparation crée une nouvelle `Take` dont `parent_take_id` pointe vers la source, et repasse dans la perception.

### Calibration et apprentissage (phase 2-3)

- Chaque verdict humain sur une prise donne une paire (`take_confidence`, accepté ou non). Une régression isotone recalibre `take_confidence` chaque nuit, dès 30 décisions et si elle réduit l’écart mesuré sur des clips non vus (ADR 0019 ; page « Qualité », S18).
- Seuil d’envoi en revue : `take_confidence < 0,85` (à calibrer), plus 10 % d’audit aléatoire parmi les prises au-dessus.
- La tête d’identité (perte triplet sur crops approuvés et rejetés) est ré-entraînée chaque semaine dès 200 crops labellisés par personnage, univers par univers, et n’est utilisée que si elle sépare mieux que le centroïde sur des clips mis de côté (tables `identity_figures`, `identity_heads`, ADR 0019).
- Chaque modèle de vidéo filme les mêmes six plans d’essai (`config/evals/canaries.yaml`), jugés avec les questions de la production : un modèle ajouté à `config/capabilities.yaml` est essayé la nuit suivante sans code, dans la limite du montant qu’une personne autorise et si son prix est proche, et prend la main sur les types de plans qu’il réussit nettement mieux à un prix proche (ADR 0020).
- Garde-fou de dérive : une image approuvée n’entre dans la capsule que si sa similarité au centroïde des ancres dépasse 0,85 ; les ancres ne sont jamais remplacées automatiquement.

## 16. API backend

L’API FastAPI est fine : chaque route appelle une fonction de `studio_core` ou démarre ou signale un workflow Temporal. Toutes les routes sont préfixées par `/api/v1`, renvoient du JSON typé par Pydantic, et l’OpenAPI génère le client TypeScript.

| Méthode | Chemin | Rôle |
| --- | --- | --- |
| GET, POST | `/universes` | Lister, créer un univers |
| GET, PATCH | `/universes/{id}` | Lire, modifier bible et style (personne seulement) |
| GET, POST | `/universes/{id}/entities` | Lister (filtre `kind`), créer une entité via change set |
| GET | `/entities/{id}` | Golden record avec provenance par attribut |
| GET | `/entities/{id}/state?episode=&scene=&beat=&branch=` | État projeté à un instant de l’histoire |
| GET | `/entities/{id}/history` | Événements de l’entité, du plus récent au plus ancien |
| GET, POST | `/entities/{id}/capsule` | Items de capsule ; ajouter une référence (statut `candidate`) |
| POST | `/capsule-items/{id}/approve` | Approuver, marquer ancre (`is_anchor`) ; humain seulement : un jeton d’agent (claim `act`) reçoit 403 (L1-08) |
| GET | `/universes/{id}/events?branch=&subject=&episode=&from_pos=&to_pos=` | Requête du ledger, paginée par `seq` |
| GET, PUT | `/universes/{id}/rules` | Règles de lint (YAML) |
| GET | `/universes/{id}/story` | La carte de l’histoire : épisodes, fils, qui est là, ce qui change, versions de capsule (M7-04) |
| GET, POST | `/change-sets` | Lister (filtre `status`), proposer |
| GET | `/change-sets/{id}/diff` | Ce qu’il change au canon, à côté de ce qui était vrai jusque-là (M7-04) |
| POST | `/change-sets/{id}/approve`, `/reject` | Décision humaine |
| GET, POST | `/series/{id}/episodes` | Lister, créer un épisode (crée la branche `ep-<n>`) |
| GET | `/episodes/{id}` | Épisode, statut, budget, `StoryIR` |
| POST | `/episodes/{id}/build` | Démarrer `EpisodeBuildWorkflow` |
| POST | `/episodes/{id}/gates/{gate}` | Signal de porte : `script`, `animatic`, `final` avec `{decision, notes}` |
| POST | `/episodes/{id}/cancel` | Annuler le workflow |
| GET | `/episodes/{id}/shots` | Plans avec statut, prise retenue, contrat |
| PATCH | `/shots/{id}` | Modifier un plan (crée une nouvelle version d’IR, invalide les descendants) |
| GET | `/shots/{id}/takes` | Prises avec QC, défauts, coût, lignage |
| GET | `/takes/{id}` | Détail d’une prise : requête exacte, références, sorties |
| POST | `/takes/{id}/notes` | Note datée sur l’image (`t_ms, x, y, text`) → défaut manuel → réparation |
| GET | `/review-queue` | Items en attente, triés par priorité puis ancienneté |
| POST | `/reviews` | Verdict `{item_type, item_id, verdict, reasons[], note}` |
| POST | `/assets/uploads` | URL présignée d’upload ; le hash est vérifié à la finalisation |
| POST | `/assets/uploads/{id}/complete` | Finaliser, dédupliquer par SHA-256 |
| GET | `/assets/{id}/url` | URL présignée de lecture |
| GET, POST | `/entities/{id}/stage` | Plateau d’un lieu et plans filmés là ; en créer un |
| GET, PUT | `/stages/{id}` | Stage, marques, caméras |
| POST | `/stages/{id}/plates` | Enregistrer une plaque rendue par le navigateur |
| POST | `/chat` | Message au showrunner ; réponse en SSE |
| GET | `/stream?episode_id=` | SSE : progression des workflows, nouvelles prises, items de revue |
| GET | `/costs?since=&universe_id=` | Ce que dit `cost_ledger` depuis une date : par jour, espace, modèle, épisode, exploration, personnage ou lieu ; chaque répartition fait le même total, celui du registre |
| GET | `/learning` | Ce que valent les vérifications du studio : calibration avant et après, bons du premier coup, audits (ADR 0019) |
| POST | `/learning/run` | Relire les décisions tout de suite, sans attendre la nuit (une personne) |
| GET | `/model-trials` | Ce que vaut chaque modèle de vidéo : essais, clips gardés du premier coup, qui filme quel type de plan (ADR 0020) |
| POST | `/model-trials/estimate`, `/model-trials` | Prix puis lancement des plans d’essai pour les modèles choisis (une personne) |
| PUT | `/model-trials/night` | Ce que la nuit peut dépenser en essais ; `null` : rien (une personne) |
| GET | `/health` | Base, stockage, Temporal, fournisseurs configurés |

### Routes ajoutées par la révision 2

| Méthode | Chemin | Rôle | Ticket |
| --- | --- | --- | --- |
| GET | `/capabilities?kind=` | Modèles disponibles, paramètres réglables, limites, formule de coût | M3-11 |
| GET | `/budget?universe_id=&episode_id=` | Dépensé et réservé aujourd’hui (Lab, global), budget de l’épisode | M3-10 |
| POST | `/universes/demo` | Importer l’univers de démonstration depuis l’interface | L2-10 |
| POST | `/universes/{id}/drafts` | Créer un brouillon d’entité `{kind, name?}` → slug provisoire, profil révision 1 | L1-02 |
| GET | `/universes/{id}/entities?lifecycle=&kind=&q=&tag=` | Filtres ajoutés ; chaque entité porte `lifecycle`, vignette, tags | L1-02 |
| PATCH | `/entities/{id}` | Brouillon seulement : nom, slug, tags, vignette | L1-02 |
| GET, POST | `/entities/{id}/profile` | Révisions du profil ; ajouter une révision | L1-02 |
| POST | `/entities/{id}/archive` | Archiver un brouillon (libère son slug) | L1-02 |
| POST | `/entities/{id}/canonize` | Construire et proposer le change set d’entrée au canon `{branch, story_pos? | at?}` (`at` : un `StoryTime`) → `{change_set, manifest, gaps}` (approbation par la route existante ; idempotent tant que la proposition est en attente) | L1-10 |
| GET | `/entities/{id}/canonize` | Dernière proposition d’entrée au canon de l’entité (change set, manifeste, manques), ou `null` | L1-10 |
| POST | `/entities/{id}/capsule/build/estimate` | Coût de la vérification (images à mesurer par l’embedder, portée `lab`), plafonds, `requires_confirmation` | L1-08 |
| POST | `/entities/{id}/capsule/build` | Vérifier la capsule `{confirm_usd}` : liste de contrôle (`config/capsules.yaml`), cohérence de chaque item approuvé face aux ancres, éléments manquants, manifeste (asset JSON, aperçu non canonique) | L1-08 |
| POST | `/entities/{id}/capsule/promote` | Promouvoir plusieurs sorties de planche `{output_ids}` (50 au plus) en références candidates | L1-08 |
| GET | `/capsule-items?universe_id=&cursor=` | S16, Références : candidates en attente, avec leur entité, ses ancres et le seuil d’identité | L1-08 |
| GET | `/entities/{id}/capsule/versions` | Versions publiées de la capsule (références, moment d’entrée en vigueur), ce que les références validées depuis y changeraient, proposition en attente | L2-05 |
| POST | `/entities/{id}/capsule/versions` | Proposer les références approuvées comme version suivante `{at, branch}` : un change set d’une ligne, qui attend l’approbation d’une personne | L2-05 |
| POST | `/entities/{id}/capsule/versions/{version}/restore` | Remettre les références de travail comme dans cette version (personne seulement) ; le canon ne change pas | L2-05 |
| PATCH | `/capsule-items/{id}` | Tags, `attrs` (champ par champ), angle, tenue | L1-08 |
| GET | `/mentions?universe_id=&q=&kinds=` | Suggestions `@` : id, nom, type, vignette, lifecycle, `capsule_version` (le sceau, L1-10) (20 max, préfixe et similarité) | U1-06 |
| GET, POST | `/universes/{id}/explorations` | Lister, créer une exploration (crée le brouillon d’entité pour `character`, `location`, `prop`, `outfit`) | L1-03 |
| GET, PATCH | `/explorations/{id}` | Titre, mode, enveloppe, références épinglées, archivage ; `brief` et `step` du parcours (L1-07) | L1-03 |
| POST | `/references/plan` | Références proposées pour un `PromptDoc` (+ préréglage caméra, tenue, back end) avec raisons | L1-04 |
| GET | `/references/camera-presets` | Préréglages caméra du planificateur (`config/lab_presets.yaml`), le défaut d’abord | L1-04 |
| POST | `/generations/estimate` | `{spec_draft}` → coût, détail, budgets restants, `requires_confirmation` | L1-03 |
| POST | `/generations` | Lancer `{exploration_id | unit_id, spec_draft, prompt_doc, confirm_usd}` → 202 ; `Idempotency-Key` obligatoire | L1-03 |
| GET | `/generations?universe_id=&exploration_id=&entity_id=&media=&state=&status=&backend_id=&cursor=` | Fil de la galerie (générations avec sorties ; `state` filtre les sorties, `status` les générations) | L1-03 |
| GET | `/generations/{id}` | Détail : spec, requête exacte, hash, références, coût, lignage | L1-03 |
| POST | `/generations/{id}/cancel` | Annuler ; libère la réservation si non soumis | L1-03 |
| PATCH | `/generation-outputs/{id}` | `state` (kept, rejected), `rating`, `tags`, `note` ; `suggested_tags`, `attrs` (L1-07) | L1-03 |
| GET | `/generation-outputs/{id}/lineage` | Graphe de lignage : sources, dérivées, entités et versions de capsule qui utilisent chaque média | L2-05 |
| POST | `/generation-outputs/{id}/promote` | Devenir référence candidate `{entity_id, role, attrs, outfit_slug?}` | L1-08 |
| POST | `/explorations/{id}/character-sheet/estimate` | Ensembles disponibles (cases, case libre), coût par ensemble et total, plafonds ; le concept est requis | L1-07 |
| POST | `/explorations/{id}/character-sheet` | Lancer une planche `{sets[{key, extra[], only[]}], backend_id, confirm_usd}` (`only` : les cases à refaire, L1-08) → 202, un ensemble après l’autre ; `Idempotency-Key` obligatoire | L1-07 |
| POST | `/character-sheets/{id}/{pause,resume,cancel}` | Signal au workflow de la planche (la pause vaut entre deux ensembles) | L1-07 |
| POST | `/explorations/{id}/concept` | Choisir le concept `{output_id}` : vignette du brouillon, référence candidate, `concept_asset_id` | L1-07 |
| POST | `/explorations/{id}/voice` | Choisir la voix `{output_id, entity_id?}` (toute voix entendue ici ; `entity_id` donne à qui, depuis un studio ouvert pour personne) : référence `voice` approuvée, la voix précédente retirée ; humain seulement (403 pour un agent) | L1-09, L2-07 |
| GET | `/voices`, `/universes/{id}/voices` | Les voix prêtes des modèles configurés (genre, âge, timbres) ; les personnages qui ont une voix, et leur son | L2-07 |
| POST | `/explorations/{id}/lines/estimate`, `/explorations/{id}/lines` | Faire parler des voix : la même réplique par quatre voix au plus (`audition`) ou un dialogue (`dialogue`). Une génération par réplique, prix d’abord ; `group_id` + `index` redisent une seule réplique à sa place | L2-07 |
| POST | `/assist/voice-dialogue` | Claude écrit un échange entre deux voix (2 à 12 répliques) : une proposition | L2-07 |
| POST | `/generation-outputs/bulk` | Édition groupée `{output_ids, add_tags, remove_tags, attrs, state}` (200 sorties au plus) | L1-07 |
| GET | `/universes/{id}/gallery` | Tout ce qu’un univers a produit : `entity_id`, `media`, `state`, `use` (`free`, `proposed`, `reference`), `backend_id`, `cost_min`, `cost_max`, `since`, `until`, `q` ; total et modèles sur la première page | L2-11 |
| POST | `/gallery/similar/estimate`, `/gallery/similar` | « Plus comme celle-ci » `{output_id, confirm_usd}` : par l’image si un embedder est configuré (images à lire, prix), sinon par les mots, gratuit | L2-11 |
| GET, POST, DELETE | `/universes/{id}/saved-filters`, `/saved-filters/{id}` | Filtres enregistrés `{name, filters}` ; 409 si le nom est pris | L2-11 |
| POST | `/assist/structure-profile`, `/assist/improve-prompt`, `/assist/suggest-tags`, `/assist/voice-brief` | Actions Claude ponctuelles, réponse typée (FakeLLM en test) | L1-05 |
| POST | `/assist/style-directions`, `/assist/style-guide` | Quatre styles pour l’univers, un axe chacun (trait, couleurs, lumière, matière), et le guide écrit à partir des images choisies : des propositions, rien n’est enregistré | L2-06 |
| PUT | `/universes/{id}/style` | Adopter le style officiel : une à trois images dans l’ordre `{anchors, guide}` (personne seulement) | L2-06 |
| POST | `/assist/estimate` | Coût d’une action Claude avant lancement (un essai, et le pire cas), plafonds, confirmation ; Claude n’est pas appelé | L1-05 |
| POST | `/chat/estimate` | Coût d’un tour du panneau Claude (images de la sélection comprises), plafonds, confirmation ; Claude n’est pas appelé | L1-12 |
| POST | `/chat` | Un tour : `{universe_id, workspace, exploration_id?, mode, message: PromptDoc, selection: [{kind, id}], confirm_usd}` ; SSE `message` (celui de la personne), `status`, `message` (la réponse et ses cartes) ou `error` (RFC 9457), puis `done`. Lab seulement en v1 | L1-12 |
| GET | `/chat/messages?universe_id=&workspace=&exploration_id=&limit=` | Conversation d’une exploration (ou de la bibliothèque), la plus ancienne d’abord ; carte de génération avec son estimation du moment | L1-12 |
| POST | `/chat/messages/{id}/cards/{index}/launch` | « Lancer » une carte de génération `{confirm_usd}` : une génération par variante, sur les specs affichées ; `Idempotency-Key` obligatoire, 409 si déjà lancée | L1-12 |
| POST | `/workflows/{id}/signal` | `pause`, `resume`, `cancel`, `amend`, `replace_reference`, `regenerate`, `set_mode` | L2-09 |
| GET | `/generation-units/{id}` | Un clip tel qu’il serait généré maintenant : demande exacte, références et raisons, problèmes, prix | M4-04 |
| PUT | `/generation-units/{id}/reference-overrides` | Surcharges manuelles du package de références `{overrides[]}` ; seul ce clip est recompilé | M4-04 |
| GET | `/takes/{id}/reading` | Ce que le studio a lu dans une prise, sur le temps du clip : plans, ressemblance de chacun, contrôles | M7-03 |
| GET | `/generation-units/{id}/lab-videos` | Les vidéos du Lab que ce clip peut prendre, et pourquoi les autres non ; prix du contrôle | M7-03 |
| POST | `/takes/adopt` | Adopter une génération du Lab comme prise `{unit_id, generation_id, confirm_usd}` | M7-03 |
| GET | `/distribution` | Les réseaux et leurs règles, les services qui envoient, ce qui reste de leur quota, les comptes | D-03 |
| POST | `/distribution/accounts/check` | Relire maintenant les comptes connectés chez un service `{service?}` | D-03 |
| POST | `/distribution/webhooks/zernio` | Messages signés de Zernio ; sans session, rien n’est lu avant la signature | D-04 |
| GET, POST | `/episodes/{id}/distribution` | Les fichiers qui peuvent partir, les cartes, les comptes sans carte ; `POST` prépare une carte par compte connecté | D-07 |
| POST | `/episodes/{id}/publications` | Une carte de plus `{account_id, file_key, again}` | D-07 |
| POST | `/episodes/{id}/distribution/wide` | Préparer la version 16:9 (gratuit) | D-02, D-07 |
| POST | `/episodes/{id}/distribution/texts/estimate`, `/episodes/{id}/distribution/texts` | Les textes par Claude : le prix, puis l’écriture dans les cartes non confirmées ; `Idempotency-Key` | D-07 |
| POST | `/episodes/{id}/distribution/send` | La confirmation d’une personne `{cards: [{id, fingerprint}]}` : 409 si une carte n’est plus celle qui a été lue | D-06, D-07 |
| PATCH, DELETE | `/publications/{id}` | Changer une carte (elle redevient un brouillon) ; ne pas diffuser ici | D-07 |
| POST | `/publications/{id}/cancel`, `/retry`, `/resolve` | Annuler avant le départ ; renvoyer un seul réseau ; dire si c’est en ligne `{online, url?}` (personne seulement) | D-06, D-07 |
| GET | `/publications/{id}/events` | Le journal d’un envoi | D-07 |
| GET, PUT | `/episodes/{id}/film-edit` | La table de montage ; `PUT` garde le brouillon `{edit, revision}` : 409 `stale_revision` si une copie plus récente existe (personne seulement) | TM-01 |
| GET | `/episodes/{id}/film-edit/versions/{n}` | Une version antérieure, posée sur la table | TM-01 |
| POST | `/episodes/{id}/film-edit/clear`, `/episodes/{id}/film-edit/use` | Jeter le brouillon ; en faire le film de l’épisode (personne seulement) | TM-01 |
| GET | `/stream?universe_id=` | SSE étendu au Lab : `generation.updated`, `output.added`, `entity.updated`, `job.progress`, `autopilot.stopped` | U1-05 |

La route `/chat` (existante) reçoit `{workspace, exploration_id?, episode_id?, selection, mode}`. La route `POST /universes/{id}/entities` (création canonique directe) reste disponible pour l’import et les scripts. L’interface passe par le brouillon puis par l’entrée au canon.

### Conventions

- Erreurs au format RFC 9457 (`application/problem+json`) avec un `code` stable (`budget_exceeded`, `change_set_conflict`, `invalid_ir`).
- Pagination par curseur (`cursor`, `limit` ≤ 200).
- Toute mutation accepte un en-tête `Idempotency-Key`.
- Les événements SSE ont un type (`take.updated`, `publication.updated`, `review.added`, `workflow.progress`, `chat.delta`) et un payload typé exporté dans `ts-types`.

## 17. Expérience utilisateur et interface

L’interface n’est pas une couche de présentation : c’est l’endroit où le créateur pense, essaie et décide. Elle fixe des exigences au backend, qui en découlent toutes : brouillons, générations universelles, mentions par identifiant, coût estimé, interruptions, provenance.

- Chaque écran de cette section a un ticket en section 20.
- Les maquettes visuelles sont dans [`docs/ux/wireframes.html`](ux/wireframes.html).
- Les maquettes filaires ci-dessous sont la référence pour l’agent de code.

### 17.1 Principes d’expérience

1. **Voir avant de lire.** Tout objet créatif s’affiche avec sa vignette au vrai ratio, un aperçu agrandi et un lecteur intégré. Le JSON n’apparaît que dans l’inspecteur, onglet « Avancé ».
2. **Rien n’est perdu.** Chaque génération, révision de profil ou version de capsule reste consultable et restaurable comme brouillon. « Rejeter » masque, ne supprime pas.
3. **Claude est toujours là, et sait de quoi on parle.** Le panneau de droite est permanent ; la sélection courante (images, zone, plan, entité) est son contexte, affiché en vignettes.
4. **Le coût avant la dépense.** Chaque bouton payant affiche son estimation (« Générer · ≈ 0,16 $ ») ; le budget du jour est visible en permanence.
5. **Guidé mais jamais enfermé.** Les parcours (nouveau personnage, nouvel épisode) sont des vues ordonnées sur des objets ordinaires. On peut sauter une étape, revenir, quitter et reprendre ; tout est enregistré au fil de l’eau.
6. **Le statut se lit d’un coup d’œil.** Badge de cycle de vie, état du job et origine (Claude ou humain, auto ou manuel) ont chacun un code visuel unique et constant (17.4).
7. **Le clavier pour les décisions répétitives.** Garder, rejeter, comparer, approuver et naviguer se font sans souris.
8. **Le Lab n’a pas peur.** L’expérimentation est libre et sans conséquence sur le canon. L’interface le rappelle par la couleur et les badges, sans boîtes de dialogue inutiles.

### 17.2 Architecture de l’information

```text
Studio
├── Accueil                         /
├── Creative Lab                    /u/[u]/lab                     explorations récentes, « Nouveau… »
│   └── Exploration                 /u/[u]/lab/[exploration]       compositeur + galerie + inspecteur
│       └── Parcours guidé          …/[exploration]?step=<étape>   nouveau personnage, lieu, accessoire
├── Bibliothèque                    /u/[u]/library?kind=&lifecycle=&tag=
│   ├── Fiche d’entité              /u/[u]/library/[entity]        onglets : Identité · Références ·
│   │                                                              Versions · Voix · État dans le temps ·
│   │                                                              Historique · Utilisations
│   └── Galerie globale             /u/[u]/library/gallery         toutes les sorties, filtres, similarité
├── World Engine                    /u/[u]/world                   canon par type, histoire,
│                                                                  règles, bible et direction artistique
├── Production                      /u/[u]/production              séries et épisodes
│   ├── Épisode                     /e/[episode]                   Script · Storyboard · Génération ·
│   │                                                              Montage · Export
│   └── Plan                        /e/[episode]/shot/[shot]       prises, références, défauts, lignage
├── Validation                      /inbox?tab=                    Références · Canon · Prises · Portes ·
│                                                                  Arrêts Autopilot
├── Qualité                         /quality                       ce que valent les vérifications, ce que le studio a appris
└── Coûts                           /costs                         par jour, espace, modèle, épisode
```

Redirections permanentes depuis les routes de M2-05 et du plan initial :

- `/u/[u]/canon` et `/u/[u]/canon/[entity]` → bibliothèque ;
- `/review` → `/inbox?tab=takes` ;
- `/change-sets` → `/inbox?tab=canon` ;
- `/u/[u]/story` et `/u/[u]/rules` → onglets de World Engine.

### 17.3 Cadre permanent

```text
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ ◆ Moon Laundromat ▾   ⌕ Rechercher ou créer  ⌘K        ∿ 3 en cours   Reste 25,80 $   ◯ │
├────────┬─────────────────────────────────────────────────────────────┬───────────────────┤
│   ⌂    │ ← Arthur Penn   ✓ Idée — ✓ Concepts — ● Planche — Voix — Canon│ ✦ Claude · Lab   │
│Accueil │ [Images] Étiquettes  Références                              │ Director|Copilot| │
│   ⚗    │ ┌──────────────────┐  Vues                                  │ Contexte : ▣ ▣ +1 │
│  Lab   │ │                  │  ▣✓ ▣✓ ▣  ▣✓                           │───────────────────│
│   ◎    │ │ IMAGE CHOISIE    │  ▣  ▣                                  │ Toi : compare-les │
│ World  │ │ en grand         │  Expressions                           │ Claude : le 2     │
│   ▦    │ │                  │  ▣✓ ▣  ▣  ▣                            │ tient mieux…      │
│ Biblio.│ └──────────────────┘                                         │ ┌───────────────┐ │
│   ▶    │ [✓ Valider] [↻ Refaire ≈0,16 $]                              │ │3 variantes    │ │
│  Prod. │                                                              │ │≈0,48 $ [Lancer]│ │
│   ✓ 5  ├──────────────────────────────────────────────────────────────┤ └───────────────┘ │
│   $    │ 7 images validées sur 12 · reste…          [Passer à la voix →]│ @… Message  ⌘↵   │
└────────┴──────────────────────────────────────────────────────────────┴───────────────────┘
```

| Élément | Comportement |
| --- | --- |
| Navigation | Cinq espaces (Accueil, Creative Lab, World Engine, Bibliothèque, Production), puis À valider (avec son nombre), Qualité et Coûts au pied. Une colonne de 92 px, icône et libellé toujours visibles. `G` puis `L/B/W/P/V/C` pour y aller. |
| Barre du haut | Sélecteur d’univers (et « Nouvel univers »). « Rechercher ou créer » ouvre la palette ⌘K. « Activité » : ce qui est en cours, un clic ouvre la liste. Budget : ce qui reste du plafond le plus proche, un clic détaille. |
| Panneau Claude | Redimensionnable, repliable (⌘J), replié de lui-même là où Claude ne répond pas (Coûts, À valider…). Le sélecteur de mode y est, pour le contexte affiché. Le contexte est ce qui est à l’écran (image sur la scène, case ouverte, entité de la fiche) tant que rien n’est sélectionné ; des suggestions en découlent (« Change sa veste », « Anime cette image ») et le résultat d’une carte lancée s’y affiche. Vignettes de contexte supprimables. Cartes : proposition, génération chiffrée, diff de canon, comparaison, arrêt d’Autopilot. Historique par exploration ou épisode. |
| Barre du parcours | Au pied d’un parcours guidé : ce qui est fait, ce qui reste, et **un** bouton, l’action suivante (`lib/journey-next.ts`). Aucun autre bouton « Continuer » dans les étapes. |
| Activité | Liste ouverte depuis la barre du haut, sinon absente : progression en direct (SSE), coût estimé puis réel, pause et annulation, lien vers le résultat. Un échec affiche la raison lisible et les actions possibles (« Reformuler », « Changer de modèle »), sur l’image concernée aussi. |
| Visionneuse | Plein écran sur toute vignette (`Espace`) : zoom et déplacement ; lecteur vidéo image par image ; outil de zone ; panneau d’informations (prompt, références, modèle, coût, lignage) ; flèches pour naviguer. |
| Notifications | Toasts courts, plus une entrée dans la boîte de validation pour tout ce qui attend une décision. |

### 17.4 Langage visuel et états

| Concept | Code visuel (constant partout) |
| --- | --- |
| `draft` | Badge gris « Brouillon », bord pointillé, icône crayon |
| `candidate` | Badge ambre « Candidat », icône sablier |
| `approved` | Badge vert « Approuvé », coche |
| `canonical` | Badge indigo « Canon », sceau ; seul état qui montre la version de capsule (« v2 ») |
| `archived` | Grisé, masqué par défaut |
| Référence temporaire | Bord hachuré, icône horloge, mention « cette génération » ou « épinglée » |
| Origine automatique | Liseré violet et étiquette « auto » (planificateur, Claude) ; « manuel » en blanc |
| Proposition de Claude | Tout ce que Claude propose est violet : cartes, tags suggérés en pointillé avec ✓/✗, références auto |
| Tag descriptif | Chip gris `# écharpe rouge` ; tag suggéré : chip violet pointillé |
| Métadonnée structurée | Ligne `clé : valeur` avec contrôle dédié (boussole pour l’angle, liste pour l’expression ou la tenue) |
| Mention | Pastille avec avatar, nom et badge de cycle de vie miniature ; survol : carte d’identité |
| Coût | Chip ambre « ≈ 0,16 $ » avant ; « 0,16 $ » neutre après règlement |
| Job | Squelette (en file) · barre animée et % (en cours) · vignette (terminé) · rouge et raison (échec) · ambre (budget) |
| Score de cohérence | Jauge discrète sous la vignette (cosinus face aux ancres) ; rouge sous `lab_identity_min` |

- **Thème et accessibilité.** Thème sombre neutre, accent violet réservé à Claude, contraste AA, focus visible.
- **Typographie et vignettes.** Inter embarquée. Les vignettes respectent le ratio réel du média (9:16, 1:1, 16:9) dans une grille en maçonnerie.

### 17.5 Écrans et fonctionnalités

| ID | Écran | Route | Fonctionnalités | Ticket |
| --- | --- | --- | --- | --- |
| S1 | Accueil | `/` | Reprendre (dernières explorations et épisodes), générations récentes, à valider, budget du jour, actions rapides (Nouveau personnage, Nouvelle exploration, Nouvel épisode) ; studio vide : parcours de démarrage | L2-10 |
| S2 | Démarrage | `/welcome` | Créer un univers (nom, format, direction artistique avec images de style) ou importer l’univers de démo | L2-10 |
| S3 | Lab · explorations | `/u/[u]/lab` | Grille des explorations (couverture, type, nb de générations, coût, date), filtres, « Nouveau… » (personnage, lieu, accessoire, tenue, voix, scène, style, libre) | L1-06 |
| S4 | Lab · exploration | `/u/[u]/lab/[x]` | Compositeur (prompt avec mentions, modèle et paramètres, nombre, plateau de références auto, manuelles et temporaires, coût estimé). Galerie groupée par génération (prompt, modèle, coût, état) ; actions par sortie : garder, rejeter, variation, modifier une zone, comparer, promouvoir en référence, ouvrir dans la visionneuse. Inspecteur : spec, requête exacte, hash, lignage. | L1-06 |
| S5 | Parcours guidé (personnage, lieu, accessoire) | `/u/[u]/lab/[x]?step=` | Quatre ou cinq phases cliquables (Idée, Concepts, Planche, Voix, Canon) et leurs vues, barre de l’action suivante (ST-21), même compositeur et même galerie, panneaux propres à l’étape (profil structuré, planche, tags, références, voix, capsule, canon) | L1-07 à L1-10, L2-01 |
| S6 | Visionneuse | superposition | Zoom, lecteur image par image, outil de zone (rectangle, lasso), consigne, panneau d’infos, navigation, comparer avec… | U1-04, L2-03 |
| S7 | Comparaison | superposition | 2 à 4 sorties côte à côte, zoom et lecture synchronisés, volet A/B, différences de prompt, de références et de paramètres, score d’identité, actions par colonne | L1-07, L2-04 |
| S8 | Bibliothèque | `/u/[u]/library` | Grille d’entités par type (personnages, lieux, accessoires, tenues, voix), vignette héroïque, badge, tags, filtres, recherche, « Nouveau… » | U1-07 |
| S9 | Fiche d’entité | `/u/[u]/library/[e]` | Identité (héros, profil, noyau et surface, palette, tags, cycle de vie, actions). Références (planche par rôle : vues avec boussole, expressions, tenues, poses, détails, mouvement, négatifs ; approuver, rejeter, ancre, éditer les métadonnées). Versions (profils, capsules v1↔v2). Voix. État dans le temps et Historique (M2-05). Utilisations (épisodes et plans). « Expérimenter dans le Lab ». | U1-07, L1-08, L2-05 |
| S10 | Studio de voix | onglet Voix / exploration `voice` | Bibliothèque de voix du fournisseur filtrée, conception depuis une description, répliques de test (suggérées par Claude), comparaison, dialogue à deux voix, choix | L1-09, L2-07 |
| S11 | Galerie globale | `/u/[u]/library/gallery` | Toutes les sorties ; filtres par entité mentionnée, modèle, état, cycle de vie, coût, date ; « plus comme celle-ci » ; actions groupées | L2-11 |
| S12 | Univers | `/u/[u]/world` | Carte de l’histoire, chronologie du canon (événements, versions de capsule), règles, bible et direction artistique (images de style, palette) | M7-04, L2-06 |
| S13 | Production | `/u/[u]/production` | Séries, épisodes (vignette, statut, budget, mode), « Nouvel épisode » | M5-08 |
| S14 | Épisode | `/e/[ep]` | Script (StoryIR éditable avec mentions, conflits de canon, porte 1). Storyboard (cartes de plan : image clé, caméra, contrat, plateau de références modifiable, coût estimé par unité, « Ouvrir dans le Lab », porte 2). Génération (unités et prises en direct, interruption, régénération). Montage (aperçu, porte 3). Export. Diffusion (une carte par compte, une confirmation, suivi). | M5-08, M7, M8, D-07 |
| S14 bis | Table de montage | `/e/[ep]/montage` | Le film joué en direct, ses pistes (image, voix, sons, titres), couper, rallonger, déplacer, retirer, dupliquer ; à gauche ce qui peut être ajouté (prises, médias, sons, titres), à droite les réglages de ce qui est choisi ; brouillon enregistré au fil du travail, versions, « Utiliser ce montage » | TM-01 à TM-06 |
| S15 | Plan | `/e/[ep]/shot/[s]` | Prises côte à côte, courbe de dérive, piste de défauts, notes par zone et temps, références utilisées et surcharges, requête exacte, adopter une génération du Lab | M7-02, M7-03 |
| S16 | Validation | `/inbox` | File unique, clavier d’abord : références candidates, change sets, prises, portes, arrêts d’Autopilot, envois arrêtés | M7-01 (références dès L1-08), D-07 |
| S17 | Coûts | `/costs` | Par jour, espace (Lab, production), modèle, épisode, exploration ; totaux identiques à `cost_ledger` | M7-05 |
| S18 | Qualité | `/quality` | Confiance du studio contre vos choix, avant et après correction ; bons du premier coup ; contrôles au hasard ; visages ; choix des références ; essais des modèles de vidéo | M9-04 à M9-07 |
| – | Comptes de diffusion | `/accounts` (menu du compte) | Chaque réseau, le compte exact, son état ; les étapes de branchement, une fois | D-03 |
| S18 | Panneau Claude | permanent | Chat SSE, contexte de sélection, cartes, mentions, historique | L1-12 |
| S19 | Tiroir de jobs | permanent | Progression, coût, pause, annulation, liens | U1-05 |
| S20 | Palette ⌘K et sélecteur `@` | global | Aller à, créer, mentionner, action ; vignettes | U1-06 |
| S21 | Galerie de composants | `/dev/ui` (dev) | Chaque composant dans chaque état, base des captures de non-régression | U1-01 |

### 17.6 Maquettes filaires

Version visuelle : [`docs/ux/wireframes.html`](ux/wireframes.html). Les schémas ci-dessous fixent la disposition et les actions.

**S1 — Accueil**

```text
┌ Bonsoir. Où en étions-nous ? ───────────────────────────────────────────────┐
│ [+ Nouveau personnage] [+ Nouvelle exploration] [+ Nouvel épisode]          │
├ Reprendre ──────────────────────────────────────────────────────────────────┤
│ ┌▣▣▣▣┐ Arthur (brouillon)   ┌▣▣▣▣┐ Café de nuit     ┌▶▶▶▶┐ Ép. 14 · storyboard │
│ └────┘ étape 7/14 · 1,20 $  └────┘ 12 générations   └────┘ porte 2 en attente │
├ À valider (5) ──────────────────┬ Budget ───────────────────────────────────┤
│ ▣ 4 références · Arthur  [Voir] │ Lab   ▰▰▱▱▱▱▱▱  4,20 / 30 $               │
│ ⇄ Change set · Mira tenue [Voir]│ Jour  ▰▰▰▱▱▱▱▱  18 / 150 $                │
│ ⚑ Autopilot arrêté · drift      │ Ép. 14 ▰▰▰▰▰▱▱▱  31 / 50 $                │
├ Générations récentes ───────────┴───────────────────────────────────────────┤
│ ▣ ▣ ▶ ▣ ▣ ♪ ▣ ▶ ▣ ▣   (survol : lecture ; clic : visionneuse)                │
└─────────────────────────────────────────────────────────────────────────────┘
```

**S4 — Exploration du Lab** (compositeur en haut, galerie au centre, inspecteur à droite du centre)

```text
┌ Café de nuit · scène · Copilot ─────────────────────────────── [⋯] [Archiver] ┐
│┌ Prompt ───────────────────────────────────────────────────────────────────┐ │
││ (@Arthur) et (@Mira) partagent un café au comptoir de (@Laverie), la nuit,│ │
││ néons verts, plan moyen, trois-quarts gauche                [✦ Améliorer]│ │
│├ Références ── auto ◆ manuel ◇ temporaire ⌚ ───────────────────────────────┤ │
││ ◆▣Arthur ancre ◆▣Arthur 3/4G ◆▣Mira ancre ◆▣Laverie nuit ⌚▣croquis [+ ][⟲]│ │
│├ Modèle ─────────────┬ Paramètres ─────────────────┬────────────────────────┤ │
││ Muse Image 2 ▾      │ Taille 832×1216 ▾ · Nb 4 ▾  │ ≈ 0,16 $  [Générer ⌘↵] │ │
│└─────────────────────┴─────────────────────────────┴────────────────────────┘ │
├ Galerie ─ [Toutes|Gardées|Rejetées] ─ trier: récent ▾ ─────┬ Inspecteur ──────┤
│ « (@Arthur) et (@Mira)… » · Muse Image 2 · 0,16 $ · 12:04  │ Sortie 2/4       │
│ ┌──┐┌──┐┌──┐┌──┐                                           │ ★★★★☆  [Garder]  │
│ │▣ ││▣★││▣ ││▣✕│  K garder · X rejeter · C comparer         │ Prompt envoyé ▸  │
│ └──┘└──┘└──┘└──┘  E zone · V variation · P promouvoir       │ Références (5) ▸ │
│ « … plan large » · Muse Video 2 · 6 s · 0,96 $ · 12:10     │ Paramètres ▸     │
│ ┌────────┐                                                 │ Hash a3f9…  ⧉    │
│ │ ▶ 0:06 │ ▰▰▰▰▱ 78 %                                       │ Lignage ▣→▣→▣    │
│ └────────┘                                                 │ [Ouvrir ⤢]       │
└────────────────────────────────────────────────────────────┴──────────────────┘
```

**S5 — Nouveau personnage : étape 3, Claude structure la description**

```text
┌ Nouveau personnage ──────────────────────────────────────────────────────────┐
│ Décrire · Structurer · Concepts · Comparer · Planche · Tags · Références    │
│ Voix · Capsule · Canon            (étapes cliquables, parcours non linéaire)│
├ Votre description ───────────────┬ Proposition de Claude (violet) ───────────┤
│ « Arthur, vieux veilleur de nuit │ Nom: Arthur Penn   [Arthur ▾ autres noms] │
│ de la laverie, voûté, gentil,    │ Logline: veilleur de nuit qui parle aux   │
│ pull trop grand moutarde… »      │ machines                                   │
│ Images importées: ▣ ▣  [+]       │ Noyau ─ silhouette: voûté, 1,68 m          │
│ Style: Moon Laundromat ▾         │         visage: rond, sourcils broussailleux│
│                                  │         palette: ■#C9A227 ■#3B4A5A ■#F2E8D5 │
│                                  │ Surface ─ tenue: pull moutarde, pantoufles │
│                                  │ Interdits: jamais de lunettes              │
│                                  │ Tags: #âgé #doux #nuit                     │
│                                  │ Prompt (EN) ▸           [diff ⇆] [✎]       │
│                                  │ [Appliquer] [Régénérer ≈0,01 $] [Ignorer]  │
└──────────────────────────────────┴───────────────────────────────────────────┘
```

**S5 — Étapes 4 et 5 : concepts et comparaison**

```text
┌ 4 · Concepts · Muse Image 2 · 4 × 832×1216 · ≈ 0,16 $ ─── [Générer 4 de plus] ┐
│ ┌────┐ ┌────┐ ┌────┐ ┌────┐                                                  │
│ │ ▣1 │ │ ▣2 │ │ ▣3 │ │ ▣4 │   ☐ sélection pour comparer (2 à 4)              │
│ │ ☑  │ │ ☑  │ │ ☐  │ │ ✕  │                                                  │
│ └────┘ └────┘ └────┘ └────┘                                                  │
├ 5 · Comparer (1 · 2) ─ zoom synchronisé ─ [A/B volet] ───────────────────────┤
│ ┌──────────────────┐ ┌──────────────────┐   Claude: « Le 2 respecte la       │
│ │       ▣1         │ │       ▣2         │   palette et la silhouette voûtée ; │
│ │                  │ │                  │   le 1 a des lunettes (interdit). » │
│ └──────────────────┘ └──────────────────┘                                    │
│ [Choisir ce concept] [Modifier…] [Variations] [Choisir ce concept] [Modifier…] │
│ Modifier : consigne globale ou ▭ zone sur l’image + « oreilles plus pointues »│
└──────────────────────────────────────────────────────────────────────────────┘
```

**S5 — Étapes 7 à 10 : planche, tags et métadonnées, validation des références**

```text
┌ 7 · Planche depuis le concept 2 ─────────────────────────────────────────────┐
│ ☑ Vues (6) ≈0,24 $  ☑ Expressions (6) ≈0,24 $  ☐ Poses (5)  ☐ Tenues  ☐ Mouv. │
│ Total ≈ 0,48 $                                            [Lancer la planche]  │
├ 10 · Références ── Vues ──────────────────────────────────────────────────────┤
│ ┌──┐ 0°  ┌──┐ 45° ┌──┐ 90° ┌──┐ 180° ┌──┐ -45° ┌──┐ -90°                    │
│ │▣ │ ✓   │▣ │ ✓   │▣ │ ?   │▣ │ ✓    │▣ │ ⚠0,71│▣ │ ✓                       │
│ └──┘ ⚓  └──┘     └──┘     └──┘      └──┘      └──┘                          │
│ ⚠ -45° s’écarte de l’identité (0,71 < 0,80) [Régénérer] [Garder quand même]   │
├ Sélection : ▣ 45° ────────────────────────────────────────────────────────────┤
│ Tags: #pull-moutarde #souriant  suggérés: ⋯#trois-quarts ✓✗ ⋯#nuit ✓✗          │
│ Métadonnées: angle ◔ 45° · expression: neutre ▾ · tenue: défaut ▾ · cadrage MS │
│ [A Approuver] [R Rejeter] [⚓ Ancre] [E Zone] [↻ Régénérer]                     │
└──────────────────────────────────────────────────────────────────────────────┘
```

**S5 — Étapes 12 et 13 : capsule et entrée au canon**

```text
┌ 12 · Identity Capsule · Arthur (brouillon) ──────────────────────────────────┐
│ Ancre ⚓▣   Vues ▣▣▣▣▣▣ (6/6 ✓)   Expressions ▣▣▣▣ (4/6)   Voix ♪ ✓          │
│ Couverture: ✓ face ✓ profils ✓ dos  ✗ expressions peur, surprise [Générer ≈0,08 $]│
│ Cohérence: 11 / 12 au-dessus du seuil · centroïde DINOv2 calculé               │
├ 13 · Entrée au canon ────────────────────────────────────────────────────────┤
│ Change set proposé sur main, à partir de: épisode 0 (fondateur) ▾             │
│ + EntityCreated  character · arthur · « Arthur Penn » · noyau (4 attributs)   │
│ + SurfaceAttributeSet  tenue = pull-moutarde                                   │
│ + CapsuleVersionPublished  v1 · 12 références · manifeste 7c1e…               │
│ Lint: ✓ aucun conflit · ⚠ nom proche de « Archie » (info)                      │
│                                      [Approuver et faire entrer au canon]      │
└──────────────────────────────────────────────────────────────────────────────┘
```

**S6 — Visionneuse avec outil de zone**

```text
┌ ◀  Sortie 2/4 · Arthur 45° ·  Muse Image 2  ·  0,04 $                 ✕  ▶ ┐
│ ┌──────────────────────────────────────────────┐ ┌ Infos ────────────────┐ │
│ │                                              │ │ Prompt ▸  Réfs (3) ▸  │ │
│ │            ┌ ─ ─ ─ ┐                          │ │ Params ▸  Lignage ▸   │ │
│ │              zone    ← rectangle / lasso     │ │ Tags #pull-moutarde   │ │
│ │            └ ─ ─ ─ ┘                          │ │ Score identité 0,86   │ │
│ │                                              │ └───────────────────────┘ │
│ └──────────────────────────────────────────────┘                           │
│ Consigne pour la zone: [ oreilles plus pointues, rien d’autre      ] ≈0,04 $ │
│ [Modifier la zone]  [Demander à Claude]  [Comparer avec…]  zoom 100 % ⊖ ⊕     │
│ Vidéo : ⏮ ◀| ▶ |▶ ⏭  0:02.13 / 0:06  ▁▂▃▅▇ intervalle [0:02–0:03] pour la zone│
└─────────────────────────────────────────────────────────────────────────────┘
```

**S8 — Bibliothèque**

```text
┌ Bibliothèque ─ [Personnages|Lieux|Accessoires|Tenues|Voix] ─ ⌕ ─ [+ Nouveau] ┐
│ Filtres: cycle ☑Canon ☑Approuvé ☑Candidat ☐Brouillon · tags ▾ · tri récent ▾ │
│ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐                                │
│ │  ▣   │ │  ▣   │ │  ▣   │ │ ┄▣┄  │ │ ┄▣┄  │                                │
│ │ Mira │ │ Gus  │ │Arthur│ │ Zoé  │ │ ???  │                                │
│ │⬢Canon│ │⬢Canon│ │⬢Canon│ │◷Cand.│ │✎Brou.│                                │
│ │v2 ·14│ │v1 ·9 │ │v1 ·12│ │ 6 réf│ │ 2 gen│                                │
│ └──────┘ └──────┘ └──────┘ └──────┘ └──────┘                                │
└─────────────────────────────────────────────────────────────────────────────┘
```

**S9 — Fiche d’entité, onglet Références**

```text
┌ ▣ Mira  ⬢ Canon · capsule v2 (depuis ép. 12) ─── [Expérimenter dans le Lab] [⋯] ┐
│ [Identité] [●Références] [Versions] [Voix] [État dans le temps] [Historique] [Utilisations]│
├ Ancres ⚓ ▣ ▣ ──────────────────────────────────────────────────────────────────┤
│ Vues      ◔0° ▣  ◔45° ▣  ◔90° ▣  ◔180° ▣                                      │
│ Expressions  joie ▣  colère ▣  surprise ▣                                      │
│ Tenues    défaut ▣▣  pluie ▣▣ (◷ candidates 2)                                 │
│ Détails   bandage main gauche ▣ (depuis ép. 12)                                │
│ Voix      ♪ ▶ « That's my sock. »                                              │
│ Négatifs  ▣ (lunettes)                                                         │
│ [+ Ajouter (import ou depuis la galerie)]  [Proposer la capsule v3]            │
└─────────────────────────────────────────────────────────────────────────────┘
```

**S14 — Épisode, onglet Storyboard**

```text
┌ Ép. 14 « La chaussette » · Copilot · 31/50 $ ─ [Script ✓][●Storyboard][Génération][Montage][Export] ┐
│ Porte 2 : animatique ▶ [Approuver] [Demander des changements]   Estimation épisode ≈ 27 $ │
│ ┌ sh01 · 3 s ┐ ┌ sh02 · 4 s ┐ ┌ sh03 · 5 s ┐ ┌ sh04 · 4 s ┐                    │
│ │ ▣ clé      │ │ ▣ clé      │ │ ▣ clé  ⚠  │ │ ▣ clé      │                    │
│ │ MCU push-in│ │ WS static  │ │ CU        │ │ MS pan     │                    │
│ │ @Mira @Gus │ │ @Laverie   │ │ @Mira     │ │ @Gus       │                    │
│ │ ≈ 0,48 $   │ │ ≈ 0,64 $   │ │ ≈ 0,80 $  │ │ ≈ 0,64 $   │                    │
│ └────────────┘ └────────────┘ └────────────┘ └────────────┘                    │
├ Plan sh03 sélectionné ────────────────────────────────────────────────────────┤
│ Caméra CU ▾ yaw 30° · Références: ◆▣Mira ancre ◆▣Mira 3/4 ◆▣bandage ⌚+ [⟲ auto] │
│ ⚠ contrat: bandage main gauche visible  [Régénérer l’image clé ≈0,04 $] [Ouvrir dans le Lab] │
└─────────────────────────────────────────────────────────────────────────────┘
```

**S16 — Validation**

```text
┌ Validation ─ [Références 4][Canon 1][Prises 3][Portes 1][Autopilot 1] ───────┐
│ Arthur · vue -45° · candidate                                 J/K item  ?     │
│ ┌ Ancres ─────────┐ ┌ Candidate ───────────────────┐                         │
│ │ ⚓▣  ⚓▣          │ │            ▣                 │  Score identité 0,71 ⚠  │
│ └─────────────────┘ └──────────────────────────────┘  Origine: planche, préréglage -45° │
│ [A Approuver]  [R Rejeter → raisons 1-9]  [F À refaire → zone]                │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 17.7 Parcours « Nouveau personnage » en 14 étapes

Le parcours est une exploration de type `character`, avec un rail d’étapes. Chaque étape est enregistrée dès qu’elle change. On peut sauter, revenir, quitter et reprendre depuis l’accueil (« Arthur, étape 7/14 »).

La colonne « Automatisé » indique ce que fait le système selon le mode :

- **D** = Director, rien n’est automatique ;
- **C** = Copilot, Claude propose ;
- **A** = Autopilot, le système enchaîne.

| # | Ce que voit l’utilisateur | Actions possibles | Automatisé | Ce que le backend enregistre |
| --- | --- | --- | --- | --- |
| 1 | Un bouton « Nouveau personnage » partout : accueil, Lab, bibliothèque, ⌘K. On peut aussi écrire « crée un personnage » à Claude. Le parcours s’ouvre sur l’étape Décrire, avec le mode et le budget visibles. | Choisir l’univers, le mode, l’enveloppe (en A). | Rien. | `explorations` (`kind=character`, `mode`) ; `entities` (`lifecycle=draft`, slug `draft-x7k2pq`, `created_by`) ; `entity_profiles` révision 1 vide. |
| 2 | Une zone de texte libre (FR ou EN). Glisser-déposer d’images (croquis, planches) avec aperçu. Des mentions possibles (« le frère de @Mira »). Le choix de la direction artistique (style de l’univers par défaut). | Écrire, importer, retirer une image, mentionner. | Les uploads sont hachés et dédupliqués. | `assets` (CAS, sonde, vignette) ; `explorations.brief` = `PromptDoc` + ids des images importées, qui deviennent des références temporaires épinglées (`pinned_refs`). |
| 3 | Une carte violette « Proposition de Claude » : noms possibles, logline, noyau (silhouette, visage, palette en pastilles, proportions), surface, personnalité, interdits, tags, prompt de génération en anglais. Chaque champ est éditable, avec la différence par rapport à la description d’origine et le coût de l’appel. | Appliquer tout ou partie, éditer, régénérer, ignorer. Choisir le nom définitif (le slug suit). | D : bouton « Structurer avec Claude ». C : proposé dès « Continuer ». A : appliqué automatiquement. | Appel LLM via `BudgetGuard` (portée `lab`, tokens) → `cost_ledger` ; trace Langfuse ; `entity_profiles` révision 2 (`source=agent:art_director`), puis révision 3 si l’humain édite ; `entities.name/slug` mis à jour. |
| 4 | Le compositeur pré-rempli avec le prompt du profil et les images importées. Choix du modèle et des paramètres (nombre de concepts, taille), coût estimé et budget restant. Puis des cartes squelettes qui se remplissent en direct. | Changer de modèle, de nombre ou de prompt ; lancer ; annuler. | D : lancement manuel. C : Claude propose 4 concepts chiffrés ; un clic. A : lancé dans l’enveloppe. | `POST /generations/estimate`, puis `POST /generations` : `generations` (spec, `prompt_doc`, `estimated_usd`), réservation, `request` + `request_hash` avant soumission. `LabGenerationWorkflow` copie chaque sortie dans le stockage → `generation_outputs` (`state=new`) ; SSE `output.added` ; règlement du coût. |
| 5 | La sélection de 2 à 4 concepts ouvre la comparaison : côte à côte, zoom synchronisé, volet A/B. Claude peut commenter les concepts sélectionnés contre le profil (interdits, palette). | Garder ou rejeter (K, X), noter, demander une comparaison à Claude. | C : comparaison argumentée sur demande ou proposée. A : Claude classe et garde les 2 meilleurs. | `generation_outputs.state`, `rating` ; `reviews` (`item_type=generation_output`) pour l’apprentissage ; message et cartes dans `chat_messages` (`exploration_id`). |
| 6 | Sur un concept : « Choisir ce concept », « Modifier… » (consigne globale ou zone dessinée dans la visionneuse), « Variations », « Régénérer avec un autre prompt ». | Choisir, modifier une zone, varier, régénérer. Revenir à l’étape 3 pour changer le profil. | C : Claude reformule la consigne de modification et propose une carte chiffrée. | Génération enfant (`operator=edit` ou `variation`, `parent_generation_id`, `source_output_id`, `region`, `instruction`). Le concept choisi devient `entities.thumbnail_asset_id` et une référence candidate de rôle `anchor` (non approuvée). |
| 7 | La planche : cases à cocher par ensemble (vues 6 angles, expressions 6, poses, en situation, tenues, références de mouvement en vidéo), coût par ensemble et total. Puis la progression par case. | Choisir les ensembles, ajouter une expression libre, lancer, mettre en pause, annuler. | C : Claude propose les ensembles utiles au style de la série. A : lancé dans l’enveloppe. | `CharacterSheetWorkflow` : une génération par ensemble, avec le concept choisi comme référence d’identité. Les sorties reçoivent les `attrs` connues par construction (angle, expression, préréglage). |
| 8 | Sous chaque image, des tags suggérés (violet pointillé), les métadonnées détectées et une jauge de cohérence d’identité. Un avertissement apparaît si l’angle détecté ≠ demandé ou si la cohérence passe sous le seuil. | Accepter ou refuser chaque suggestion, régénérer une vue qui dérive. | Automatique dans tous les modes (lecture seule, non payant au-delà de l’appel de l’archiviste, chiffré). | Agent archiviste (vision, via `BudgetGuard`) → `generation_outputs.suggested_tags`, `attrs` détectées ; embeddings DINOv2 (via `BudgetGuard`) → `scores.identity`. |
| 9 | L’édition des tags en chips et des métadonnées avec des contrôles dédiés (boussole d’angle, liste d’expressions, sélecteur de tenue). Édition groupée sur une sélection. | Ajouter, retirer, renommer un tag ; corriger une métadonnée ; appliquer à plusieurs. | Rien (décision humaine). | `generation_outputs.tags`, `attrs` (validées par `ReferenceAttrs`). |
| 10 | La planche des références par rôle, avec deux colonnes : ancres à gauche, candidate à droite. Approuver ou rejeter une à une, au clavier ; désigner l’ancre. | A approuver, R rejeter (raisons), ⚓ ancre (humain seulement), E refaire une zone. | Jamais automatique, dans aucun mode : l’Autopilot s’arrête ici. | Promotion → `capsule_items` (`candidate`, `source_output_id`, `attrs`, tags copiés) ; approbation → `approved`, `approved_at`, `reviews` ; ancre → `is_anchor` (règles de M2-03). |
| 11 | Le studio de voix : voix du fournisseur filtrées par la description, ou conception depuis la description proposée par Claude. Répliques de test dans le ton du personnage, écoute comparée. | Écouter, comparer, régénérer, choisir, ou passer (voix plus tard). | C : Claude écrit la description de voix et 3 répliques. A : 3 propositions générées. | Générations `tts` ou `voice_design` (portée `lab`) ; voix choisie → `capsule_items` (`role=voice`, audio, `attrs.voice_settings`). |
| 12 | La carte d’identité de la capsule : ancre, vues avec leur couverture, expressions, tenues, voix. Une liste de contrôle des manques avec bouton « Générer les manquants » chiffré, et un rapport de cohérence. | Compléter, retirer un item, accepter les manques. | Couverture et cohérence calculées automatiquement. C et A : Claude propose de générer les manquants. | `POST /entities/{id}/capsule/build` → `CapsuleManifest` (items approuvés seulement) stocké comme asset JSON adressé par son contenu (aperçu, non canonique). |
| 13 | Le change set proposé, sous forme de diff lisible : création, attributs, version de capsule. Le rapport de lint, la branche (`main` ou épisode en cours) et le `story_pos` de début (épisode 0 par défaut). | Approuver, modifier (retour aux étapes), choisir le moment d’entrée dans l’histoire, rejeter. | Validation (schéma, lint, conflits) automatique. L’approbation reste humaine dans tous les modes. | `POST /entities/{id}/canonize` → `change_sets` (`EntityCreated` sur le même UUID, `SurfaceAttributeSet`, `CapsuleVersionPublished`) ; `lifecycle=candidate` ; approbation → `ChangeSetService.apply()` → événements, `lifecycle=canonical` (ou `approved` sur une branche d’épisode). |
| 14 | Un toast « Arthur est au canon ». Le sceau apparaît dans la bibliothèque, dans le sélecteur `@` et dans les mentions existantes. La fiche d’entité s’ouvre. Le Lab propose « Expérimenter avec Arthur ». | Mentionner @Arthur partout, l’utiliser dans un épisode, continuer à expérimenter (nouveaux brouillons, jamais de modification directe). | Projections, index des références, SSE `entity.updated`. | `EntityState` (capsule v1) ; `ReferenceIndex` voit les items de la version canonique ; le showrunner et le planificateur de production y ont accès. |

**Variantes de parcours.**

- *Nouveau lieu* (L2-01) : mêmes étapes. La planche propose des angles (large, contrechamp, détails), des éclairages (jour, nuit) et des plaques.
- *Nouvel accessoire* : vues, détails et repère d’échelle.
- *Nouvelle tenue* : sur une entité canonique, produit des références candidates avec `outfit_slug`. Elle n’entre au canon que par un change set (`EntityCreated` de l’entité tenue et nouvelle version de capsule).
- *Tester une tenue sans changer l’identité* : une exploration libre qui mentionne @Arthur. Ses sorties restent des brouillons, sauf promotion explicite.

### 17.8 Parcours complet : du studio vide au premier épisode

| Étape | Écran | Ce que fait l’utilisateur | Ce que fait le système | Enregistré |
| --- | --- | --- | --- | --- |
| J0 Premier lancement | S2 Démarrage | Se connecte. Crée un univers : nom, logline, format 9:16, durée 45 s. Décrit une direction artistique ou importe des images de style. Peut aussi importer « Moon Laundromat ». | Claude propose un guide de style. 4 images de style chiffrées ; l’utilisateur en choisit 1 à 3. | `universes` (`style` : guide, palette, ancres) ; générations `lab` ; ou univers de démo semé. |
| J1 Distribution | S5 (×2 à 4) | Crée ses personnages (17.7). | Profil, concepts, planches, tags, cohérence, capsule. | Brouillons → canon ; capsules v1. |
| J2 Lieux et accessoires | S5 (variantes) | Crée la laverie (jour, nuit), la chaussette rouge. | Planches d’angles et d’éclairages, plaques. | Entités `location` et `prop` canoniques avec capsule. |
| J3 Voix | S10 | Affine les voix, teste un dialogue à deux. | Synthèse vocale chiffrée. | Items `voice` dans les capsules. |
| J4 Expérimentation libre | S4 | « @Arthur et @Mira au comptoir la nuit » : images, puis une vidéo test de 6 s. Compare deux modèles et garde ses favoris. | Planificateur de références du Lab, estimation, génération. | Générations et sorties de l’exploration ; aucun événement de canon. |
| J5 Épisode : intention et script | S13 → S14 Script | « Nouvel épisode » et une phrase d’intention. Lit le script proposé, corrige une réplique, résout un conflit signalé, approuve (porte 1). | Le showrunner interroge le canon et propose une `StoryIR` et un change set sur `ep-1`. | `episodes`, branche `ep-1`, change set, `chat_messages` (`workspace=production`). |
| J6 Storyboard et animatique | S14 Storyboard | Parcourt les plans. Change une caméra, remplace une référence, régénère une image clé, ouvre un plan dans le Lab. Approuve l’animatique (porte 2). | Cinématographe, contrats, images clés (images bon marché), voix temporaires, animatique. | `shots`, `generation_units.reference_overrides`, générations d’images clés. |
| J7 Génération | S14 Génération, S15 | Voit l’estimation totale (« 12 unités ≈ 27 $ / budget 50 $ ») et lance. Suit les prises en direct, met en pause, modifie une consigne, régénère un plan. | Compilation en `GenerationSpec`, prises, QC (M6), réparations. | `generations`, `takes`, `cost_ledger` (portée `episode`). |
| J8 Revue, montage, export | S16, S14 Montage et Export | Traite les exceptions au clavier, approuve le montage (porte 3), télécharge les trois variantes. | Assemblage, sous-titres, export, fusion de la branche, références candidates venues des prises. | `EpisodePublished`, nouvelles candidates dans la bibliothèque (S16 Références). |

Cible de temps (à calibrer) : 20 minutes par personnage, 10 minutes par lieu, 60 minutes pour le premier épisode une fois la distribution prête.

### 17.9 Interactions entre Creative Lab, World Engine et Production Studio

```text
                 lit: entités, capsules (canon + brouillons), état à un instant, règles (avertit)
   ┌──────────────┐ ───────────────────────────────────────────────▶ ┌────────────────────┐
   │ CREATIVE LAB │   écrit: brouillons, profils, explorations,       │    WORLD ENGINE    │
   │  (brouillons)│   générations, sorties, références candidates     │ ledger · entités · │
   │              │ ◀─────────────────────────────────────────────── │ capsules versionnées│
   └──────┬───────┘   propose: change set d’entrée au canon,          │ assets · générations│
          │           nouvelle version de capsule (humain approuve)   └─────────▲──────────┘
          │ « Utiliser dans l’épisode » : référence ou image clé épinglée      │ lit: état et capsule
          │ « Adopter comme prise » (+ QC)                                      │ au story_pos, règles
          ▼                                                                     │ écrit: change sets sur
   ┌──────────────────┐ « Ouvrir dans le Lab » : exploration pré-remplie        │ ep-n, fusion à la
   │ PRODUCTION STUDIO│ ─────────────────────────────────────────▶ (Lab)       │ publication, candidates
   │    (épisodes)    │ ────────────────────────────────────────────────────────┘ issues des prises
   └──────────────────┘
```

| Flux | Objet | Mécanisme | Garde-fou |
| --- | --- | --- | --- |
| Lab → World | Brouillon d’entité, profil | `lab.EntityDraftService` | Jamais d’événement ; invisible pour le canon |
| Lab → World | Référence | Sortie promue en `capsule_items.candidate`, puis approuvée par un humain | Une ancre ne se marque qu’à la main |
| Lab → World (canon) | Entité, version de capsule | `POST /entities/{id}/canonize` → change set | Approbation humaine (noyau d’identité, P3) ; lint ; conflits |
| World → Lab | Entités et capsules | Sélecteur `@`, planificateur du Lab | Badges de cycle de vie ; brouillons des autres explorations visibles avec leur badge |
| World → Lab | État à un instant | « Situer dans l’histoire » : tester Mira telle qu’à l’épisode 12 (bandage) | Lecture seule |
| World → Lab | Règles | Le Copilot avertit (« Gus ne grimpe pas ») sans bloquer une expérience | Le lint bloque seulement l’entrée au canon |
| World → Production | Canon à `story_pos`, capsule en vigueur | Projections, planificateur (section 11) | Seules les entités canoniques (ou approuvées sur la branche) |
| Production → World | Faits de l’épisode | Change sets sur `ep-n`, fusion à la publication | Section 8 |
| Production → World | Références enrichies | Images de prises acceptées → candidates (M8-05), avec provenance | Garde de dérive, validation humaine dans S16 |
| Production → Lab | Plan ou prise | « Ouvrir dans le Lab » : exploration `scene` avec prompt, références et paramètres du plan | L’épisode n’est pas modifié |
| Lab → Production | Image | Épinglée comme image clé ou référence d’un plan (`reference_overrides` `pin`) | Recompile et invalide seulement l’unité |
| Lab → Production | Vidéo | « Adopter comme prise » (`POST /takes/adopt`) si format et durée correspondent | Passe par la QC comme toute prise |

### 17.10 Modes dans l’interface

**Sélecteur.**

- Le sélecteur du panneau de Claude règle le mode du contexte affiché : `explorations.mode` ou `episodes.mode`. « Auto » n’est proposé que là où il mène quelque chose : un parcours guidé, un épisode.
- Le mode par défaut d’un nouveau contexte vient de `config/ui.yaml` (`copilot`).
- Changer de mode pendant un workflow envoie le signal `set_mode` ; le changement s’applique à la prochaine décision.

**Director.**

- Les boutons d’action sont au premier plan.
- Claude ne publie de carte que si on lui parle.
- Les références auto sont pré-remplies mais signalées « à confirmer ».

**Copilot.**

- Les propositions arrivent en cartes violettes dans le panneau (et en ligne dans le parcours).
- Chaque carte a « Appliquer », « Modifier » et « Ignorer », plus son coût si elle est payante.

**Autopilot.**

- *Avant de démarrer*, une boîte d’enveloppe : budget maximum, étapes autorisées, seuils d’arrêt.
- *Pendant le travail*, une frise des actions faites, en cours et prévues, avec les coûts. Un bandeau propose « Mettre en pause » et « Reprendre la main ».
- *Chaque arrêt* produit une carte (« Arrêt : la vue -45° dérive, 0,71 ; régénérer, garder, ou reprendre la main ») et un item dans S16.

**Interruptions, dans tous les modes.** Le tiroir de jobs et l’onglet Génération d’un épisode offrent :

- pause et reprise ;
- annulation ;
- « Modifier la consigne » (amend) ;
- « Remplacer une référence » ;
- « Régénérer ce plan ».

### 17.11 Raccourcis clavier

| Contexte | Touches |
| --- | --- |
| Global | `⌘K` palette · `⌘J` panneau Claude · `⌘↵` lancer l’action principale (avec son coût) · `G` puis `L/B/W/P/V/Q/C` aller à · `?` aide |
| Galerie | `←` `→` naviguer · `Espace` visionneuse · `K` garder · `X` rejeter · `C` ajouter à la comparaison · `E` zone · `V` variation · `P` promouvoir · `1`–`5` note |
| Planche | `←` `→` image précédente / suivante · `A` valider, puis passer à la suivante à valider |
| Comparaison | `1`–`4` colonne active · `S` synchroniser zoom et lecture · `W` volet A/B · `Entrée` choisir |
| Références (parcours, fiche, S16) | `A` approuver · `R` rejeter · `⇧A` ancre (confirmation) · `E` refaire une zone · `J` `K` suivant / précédent |

File de validation, onglet Prises (inchangé depuis le plan initial) :

| Touche | Action |
| --- | --- |
| `A` | Accepter |
| `R` | Rejeter (ouvre les chips de raison ; `1` à `9` les cochent) |
| `F` | Réparer ce que le studio a trouvé ; sans défaut trouvé, comme `N` |
| `N` | « Signaler un défaut » : ouvre la note datée, à l’image affichée |
| `Espace` | Lecture / pause |
| `←` `→` | Image précédente / suivante |
| `J` `K` | Item précédent / suivant |

Cibles : une décision en moins de 10 secondes pour un cas simple ; aucune souris nécessaire.

### 17.12 Stage 3D (phase 3)

- Onglet « Plateau » de la fiche d’un lieu (`?tab=stage&shot=`), ouvert aussi depuis la caméra d’un plan du storyboard (ADR 0018).
- `@react-three/fiber` avec une maquette grise du lieu (pièce et volumes nommés, `stages.scenery`), une grille, l’échelle en mètres. Un modèle glTF importé reste possible plus tard.
- Marques : sphères nommées que l’on glisse sur le sol, ou des champs en mètres, enregistrées dans `stages.marks`. Claude les connaît quand il écrit le découpage.
- Personnages : capsules (cylindre + sphère) à la bonne hauteur relative, couleur de la palette du personnage, étiquette.
- Caméras : `PerspectiveCamera` par plan, focale en mm, vue « à travers l’objectif » au ratio 9:16.
- Plaque : rendu hors écran au ratio de sortie (720×1280), export PNG, upload, enregistrement comme référence `location_plate` liée à `stage_camera_id`. Une personne la donne au plan ; l’image clé est dessinée dessus, le clip sur l’image clé.
- Le Stage écrit des marques et des caméras, jamais d’événements du canon directement.

### 17.13 Notes de réalisation

- **Thème et composants.** Thème sombre par défaut, contrastes AA. Composants shadcn/ui (Radix) et icônes lucide. Polices embarquées (pas de CDN), pour des captures stables.
- **Données serveur.** Lues par TanStack Query et le client généré, à travers le proxy de même origine (M2-05). Aucun `fetch()` dans les composants.
- **Mises à jour en direct.** `EventSource` sur `/stream?universe_id=`. Chaque événement SSE invalide les clés concernées ; le tiroir de jobs se nourrit du même flux.
- **État de sélection global** (Zustand) : `{workspace, universeId, explorationId, entityIds, outputIds, region, episodeId, shotId, takeId}`. Il est envoyé avec chaque message de chat et chaque action `assist`.
- **Éditeur de prompt.** TipTap (ProseMirror, MIT) avec l’extension Mention, sérialisé en `PromptDoc`. Aucun texte libre ne contient `@Nom` sans identifiant.
- **Médias.**
  - Grilles virtualisées (`@tanstack/react-virtual`), vignettes `thumbnail_asset_id` dans les grilles et média complet dans la visionneuse.
  - Vidéos en `preload="metadata"`, lecture muette au survol, pas à pas image par image avec `requestVideoFrameCallback`.
  - Formes d’onde avec wavesurfer.js. Zones en calque SVG, exportées en `Region` (et en masque PNG si le modèle le supporte).
- **URLs des médias.** Les médias se lisent via `GET /assets/{id}/content` (URL présignée). Les vignettes sont créées à la copie de chaque sortie (M2-02).
- **Estimations.** Chaque bouton payant appelle `POST /generations/estimate` (avec debounce) quand ses paramètres changent, et affiche l’estimation dans son libellé.
- **Galerie de composants.** `/dev/ui` (désactivée si `STUDIO_ENV=prod`) affiche chaque composant dans chaque état. C’est la base des tests de non-régression visuelle (section 19).

## 18. Post-production et export

L’assemblage est entièrement automatique et reproductible : une timeline OpenTimelineIO décrit l’épisode, FFmpeg la rend. Aucune opération manuelle n’est nécessaire pour exporter.

**Depuis TM-01 (ADR 0026), une personne peut aussi monter le film elle-même** sur la table de montage : couper, raccourcir, rallonger, déplacer, retirer ; ajouter une vidéo, une image, une couleur, un titre, une musique, une ambiance ou un bruitage ; régler la vitesse, le cadrage, les couleurs, le son et le passage d’un plan à l’autre. Le montage du studio est son point de départ, et reste retrouvable. Ce montage est un document (`FilmEdit`), que le navigateur joue aussitôt et que le serveur rend avec les mêmes calculs.

**Le studio coupe sur l’action (TM-05)** : un plan ne s’arrête ni avant la durée du storyboard, ni pendant une réplique, ni au milieu d’un geste.

### Étapes de l’activité `assemble_episode`

1. **Construire la timeline OTIO** : pour chaque plan, la prise approuvée de son unité, avec `in` et `out` issus du découpage (section 15). Piste vidéo, piste dialogue, piste ambiance. Sauvegarder `episode.otio` comme asset (export possible vers un monteur externe).
2. **Rendre la vidéo** : découper chaque segment (`-ss`/`-to` avec réencodage pour des coupes à l’image près), concaténer (demuxer `concat`).
3. **Remplacer l’audio des plans re-doublés** : mixer la piste `redub` sur l’intervalle du plan avec fondus de 20 ms.
4. **Normaliser le son** : mesure avec pyloudnorm puis filtre `loudnorm` en deux passes ; cible −14 LUFS intégré, crête vraie ≤ −1 dBTP (valeurs usuelles des plateformes, configurables).
5. **Upscaler** 720×1280 vers 1080×1920 (fal ou Real-ESRGAN sur Modal).
6. **Sous-titres** : texte = script (jamais la transcription) ; minutage = alignement WhisperX sur l’audio final. ASS avec style de la série, 2 lignes maximum, 32 caractères par ligne, hors des zones occupées par l’interface des applications (bas de l’écran et colonne de droite).
7. **Variantes d’accroche** : 3 versions des 2 premières secondes (prise alternative, autre cadrage, ouverture sur le moment fort) ; même corps d’épisode.
8. **Exporter** selon les profils ci-dessous et calculer la clé de cache de chaque fichier.

### Profils d’export (`post/presets.py`)

| Profil | Conteneur | Vidéo | Audio | Sous-titres |
| --- | --- | --- | --- | --- |
| `vertical_master` | MP4, `+faststart` | H.264 High, 1080×1920, 24 fps, CRF 18, yuv420p | AAC 48 kHz 192 kb/s | Incrustés |
| `vertical_clean` | MP4 | Idem | Idem | Fichier SRT séparé |
| `review_proxy` | MP4 | H.264, 540×960, CRF 28, preset veryfast | AAC 128 kb/s | Incrustés |
| `timeline` | OTIO + médias | Références aux assets | — | SRT |

Commande de rendu final type :

```bash
ffmpeg -y -i assembled.mp4 -vf "subtitles=ep14.ass" \
  -c:v libx264 -profile:v high -preset veryfast -crf 18 -pix_fmt yuv420p -r 24 \
  -c:a aac -b:a 192k -ar 48000 -af "loudnorm=I=-14:TP=-1:LRA=11:measured_I=...:measured_TP=...:measured_LRA=...:measured_thresh=..." \
  -movflags +faststart ep14_vertical_master.mp4
```

## 19. Sécurité, budgets, observabilité et tests

Le système dépense de l’argent de façon autonome : les garde-fous de coût et la traçabilité sont des fonctionnalités de premier rang, testées comme le reste.

### Sécurité

- **Secrets** uniquement en variables d’environnement (`META_MODEL_API_KEY`, `FAL_KEY`, `ANTHROPIC_API_KEY`, `ELEVENLABS_API_KEY`, `MODAL_TOKEN_*`, `S3_*`, `DATABASE_URL`, `TEMPORAL_*`). `.env.example` liste les noms, jamais les valeurs. Aucun secret dans les logs : filtre structlog sur les clés connues.
- **URLs présignées** d’une durée de 2 h pour les références envoyées aux fournisseurs ; le bucket n’est jamais public.
- **Auth** : Auth.js côté web, JWT court vérifié par l’API ; liste blanche d’e-mails en MVP.
- **`safety_identifier`** envoyé à Meta : hash stable de l’identifiant utilisateur, jamais l’e-mail.
- **Données fournisseurs** : Muse Video 2 n’est pas couvert par la rétention zéro ; ne jamais envoyer d’images de personnes réelles ni de données personnelles en référence.
- **Contenus refusés** : Meta bloque notamment les célébrités et les personnages iconiques des grands studios. Un `content_policy_violation` n’est jamais retenté tel quel : il crée un défaut visible.

### Budgets

| Garde-fou | Valeur initiale (à calibrer) | Où |
| --- | --- | --- |
| Budget par épisode | 50 $ | `episodes.budget_usd` |
| Plafond quotidien global | 150 $ | `config/budgets.yaml` |
| Prises par unité | 4 | `MAX_TAKES_PER_UNIT` |
| Profondeur de réparation | 2 | `MAX_REPAIR_DEPTH` |
| Tours d’agent | 12 par appel | `AGENT_MAX_TURNS` |
| Tokens LLM par épisode | 2 M | compteur dans `cost_ledger` |
| Plafond quotidien du Lab (révision 2) | 30 $ | `config/budgets.yaml` (`lab_daily_cap_usd`) |
| Seuil de confirmation explicite d’une action payante | 1 $ | `config/ui.yaml` (`confirm_above_usd`) |
| Enveloppe Autopilot par défaut | 2 $, 20 étapes | `config/ui.yaml` |

### Observabilité

- **Traces** OpenTelemetry de l’API au worker ; attributs `universe_id`, `episode_id`, `unit_id`, `take_id` sur chaque span.
- **Langfuse** pour chaque appel LLM (prompt, outils, tokens, coût), relié à la trace.
- **Temporal UI** pour l’état des workflows ; chaque workflow a un ID lisible (`episode-build-<episode_id>`).
- **Sentry** pour les erreurs API, worker et web.
- **Tableau de bord interne** (page `/costs` + requêtes SQL) : coût par épisode, taux d’acceptation au premier passage, minutes de revue, défauts par code.

### Stratégie de tests

| Niveau | Outils | Ce qui est couvert | Quand |
| --- | --- | --- | --- |
| Unitaire | pytest, hypothesis | Réducteurs du ledger, passes du compilateur, planificateur, `cache_key`, templates de prompt (snapshots) | Chaque commit |
| Contrat fournisseur | vcrpy (cassettes), snapshots JSON | `build_*` produit exactement la requête attendue ; parsing des réponses et erreurs | Chaque commit |
| Intégration | testcontainers (Postgres+pgvector, MinIO) | Repositories, migrations, change sets concurrents, BudgetGuard sous concurrence | Chaque PR |
| Workflow | Environnement de test Temporal (temps accéléré) | Portes, signaux, retries, budget dépassé, annulation | Chaque PR |
| Agents | `FakeLLM` (réponses scriptées) + 10 cas d’évaluation réels lancés à la main | Boucle outils, validation, retries ; qualité du script en éval séparée | PR / hebdomadaire |
| Épisode doré | `scripts/run_golden_episode.py` avec fakes | De l’intention à l’export : tous les statuts, fichiers produits, événements fusionnés | Chaque PR |
| Web | Vitest, Playwright | Composants, file de revue au clavier, flux d’approbation | Chaque PR |
| Non-régression visuelle (révision 2) | Playwright `toHaveScreenshot` | `/dev/ui` (chaque composant, chaque état) et écrans clés sur données figées | Chaque PR qui touche `apps/web` |
| Accessibilité (révision 2) | `@axe-core/playwright`, parcours clavier | Aucune violation grave sur S1–S18 ; parcours de validation et de comparaison sans souris | Chaque PR |
| Parcours de bout en bout (révision 2) | Playwright contre API + worker + Temporal de dev, fournisseurs factices | Vertical slice (L1-13), puis studio vide → premier épisode | Chaque PR |
| Médias produits (révision 2) | Playwright + sondes serveur (ffprobe, hachage) | L’image ou la vidéo affichée est bien celle demandée (voir ci-dessous) | Chaque PR |
| Smoke créatif réel (révision 2) | `scripts/smoke_vertical_slice.py` | Parcours complet avec vrais modèles, rapport visuel pour signature humaine, coût < 3 $ | À la main, avant chaque jalon L |
| Smoke réel | `scripts/smoke_*.py` | Un appel réel par fournisseur, coût < 2 $ | À la main |

L’épisode doré est le test le plus important : s’il passe, le système fonctionne de bout en bout sans dépenser un centime.

### Vérification des interactions visuelles et des médias produits (révision 2)

Un test d’interface qui vérifie seulement « une image est affichée » ne prouve rien. Les tests prouvent que **la bonne** image, vidéo ou voix arrive au **bon** endroit, avec les **bonnes** références. Ils restent sans appel payant.

**1. Fakes à empreinte visuelle déterministe** (extension de M3-03, ticket M3-09).

`FakeImageBackend` et `FakeVideoBackend` produisent des médias dont le contenu encode leur origine :

- couleur de fond = `color_from(sha256(sha256(texte) ⊕ sha256 de la première référence ‖ index de sortie))`, où le texte est le prompt de la spec (suivi d’un saut de ligne et de la consigne pour une édition) ; sans référence, le second terme vaut zéro ;
- bandeau de 8 cases grises en bas de l’image (niveau `8 + 16 × valeur`) : index de sortie, les 4 premiers caractères hexadécimaux du hash de la spec, une case de parité (XOR des cinq) et deux cases d’étalonnage (0 et 15) ;
- dimensions et durée exactement conformes à la spec.

Le fake écrit aussi dans les métadonnées de sortie (bloc texte `studio:fake` du PNG, `comment` du MP4) le hash de la spec, l’index et la liste des SHA-256 de références qu’il a « reçues ». Le calcul et la lecture sont dans `studio_core/media/fingerprint.py`, que les helpers navigateur reproduisent.

**2. Contrôles serveur** (intégration).

- Chaque sortie est dans le stockage, et son SHA-256 correspond à l’asset.
- `ffprobe` confirme largeur, hauteur, durée (± 1 image), fps, présence de l’audio.
- La vignette dérive bien du média : distance de hash perceptuel sous un seuil.
- Les références reçues par le fake sont exactement celles de `generations.request`, sans URL expirée.

**3. Contrôles navigateur** (Playwright, helpers `e2e/media.ts`).

- Pour une image affichée, le test lit son `src` (via le proxy) et compare son SHA-256 à celui que l’API annonce pour la sortie. Il décode l’image dans un `canvas` et vérifie la couleur et le bandeau attendus. On prouve ainsi qu’il n’y a pas d’inversion entre cartes ni d’image périmée en cache.
- Pour une vidéo : `video.duration` ≈ durée demandée, `videoWidth/videoHeight` au bon ratio ; `currentTime` avance après « lecture » ; une image tirée dans un `canvas` à t = 1 s a la couleur attendue ; le pas à pas change bien d’image.
- Pour un audio : durée ; fréquence dominante du bip factice (FFT dans le navigateur via `AudioContext`).
- Pour une mention : l’entité insérée par le sélecteur `@` porte le bon `entity_id` dans le `PromptDoc` envoyé, qu’on capture à la requête réseau.
- Pour les références : la génération lancée après avoir retiré une référence auto et ajouté un upload ne contient que les références attendues. On le vérifie dans la spec, la requête et l’écho du fake.
- Pour le coût : le montant affiché sur le bouton = `estimate` = montant réglé dans `cost_ledger` pour les fakes ; la page des coûts affiche la même somme.

**4. Captures de non-régression.**

- Les captures sont prises sur données figées : horloge figée, animations coupées (`prefers-reduced-motion`), polices embarquées, fakes à graine.
- Seuil de différence configuré (`maxDiffPixelRatio`). Les références sont versionnées dans `apps/web/e2e/__screenshots__` et mises à jour par une commande explicite.

**5. Médias réellement produits par les vrais modèles** (manuel, jamais en CI, règle 1).

`scripts/smoke_vertical_slice.py` rejoue le parcours avec Muse Image 2 et Muse Video 2 (moins de 3 $). Il contrôle automatiquement :

- copie dans le stockage et SHA-256 ;
- conformité ffprobe ;
- cohérence d’identité DINOv2 de chaque vue face à l’ancre (au-dessus de `lab_identity_min`) ;
- jugement de Claude Haiku en vision : « la vue représente-t-elle le personnage décrit, sous l’angle demandé ? » (JSON strict).

Il produit un rapport HTML (planche contact, prompts, références, scores, coûts) dans `docs/smoke/<date>.html`. Le fondateur le signe à la main avant de clore un jalon L.

**6. Artefacts de revue.**

- La CI joint traces, vidéos et captures Playwright en cas d’échec.
- Sur chaque PR qui touche `apps/web` ou `studio_core/lab`, elle joint aussi une planche contact PNG de tous les médias produits par le parcours de bout en bout, pour un coup d’œil humain.

## 20. Plan d’exécution : jalons et tickets

Le développement suit des jalons ordonnés par dépendances. Chaque ticket fait de quelques heures à deux jours de travail pour un agent de code supervisé ; les durées indiquées sont des estimations pour un fondateur seul assisté d’un agent.

> **Plan repris le 22 décembre 2026.** Suspendu la veille pour le jalon **ST — Stabilisation fonctionnelle et refonte UX/UI**, il a été rouvert par le créateur, qui demande d’aller jusqu’à M9 sans arrêt aux jalons intermédiaires. Le but : produire un épisode complet depuis un studio vide, par l’interface (script, storyboard, prises, voix, contrôle qualité, montage, export). Le créateur n’est interrompu que pour une clé, un budget ou une décision critique.

**Ordre d’exécution révisé (révision 2) :** M0 ✅ → M1 ✅ → M2 ✅ → M3 ✅ → **U1** (U1-01 à U1-07 ✅) → **L1** (L1-01 à L1-13 ✅ ; le smoke réel de L1-13 reste à lancer une fois avec les clés) → **L2** (L2-10 ✅, avancé pour que le studio déployé démarre vide ; M8-07a ✅, préparation du déploiement, avancé aussi : docs/deploy.md) → M4 → M5 → M8 → M6 → M7 → M9.

- **U1 — Socle UX.** Cadre, système visuel, médias, temps réel, mentions, bibliothèque.
- **L1 — Vertical slice « du personnage à la vidéo ».** Testable dans le navigateur avant tout pipeline d’épisode.
- **L2 — Creative Lab complet.** Lieux, accessoires, tenues, voix, zones, versions, modes, démarrage.
- **Pourquoi L2 avant M4.** Un épisode a besoin d’une distribution, de lieux et de voix avec des capsules. Le planificateur de références de M4 n’a rien à planifier sans elles, et le Lab est l’outil qui les crée.
- **M8 avant M6.** Il passe toujours avant M6, pour obtenir un épisode complet le plus tôt possible.

| Jalon | Dépend de | Débloque | Durée estimée |
| --- | --- | --- | --- |
| M3 (suite) | M3-01 à M3-03 | U1, L1 (générations réelles et factices par spec) | 1,5 semaine |
| U1 | M2-05, M3-11 | Tous les écrans | 1 semaine |
| L1 | U1, M3 | Vertical slice ; L2 ; M5-06 (chat déjà livré) | 2 semaines |
| L2 | L1 | M4 (capsules remplies), M7-03 (adoption), M8-05 (candidates dans la bibliothèque) | 2,5 semaines |
| M4 | M1, M2, L1 (spec, surcharges) | M5 | 1,5 semaine |
| M5 | M4, L1 (panneau Claude, `generations`) | M8 | 2 semaines |
| M8 | M5 | M6 (épisode complet de bout en bout, semaine 15 environ) | 2 semaines |
| M6 | M8 | M7 | 3 semaines |
| M7 | M6 | M9 | 1,5 semaine |
| M9 | M7 | — | phase 3 |

Parallélisme possible avec deux agents : U1-01 à U1-04 en parallèle de M3-04 à M3-07 ; L2-01 à L2-04 en parallèle de M4-01 à M4-03.

**Statut au 19 décembre 2026 :** M0, M1, M2 et M3-01 à M3-03 sont faits (CI verte). M3-04 est en cours, non commité, et sera repris sur la spec de génération (M3-09).

### ST — Stabilisation fonctionnelle et refonte UX/UI *(prioritaire, 21 décembre 2026)*

**Pourquoi.** Le studio est en ligne (Vercel pour la console, Fly.io pour l’API et le worker, Neon, R2, Temporal Cloud ; état réel : [`docs/deployment-status.md`](deployment-status.md)). Le premier usage réel compte plus que les fonctions suivantes : la priorité est la fiabilité, la cohérence des générations, la fluidité et la qualité de l’expérience, et non de nouvelles fonctions.

**Règles du jalon.**

- Un ticket ST n’est terminé que lorsque ses critères sont couverts par des tests qui passent en CI **et** que le créateur l’a validé dans le studio en ligne. Les tests techniques verts ne suffisent pas.
- Chaque parcours touché a son test Playwright de bout en bout, qui vérifie les médias réellement affichés (section 19).
- Pas de nouvelle fonction sans lien avec un problème constaté.
- Une version n’est livrée en ligne que lorsque la console (Vercel) et l’API (Fly.io) sont au même commit ; aucune action sur le déploiement ne recrée ni n’efface les données (Neon, R2).
- Les appels payants de la session de test se font avec un budget convenu avec le créateur avant de commencer.

🟡 : livré et testé en CI, en attente de la validation du créateur dans le studio en ligne.

**Sources des tickets.** (1) Le retour utilisateur du créateur du 21 décembre 2026 après ses premiers tests avec les vraies API (douze points, audit détaillé dans [`docs/audit/2026-12-21-retour-createur.md`](audit/2026-12-21-retour-createur.md)) : ST-06 et ST-10 à ST-23. (2) Les écarts du rapport de passation du déploiement du 21 décembre 2026 et les erreurs relevées sur la production (journaux Vercel) : ST-01 à ST-05.

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| ST-01 | Suspension du plan, jalon ST, état réel du déploiement (`docs/deployment-status.md`, sans secret ni identifiant interne inutile), procédure de mise à jour | Le plan et `docs/decisions.md` disent que seul ST avance ; `docs/deployment-status.md` distingue ce qui est déployé, ce qui est vérifié et ce qui reste à tester |
| ST-02 🟡 | Temps réel fiable derrière Vercel. Constat : chaque flux `/api/v1/stream` est coupé par la limite de 300 s de la fonction Vercel (54 erreurs `Task timed out` en un jour), et le tiroir de jobs ne vit que des événements reçus : un job terminé pendant une coupure, ou avant un rechargement, reste affiché « en cours » ou disparaît | L’API ferme le flux proprement avant la limite (durée en configuration) ; le client se reconnecte seul ; à chaque connexion (`ready`), le tiroir est rechargé depuis l’API (générations actives et récentes) et les requêtes visibles sont invalidées. Intégration : un flux se ferme seul après sa durée maximale. Playwright : une génération qui se termine pendant une coupure du flux apparaît terminée sans rechargement ; après un rechargement de la page, le tiroir montre les jobs en cours et récents |
| ST-03 🟡 | Pré-vol et santé FFmpeg fiables sur une petite machine. Constat : `preflight.py` échoue parfois sur FFmpeg (« timeout after 5s ») alors que FFmpeg est installé | Le contrôle fait une vraie petite transformation (encodage d’une seconde, sonde, extraction d’une image) avec un délai en configuration et affiche sa durée ; il n’échoue que sur un vrai échec ou un dépassement du délai, avec la commande et sa sortie d’erreur. Tests unitaires : réussite, FFmpeg absent, dépassement |
| ST-04 🟡 | Mise en ligne synchronisée de la console et de l’API. Constat : un push redéploie la console Vercel, mais pas l’API Fly.io, et le `fly.toml` du dépôt ne nomme pas l’application réelle | Un workflow GitHub déploie l’API et le worker sur Fly.io (nom d’application et jeton en variables et secrets du dépôt, jamais dans un fichier) après une CI verte ; la console affiche une alerte si la version de l’API diffère de la sienne ; `docs/deploy.md` décrit la mise à jour et le retour arrière |
| ST-05 🟡 | Revue complète des parcours dans une build de production (console et API en `STUDIO_ENV=prod`, fournisseurs factices remplacés par des enregistrements), liste des défauts trouvés | Chaque défaut trouvé devient un ticket ST avec critères ; les parcours T0 et T1 du rapport de passation passent de bout en bout dans Playwright. Fait : `e2e/production/evening.spec.ts` (`pnpm --filter web e2e:prod`, aussi dans la CI) ; défauts et limites dans [`docs/audit/2026-12-22-revue-production.md`](audit/2026-12-22-revue-production.md) |
| ST-06 | Audit du retour du créateur, plan de correction priorisé | Chaque point du retour a son constat, sa cause (vérifiée dans le code ou dans la documentation du fournisseur) et son ticket ; les schémas réels des endpoints fal utilisés sont versionnés dans le dépôt |

**Priorité 1 : des générations justes et des coûts vrais.**

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| ST-10 🟡 | Requêtes fal conformes aux schémas réels. Constat : erreur 422 « At least one reference image or audio clip is required » sur Muse Video 2 ; l’adaptateur envoie `image_urls` et `audio_urls` à `reference-to-video`, qui attend `reference_image_urls` et `reference_audio_urls` : les références choisies n’arrivent jamais au modèle | Routage par opération et par références : texte seul → `text-to-video` ; une image de départ → `image-to-video` (`image_url`) ; références → `reference-to-video` (`reference_image_urls`, `reference_audio_urls`, balises `@Image1`… dans l’ordre envoyé) ; retouche → `video-to-video` (`video_urls`) ; suite → `continue-video` (`video_url`). Muse Image 2 garde `image_size`, que son schéma accepte et fait passer avant `aspect_ratio`. Un test de contrat valide chaque requête construite contre le schéma OpenAPI enregistré de son endpoint (champs inconnus, requis manquants, bornes). Une requête invalide est refusée avant l’envoi avec un message en français et une correction proposée (« Ajoutez une image de référence ou retirez la mention @Image2 ») ; les erreurs 422 du fournisseur sont traduites de la même façon |
| ST-11 🟡 | « Animer cette image » | Depuis toute image (galerie du Lab, visionneuse, bibliothèque, planche), un bouton ouvre la vidéo pré-remplie (image de départ, durée, format, estimation) ; « Lancer » produit une vidéo `image-to-video` dont la requête stockée contient l’URL de cette image. Playwright : la vidéo affichée vient de l’image choisie (empreinte de couleur du faux) |
| ST-12 🟡 | Tarification exacte et traçable. Constat : 0,04 $ comptés par image Muse Image 2 (fal : 0,01 $), 0,16 $/s par vidéo (fal : 0,08 $/s) | Tarifs par fournisseur, modèle et endpoint dans `config/pricing.yaml` (unité : image, seconde, jeton d’entrée, jeton de sortie texte, jeton de sortie image ; facteurs de résolution ; promotions avec dates de début et de fin). Avec une clé fal, l’estimation vient de l’API officielle (`POST /v1/models/pricing/estimate` sur la requête exacte) et sa source est affichée. Le registre distingue estimé, réservé et facturé : le facturé vient du fournisseur (`usage.cost` de Nano Banana 3, événements de facturation fal par `request_id`) ; sans retour du fournisseur, le coût reste « estimé, non confirmé ». Une réconciliation périodique complète les coûts facturés. Les erreurs passées sont corrigées par des écritures d’ajustement datées et motivées, jamais en modifiant ou supprimant une ligne. La page Coûts montre le coût par génération, personnage, lieu, épisode et projet |
| ST-13 🟡 | Nano Banana 3, modèle d’image par défaut | Adaptateur `google/nano-banana-3` et `/edit` (références dans `image_urls`, résolution 1K/2K/4K, format, 1 à 4 images) avec estimation par jetons ; Muse Image 2 reste disponible ; ajouter un modèle = une entrée de configuration et un adaptateur. Le modèle et la résolution se choisissent dans tous les parcours (Lab, concepts, planches, lieux, variations), avec l’estimation avant « Lancer ». Tests : avec et sans références, contrat de schéma, coût facturé lu dans la réponse |

**Priorité 2 : des références fiables et réutilisables.**

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| ST-14 🟡 | Planches : une image par case. Constat : chaque case des vues et des expressions contient la planche entière ; cause : une seule génération de N images avec un prompt qui décrit les N cases, chaque image du fournisseur rend donc toute la planche | Une génération par case, avec un prompt qui ne décrit qu’une vue ou une expression (« une seule image, un seul personnage, pas de grille »). Les 12 cases (6 vues, 6 expressions) contiennent 12 images individuelles avec leur tag. Régénérer une seule case, remplacer une image par une autre, garder les cases approuvées. Détection des doublons (empreinte perceptuelle) et des compositions suspectes (grille, plusieurs silhouettes) avant l’association à un tag. Une planche entière n’est jamais associée à un tag individuel ; les anciennes planches sont signalées, et leur découpage proposé n’est gardé qu’après validation d’une personne |
| ST-15 🟡 | Persistance des validations et des capsules | Audit du cycle de vie (sortie gardée → référence candidate → approuvée → manifeste → version de capsule). Une case approuvée dans la planche est une référence approuvée de la capsule, en un seul geste. Après rechargement, déconnexion et redéploiement, la capsule montre les mêmes références (intégration et Playwright). Aucune action n’oblige à régénérer une image déjà utilisable |
| ST-16 🟡 | Références réellement transmises | Le panneau de génération montre les références qui partiront avec la prochaine génération, chacune liée à sa mention ; la requête stockée contient leurs URL dans le champ attendu par l’endpoint ; test de bout en bout avec le faux fournisseur qui vérifie la correspondance mention → image |
| ST-17 🟡 | Mesure d’identité honnête | Le panneau dit ce qui est mesuré, avec quelles images approuvées, et ses limites. Sans service d’empreinte, aucun score n’est affiché : le panneau le dit et propose la comparaison visuelle côte à côte avec les références officielles. Une analyse par Claude (payante, estimée avant lancement) décrit visage, silhouette, cheveux, vêtements et style, avec les différences constatées, sans score de confiance inventé. La décision reste humaine |

**Priorité 3 : une expérience de studio.**

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| ST-18 🟡 | Visionneuse universelle | Un clic sur n’importe quelle image ou vidéo du studio l’ouvre en grand ; plein écran, zoom, flèches du clavier, lecture vidéo, comparaison côte à côte, planche entière ou case seule, téléchargement ; garder, rejeter, ajouter aux références, variation, régénérer, animer depuis la visionneuse. Playwright : ouverture, navigation au clavier, zoom, image affichée vérifiée |
| ST-19 🟡 | « Ajouter aux références » | Depuis toute image : choisir le personnage ou le lieu, le rôle (vue, expression, tenue, plan du lieu…), approuver en un geste. Les références actives d’une entité et celles de la prochaine génération sont visibles ; une référence se glisse dans le prompt (mention liée) ou s’appelle avec `@` |
| ST-20 🟡 | Lieux : de l’exploration au canon. Constat : quatre concepts presque identiques, et aucune étape après « Garder » (aucune planche ni liste de contrôle de capsule pour les lieux) | Exploration : Claude propose des directions réellement différentes (architecture, composition, ambiance, lumière), une génération par direction. Construction : valider le concept, fixer les caractéristiques permanentes, générer les perspectives cohérentes (plan d’ensemble, contrechamp, plongée, détails), nommer les éléments fixes (portes, fenêtres, objets), approuver, capsule du lieu, canon, utilisation dans une scène. Chaque étape affiche la suivante |
| ST-21 🟡 | Refonte de l’expérience | Audit heuristique (Nielsen) et maquettes des écrans principaux avant la mise en œuvre. Espace de travail : Creative Lab, World Engine, Production, Bibliothèque, Claude Copilot rétractable. Médias en grand, panneaux redimensionnables et rétractables, métadonnées techniques dans un panneau avancé fermé par défaut, enregistrement automatique, raccourcis clavier, retour immédiat après chaque action, états de chargement, de génération et d’erreur compréhensibles, prochaine étape toujours visible. Captures Playwright de chaque écran relues |
| ST-22 🟡 | Copilot contextuel | Claude reçoit l’objet et le média sélectionnés ; « Change sa veste », « Montre-le de profil », « Crée une autre version de ce lieu », « Anime cette image » donnent une carte de génération prête (modèle, références, estimation) que la personne lance |
| ST-23 🟡 | Parcours complets | Playwright, du point de vue du créateur : personnage (concepts → choix → 12 cases individuelles → validation → capsule → canon → vidéo test) et lieu (exploration → choix → perspectives → validation → capsule → canon → scène). Chaque étape montre ce qui est fait, ce qui reste, ce que Claude propose, ce qu’il faut valider, le coût de l’action suivante et le bouton pour continuer ; médias affichés vérifiés et captures relues Fait : `e2e/creator-journeys.spec.ts`, par clics uniquement, vérifie la barre à chaque étape (fait, reste, offre de Claude, un seul bouton principal, son prix) et chaque média affiché ; une capture par étape est jointe à la CI (`journey-*.png`). |
| ST-24 🟡 | Défauts trouvés par la revue en conditions de production (ST-05) | Les 13 défauts de [`docs/audit/2026-12-22-revue-production.md`](audit/2026-12-22-revue-production.md) sont corrigés et testés : jamais d’image cassée en couverture, tout refus de fournisseur expliqué en français, une étape sans service disponible mène à la suite, la page Coûts compte Claude et parle les mots du créateur, une génération échouée ne semble pas payée |
| ST-25 🟡 | Valider et refaire une image de planche. Constat du créateur pendant son test réel : « on peut pas en valider plus de trois », « je comprends pas comment valider », « refaire ne marche pas » ; causes dans [`docs/audit/2026-12-22-test-reel-planches.md`](audit/2026-12-22-test-reel-planches.md) | Une image validée reste affichée quel que soit le nombre d’images refaites, et le haut et le bas de la page donnent le même compte ; aucune fausse alerte « presque identique » sur les expressions d’un même visage ; un seul mot, « Valider », visible sans survol et au-dessus de la barre du bas ; « Tout valider » en un geste ; « Refaire » montre la nouvelle image en grand et demande laquelle garder ; un refus ou un échec est dit sur l’image concernée |
| ST-26 🟡 | « Activité » : un ancien échec pris pour un nouveau. Constat du créateur pendant son test réel : l’échec vidéo du 21 décembre (cause corrigée par ST-10) s’affichait encore le lendemain, sans date, avec le texte technique de fal et un prix | Chaque carte dit depuis quand ; un échec est expliqué en français même s’il a été enregistré avant les explications, jamais par un texte technique ; ce qui n’a pas abouti affiche « Rien de réglé » |
| ST-28 ✅ | Un studio très occupé ne bloque plus la navigation : les annonces du flux sont lues ensemble. Constat pendant les essais de M7 : avec un épisode en fabrication à côté, « Ouverture… » restait affiché | Pendant qu’un épisode se fabrique, une page s’ouvre sans attendre ; une lecture en cours n’est jamais annulée par une annonce |
| ST-29 ✅ | Une création ouvre sa page tout de suite : la liste derrière elle se relit pendant ce temps. Constat pendant les essais de M9 : l’exploration existait, mais sa page attendait que la liste soit relue | Une exploration, une tenue, une voix, un plan ouvert dans le Lab s’ouvrent même quand la liste met 20 secondes à revenir |
| ST-30 ✅ | Un épisode se fabrique sur la petite machine du worker (1 Go, processeur partagé). Constats en mesurant chaque étape avant le premier épisode réel : l’animatique de quatorze plans relisait chaque grande image à chaque image du film (1,8 Go et deux minutes, donc un worker tué) ; douze images reçues ensemble lançaient douze FFmpeg ; un worker tué au milieu d’un montage laissait l’épisode en attente jusqu’à la fin du délai | L’animatique de quatorze images de 1536 × 2752 tient en moins de 400 Mo et en quelques secondes ; deux FFmpeg courts et un long au plus à la fois, les autres attendent sans perdre leur temps ; le montage a trois heures et le contrôle d’un clip une heure ; ces étapes disent toutes les 30 secondes qu’elles avancent, et repartent après deux minutes de silence |
| ST-31 ✅ | Vérifier une carte d’identité dit toujours l’état du moment. Constat dans la répétition de production : « Vérifier » cliqué juste après « Oui, c’est lui » partait avant que la référence officielle soit enregistrée, et l’écran la disait manquante | Tant qu’une décision ou une vérification est en route, une nouvelle vérification attend ; vrai aussi quand la décision met longtemps à s’enregistrer |
| ST-32 ✅ | Écrire un script avec la vraie API de Claude. Constat du créateur au premier épisode réel : « The compiled grammar is too large » (400, rien de facturé). L’API compile le schéma de chaque réponse et refuse les plus grands, sans publier la limite ; celui d’un script a 64 champs, ceux qui passent 17 au plus. Aucun test ne l’avait vu : les réponses enregistrées acceptaient tout schéma | Au-delà des limites de `config/llm.yaml` (`schemas`), le schéma est écrit dans les consignes et la réponse vérifiée ici, comme toutes ; un schéma que l’API refuse quand même est renvoyé ainsi, une fois ; la répétition de production refuse ce que l’API refuse ; une étape d’un épisode ne s’arrête jamais sur les mots bruts d’un fournisseur |
| ST-33 ✅ | La vérification du canon ne fait jamais perdre un script déjà payé. Constat en relisant l’étape qui suit l’écriture : 1 024 jetons pour un modèle qui réfléchit avant de répondre, donc une réponse coupée, que rien ne rattrapait | De la place pour réfléchir (`config/lint.yaml`), un second essai, puis la règle est dite non vérifiée parmi les points d’attention ; le script et le découpage sont gardés |
| ST-34 ✅ | ChatGPT Image comme modèle d’image, et sa qualité au choix. Demande du créateur : « gpt image 2.6, et à moi de choisir aussi si je veux high, low… » (ADR 0021) | GPT Image 2.6 (Flare et Sunburst, par fal, même clé) dessine, modifie et suit un masque ; cinq qualités, chacune avec son prix avant le lancement ; les requêtes sont conformes aux schémas publiés par fal ; l’estimation redonne les prix publiés |
| ST-35 ✅ | Choisir et changer de modèle d’image à tout moment, à toutes les étapes et pour toutes les activités. Demande du créateur : « choisir entre ChatGPT Image, Muse et Nano Banana à toutes les étapes » (ADR 0021) | Un seul choix, visible et modifiable depuis chaque écran et à côté de chaque lancement ; concepts, planches, variations, retouches, cartes de Claude, Autopilot et storyboard l’utilisent, vérifié sur chaque image faite (`e2e/image-model.spec.ts`) ; chaque modèle retrouve ses réglages ; ce qui est déjà fait garde son modèle et ne redevient pas à faire |
| ST-36 ✅ | L’écran suit l’Autopilot jusqu’à son arrêt. Constat pendant les essais de ST-35 : quand deux étapes s’enchaînaient avant que l’écran l’apprenne, il restait sur la fiche alors que l’Autopilot attendait une décision sur la planche | L’écran va à l’étape où l’Autopilot s’arrête, même s’il a manqué celles d’avant ; une page ouverte sur un parcours déjà arrêté ne bouge pas, ni celle de quelqu’un parti ailleurs |
| ST-37 🟡 | Partir de l’image validée. Constat du créateur : « dans l’image la fille et son décor sont de même nature, dans la vidéo absolument pas » ; cause : la vidéo était demandée avec des références que le modèle assemblait (ADR 0022) | Épisodes (fait) : un plan est un clip, demandé avec sa seule image clé ; muet, il prend la route qui part exactement d’elle ; un clip déjà filmé garde sa demande et son état ; la page du plan montre ce que la prochaine prise envoie. Lab (fait) : une image placée pour une vidéo est sa première image et part seule, même quand un personnage est nommé (`lab/opening.py`). À faire : l’image de fin au choix (retouche de l’image de départ, validée, filmée par Seedance) |
| ST-38 ✅ | Dire à l’écran si une image est « image de départ » ou « inspiration », et pouvoir changer | Le composeur, les cartes de Claude et la carte d’un clip le disent avant le lancement ; un clic change l’un en l’autre et dit ce que cela change |
| ST-39 ✅ | Même lumière et même trait partout, sans flou de fond | Chaque nouvelle vidéo le demande avec les mêmes mots, au Lab et dans les épisodes (`references` de `config/lab_presets.yaml`) ; celle qui ne part pas d’une image reçoit aussi l’image de style de l’univers |
| ST-40 ✅ | Contrôle « personnage collé sur son décor » | Claude le cherche dans chaque prise où il y a quelqu’un (`COMPOSITE_LOOK`), le montre comme un défaut et propose de refaire le clip, qui repart de son image validée ; un dessin du jeu d’essai du juge a ce défaut |
| ST-41 ✅ | Références des personnages dans un vrai décor | Une planche « En situation » par personnage (dehors le jour, à l’intérieur le soir, face à quelqu’un, et les décors qu’une personne nomme), conseillée par la liste de contrôle ; quand une vidéo ne part pas d’une image, ces images passent avant les vues sur fond uni |
| ST-42 ✅ | Le prix de « Modifier la vidéo » et de « Prolonger » compte les secondes que fal reçoit. Constat en étudiant les routes de Muse : le studio n’annonçait que celles qu’il fabrique, environ la moitié du vrai prix | L’estimation, la réservation et le registre suivent la règle publiée par fal ; les autres routes ne changent pas |
| ST-43 ✅ | Dissocier l’animation, la voix et les lèvres dans les dialogues : étude et banc d’essai (ADR 0022). Demande du créateur : « conserver à la fois l’identité visuelle et vocale des personnages », avec des tests réels avant de généraliser | Quatre familles étudiées avec leurs prix ; un banc joue les mêmes plans de chaque façon, à l’aveugle, avec un prix annoncé et un plafond ; il tourne en CI sans rien payer. Essais 1 à 3 faits (6,11 $), choix du créateur : la méthode de F. Un plan parlé part de son image clé seule, avec un extrait de la voix de chacun ; qui n’a pas de voix approuvée garde celle du storyboard. Mise en ligne validée par le créateur le 24 décembre 2026 |
| ST-44 ✅ | Une fiche de continuité écrite avant tout dessin (ADR 0023). Constat du créateur sur son premier épisode : « comment la continuité n’est pas ok, elle devrait être la priorité » | Claude dit qui porte quoi, où sont les meubles, ce que tient chaque main, comment va chaque geste ; un changement sans raison est refusé ; une tenue sans image arrête l’épisode jusqu’à la réponse d’une personne ; tout se corrige sur place, sans frais |
| ST-45 ✅ | Le storyboard est dessiné dans l’ordre | Chaque image reçoit sa ligne de la fiche et les images déjà dessinées de la même tenue et du même lieu ; un épisode sans fiche garde ses textes et ses clés |
| ST-46 ✅ | Tout le storyboard est regardé d’un coup avant les clips | Une contradiction sérieuse retient l’animatique jusqu’à « refaire » ou « c’est voulu » ; seuls les plans changés sont regardés de nouveau |
| ST-47 ✅ | Chaque clip est comparé à sa fiche et à ses voisins, deux images par seconde | Un objet, un meuble, une main ou un geste qui ne suit pas est un défaut de la prise (`CONTINUITY_BREAK`) ; un vêtement, une chaussure ou un bijou aussi (`OUTFIT_MISMATCH`) |
| ST-48 ✅ | Tout le film est regardé, son compris, avant la publication | Mêmes remarques, mêmes réponses ; la publication attend ; un ancien épisode peut le demander |
| ST-49 ✅ | L’examen : un jeu d’essai étiqueté et l’épisode du créateur | Un rapport dit ce qui est trouvé, manqué, inventé, et ce que cela coûte ; rien de l’épisode n’entre dans le dépôt |
| ST-50 ✅ | HeyGen Video 1 comme modèle vidéo (ADR 0024). Demande du créateur : « implement also HeyGen Video 1 » | Il filme à partir de mots, d’une première image ou de références, par fal et avec la même clé ; ses requêtes sont conformes aux schémas publiés, son prix suit la définition et la route ; un clip de lui se modifie avec un autre modèle et se monte sans bandes |
| ST-51 ✅ | Choisir et changer de modèle vidéo à tout moment, comme pour les images (ADR 0024) | Un seul choix, visible et modifiable depuis chaque écran et à côté de chaque lancement ; Lab, épisodes, réparations et cartes de Claude l’utilisent ; ce qui est déjà filmé garde son modèle |
| ST-52 ✅ | Une image tirée d’un clip n’écarte plus l’image officielle d’un personnage | Un personnage dont l’image officielle porte une tenue nommée garde toutes ses références quand une image sans nom de tenue est approuvée |
| ST-90 | Mise en ligne de la version stabilisée, puis session de test du créateur avec les vraies API (budget convenu) | Console et API au même commit, pré-vol vert ; le créateur valide chaque ticket ST, ou un nouveau ticket est créé pour ce qui ne va pas État au 22 décembre 2026 : version prête et vérifiée, guide de session et budget dans [`deploy.md`](deploy.md) (section 7) ; en ligne le 22 décembre 2026, console et API au même commit ([`deployment-status.md`](deployment-status.md)). Pré-vol sur Fly sans échec. Le créateur a levé la suspension le 22 décembre 2026 (L2-00) |

### M0 — Fondations (semaine 1) ✅

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M0-00 | Spike manuel : produire un épisode de 45 s avec des scripts jetables qui appellent Muse Image 2 et Muse Video 2 ; noter chaque échec dans `docs/spike.md` | Vérification manuelle : un MP4 publié, liste des échecs classée par fréquence |
| M0-01 | Monorepo : workspaces uv et pnpm, ruff, mypy, ESLint, Prettier, pre-commit, GitHub Actions | `uv run pytest` et `pnpm lint` passent en CI sur le squelette |
| M0-02 | `infra/docker-compose.yml` : Postgres 16 + pgvector, MinIO, Temporal dev, Langfuse ; `scripts/check_env.py` | Tous les services sains ; le script affiche OK pour chacun |
| M0-03 | `settings.py` (pydantic-settings), structlog JSON, `errors.py` | Variable manquante = erreur explicite au démarrage ; logs JSON avec champs liés |
| M0-04 | SQLAlchemy 2 async, session, Alembic ; première migration = DDL de la section 7 | `upgrade` puis `downgrade` puis `upgrade` passent sur testcontainers |
| M0-05 | FastAPI : `/health`, erreurs RFC 9457, export OpenAPI, génération du client TS | `/health` rapporte base, stockage, Temporal ; `pnpm gen:api` produit le client |
| M0-06 | Next.js : Auth.js avec liste blanche, mise en page (navigation, panneau de chat vide) | Playwright : connexion OK, e-mail hors liste refusé |

### M1 — Canon (semaines 2 et 3) ✅

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M1-01 | Modèles IR (section 9) et `scripts/export_schemas.py` | JSON Schema et types TS générés ; champ inconnu rejeté ; aller-retour JSON sans perte |
| M1-02 | Modèles d’événements (section 8) et `EventStore.append/read` avec branches | Lecture sur `ep-<n>` = `main` jusqu’à `base_seq` + branche ; écriture transactionnelle |
| M1-03 | Réducteurs et projections (`EntityState`, `PropLocations`, `KnowledgeView`, `RelationshipGraph`, `OpenThreads`) + instantanés | Test par propriétés : instantané + suite = rejeu complet ; rejeu déterministe |
| M1-04 | Cycle de vie des change sets | Deux applications concurrentes sur le même sujet : une `applied`, une `conflicted` ; attribut du noyau = `awaiting_approval` |
| M1-05 | Lint du canon : exécuteurs `structured` et `llm` (FakeLLM en test) | Sur l’univers de démo, « Gus grimpe » et « sécheuse 7 » sont signalés |
| M1-06 | Fusion de branche à la publication | Conflit détecté sur même sujet et attribut ; `EpisodePublished` émis sinon |
| M1-07 | Routes API univers, entités, événements, change sets, règles | Tests d’intégration sur chaque route |
| M1-08 | `scripts/seed_demo_universe.py` : Mira, Gus, laverie, chaussette rouge, règles | Requêtes d’état renvoient les valeurs attendues (bandage gauche depuis ép. 12) |

### M2 — Assets et capsules (semaine 4) ✅

M2-05 est repris par U1-07 : les pages de canon deviennent des onglets de la fiche d’entité de la bibliothèque, avec les mêmes tests.

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M2-01 | Stockage adressé par contenu : upload présigné, finalisation avec vérification SHA-256, déduplication | Même fichier envoyé deux fois = un seul asset |
| M2-02 | Sonde média (ffprobe), vignettes | Dimensions, durée et fps enregistrées ; vignette créée |
| M2-03 | Items de capsule : ajout, approbation, ancre, retrait | API et tests ; une ancre ne peut être retirée que par un humain |
| M2-04 | Service d’embedding DINOv2 sur Modal + index pgvector + `nearest_views` par angle | Embedder factice en test ; `scripts/smoke_embed.py` sur GPU réel |
| M2-05 | Pages de canon : golden record, grille de capsule, historique, curseur de temps d’histoire | Playwright : l’état de Mira change entre l’ép. 11 et l’ép. 12 |

### M3 — Fournisseurs (semaines 5 et 6, puis 1,5 semaine après la révision 2)

Ordre dans le jalon : M3-01 à M3-03 ✅, M3-09 ✅, M3-04 ✅, M3-05 ✅, M3-06 ✅, M3-07 ✅, M3-10 ✅, M3-11 ✅, M3-08 ✅ (scripts livrés ; le passage réel, payant, se fait à la main).

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M3-01 ✅ | `providers/base.py`, chargement de `capabilities.yaml`, normalisation des erreurs | Clé inconnue dans le YAML = erreur au démarrage |
| M3-02 ✅ | `BudgetGuard` + `cost_ledger` | 20 réservations concurrentes ne dépassent jamais le budget ; `BudgetExceeded` non retentable |
| M3-03 ✅ | `FakeVideoBackend`, `FakeImageBackend`, `FakeLLM` | Échecs, latence et coût configurables |
| M3-09 ✅ *(nouveau)* | ADR 0004, partie contrat : `PromptDoc`, `GenerationSpec`, `SpecReference`, `Region`, `ReferenceOverride`, `ReferenceAttrs`, `EntityProfile`, `CapsuleManifest` ; protocoles `build(spec)` / `run` ; fakes adaptés avec empreinte visuelle (section 19) ; schémas et types TS régénérés | Tests des fakes portés et verts ; aller-retour JSON des nouveaux modèles ; spec avec balise sans média refusée par `build` ; la couleur d’une sortie factice change quand la première référence change ; `pnpm gen:api` et `export_schemas` à jour |
| M3-04 ✅ *(révisé)* | `MetaMuseVideoBackend` : `build(spec)` pour generate, edit et continue ; `submit`, `poll`, `download`, normalisation vidéo | Snapshots des corps de requête pour les trois opérateurs ; cassettes pour statuts et erreurs ; balise sans média refusée avant envoi |
| M3-05 ✅ | `FalMuseVideoBackend` | La même suite de tests de contrat passe, paramétrée sur les deux back ends |
| M3-06 ✅ *(révisé)* | `MetaMuseImageBackend` (+ fal) : generate (1 à 10 sorties), edit, variation, masque si `supports.mask_edit`, sinon repli textuel | Tests de contrat ; tailles multiples de 16 respectées ; N sorties = N fichiers ; repli de zone noté dans la spec |
| M3-07 ✅ *(révisé)* | ElevenLabs : synthèse vocale + conception de voix (aperçus) ; `AudioBackend` factice | Cassettes ; WAV stocké comme asset ; une conception renvoie N aperçus stockés |
| M3-10 ✅ *(nouveau)* | `BudgetGuard` : portées `lab` et `system`, `estimate(request)` ; `cost_ledger.generation_id` et `scope` (migration) ; `GET /budget` | 20 réservations concurrentes ne dépassent jamais le plafond du Lab ; estimation = montant réglé pour les fakes ; une réservation `lab` ne touche jamais un budget d’épisode |
| M3-11 ✅ *(nouveau)* | Catalogue des modèles : `params` dans `capabilities.yaml`, `GET /capabilities` (paramètres, limites, coût, disponibilité selon les secrets) | Clé de paramètre inconnue = erreur au démarrage ; valeur hors bornes = 422 ; un back end sans secret n’est pas listé (fakes listés hors production) |
| M3-08 ✅ | Scripts smoke réels (`smoke_muse_video.py`, `smoke_muse_image.py`, `smoke_voice.py`) | Vérification manuelle, coût < 2 $ |

### U1 — Socle UX (1 semaine) *(nouveau)*

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| U1-01 ✅ | Système visuel : jetons (couleurs, états du cycle de vie, espacements, typographie embarquée), shadcn/ui, lucide. Composants `LifecycleBadge`, `CostChip`, `TagChip`, `SuggestedTagChip`, `MentionPill`, `MetaRow`, `RefChip` (auto, manuel, temporaire), `JobProgress`. Galerie `/dev/ui`. | `/dev/ui` montre chaque composant dans chaque état ; captures Playwright stables (deux exécutions identiques) ; axe : aucune violation grave ; `/dev/ui` renvoie 404 en production |
| U1-02 ✅ | Cadre : rail des sept espaces, barre du haut (univers, ⌘K, mode, budget, jobs), panneau Claude repliable avec contexte, tiroir de jobs, routes `/u/[u]/…`, redirections des anciennes routes | Playwright : navigation entre les sept espaces à la souris et au clavier (`G` + lettre) ; panneau et tiroir gardent leur état ; anciennes URL redirigées |
| U1-03 ✅ | Sélection globale (Zustand), multi-sélection dans les grilles (⇧, ⌘), puce de contexte dans le panneau Claude | Vitest sur le store ; Playwright : sélectionner 2 images affiche 2 vignettes dans le contexte ; `Échap` vide la sélection |
| U1-04 ✅ | Médias : `MediaCard` (image, vidéo, audio ; ratio réel ; lecture au survol), `Gallery` virtualisée par curseur, `Viewer` (zoom, pas à pas vidéo, infos, navigation), `AudioPlayer` (forme d’onde) | Playwright sur médias factices : la visionneuse s’ouvre, zoome, navigue ; la vidéo avance ; le pas à pas change d’image (contrôle `canvas`) ; 2 000 cartes défilent sans bloquer (temps de rendu mesuré) |
| U1-05 | Temps réel : `GET /stream?universe_id=` (SSE via `NOTIFY`), hook client qui invalide les clés TanStack, tiroir de jobs alimenté par SSE | Intégration : un événement publié arrive au client ; Playwright : une génération factice passe de la file à terminé sans rechargement |
| U1-06 | Sélecteur `@` et palette ⌘K : `GET /mentions`, éditeur TipTap sérialisé en `PromptDoc`, pastilles liées à l’`entity_id` | Vitest : sérialisation `PromptDoc` aller-retour ; Playwright : taper « @mi » liste Mira avec vignette ; `Entrée` insère la pastille ; la requête capturée contient l’`entity_id` ; renommer l’entité met à jour le libellé |
| U1-07 | Bibliothèque v1 (remplace `EntityTable`) : grille de cartes, filtres (type, cycle de vie, tags), recherche ; fiche d’entité à onglets reprenant M2-05 (État dans le temps, Historique, Capsule) | Playwright : Mira et Gus en cartes avec badge Canon ; le test de canon de M2-05 (ép. 11 sans condition, ép. 12 bandage) passe depuis la fiche |

### L1 — Vertical slice « du personnage à la vidéo » (2 semaines) *(nouveau)*

**Critère du jalon (Playwright, fournisseurs factices, en CI).** Le parcours part d’un univers vide, dans le navigateur, sans aucun script :

1. Nouveau personnage, puis description ;
2. Claude structure la description ;
3. 4 concepts, comparaison, choix ;
4. 6 vues et 4 expressions ;
5. tags proposés puis corrigés ;
6. références approuvées une à une et ancre ;
7. capsule, puis entrée au canon ;
8. dans le Lab, « @Nom salue la caméra » : vidéo de 6 s qui se lit dans la galerie.

À chaque étape, le coût estimé est visible. La page de budget et `cost_ledger` donnent le même total. Les médias affichés passent les contrôles de la section 19.

**Smoke réel** : `scripts/smoke_vertical_slice.py`, moins de 3 $, rapport signé par le fondateur.

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| L1-01 | DDL de la révision 2 (section 7) : migration `0005_creative_lab` (dont la clé étrangère `cost_ledger.generation_id`), modèles SQLAlchemy, refonte de `takes` autour de `generations` ; `CLAUDE.md` mis à jour (règle 7) | `upgrade` → `downgrade` → `upgrade` ; tests existants verts ; une entité `draft` n’apparaît ni dans les projections, ni dans le lint, ni dans `GET /entities/{id}/state` (409 `entity_is_draft`) |
| L1-02 | Brouillons et chemin vers le canon : `POST /universes/{id}/drafts`, `PATCH /entities/{id}`, profils versionnés. `EntityCreated` sur un brouillon le promeut. Transitions de `lifecycle`. Événement `CapsuleVersionPublished` + réducteur + `EntityState.capsule_version`. | Intégration : brouillon → proposé (`candidate`) → appliqué (`canonical`) ; change set rejeté → `draft` ; appliqué sur `ep-n` → `approved`, puis `canonical` à la publication ; slug libéré par l’archivage |
| L1-03 | Explorations et générations : routes de la section 16. `LabGenerationWorkflow` : réservation `lab`, `request` + hash avant soumission, copie des sorties, vignettes, signal `cancel`. Fil de la galerie et SSE. | Environnement de test Temporal avec fakes : N sorties → N assets ; `content_policy` → état d’échec lisible, sans nouvelle tentative ; annulation avant soumission → réservation libérée ; un `submit` qui échoue laisse `request_hash` écrit ; `confirm_usd` insuffisant → 409 `confirmation_required` |
| L1-04 | Mentions et références dans le Lab : `GET /mentions`, rendu `PromptDoc` → balises, `POST /references/plan` (rules-1 version Lab), plateau auto, manuel et temporaire, surcharges | Tests unitaires : planificateur déterministe, au plus le maximum du modèle, jamais deux tenues pour une même entité ; chaque référence de la spec porte `source` et `scope` ; un renommage ne change pas la mention stockée |
| L1-05 | Actions Claude ponctuelles : `/assist/structure-profile`, `/assist/improve-prompt`, `/assist/suggest-tags` (vision), `/assist/voice-brief` ; prompts dans `agents/prompts/`, modèles en configuration, `BudgetGuard` (portée `lab`), Langfuse | FakeLLM : sorties validées par Pydantic (`EntityProfile`) ; 3 essais puis erreur RFC 9457 lisible ; coût présent dans `cost_ledger` avec `scope = 'lab'` |
| L1-06 | Écrans S3 et S4 : liste des explorations ; compositeur (éditeur à mentions, sélecteur de modèle et paramètres via `/capabilities`, plateau de références, coût estimé, lancement) ; galerie groupée par génération ; actions par sortie ; inspecteur (spec, requête, hash, lignage) | Playwright : prompt avec @Mira → références auto en vignettes → en retirer une, ajouter un upload → coût affiché → 4 images en direct → garder 1, rejeter 1 → l’inspecteur montre la requête exacte et le hash ; contrôles de médias de la section 19 sur les 4 images |
| L1-07 | Parcours S5, étapes 1 à 9 : rail d’étapes, description et import, carte de profil, concepts, comparaison (2 à 4, zoom synchronisé), choix, modification globale et variations, planche (`CharacterSheetWorkflow`, `config/lab_presets.yaml`), tags suggérés et métadonnées, édition groupée | Playwright : étapes 1 à 9 avec fakes ; la comparaison montre 3 sorties côte à côte ; la planche produit 6 vues avec angle pré-rempli ; les tags édités persistent après rechargement ; quitter puis reprendre depuis l’accueil rouvre la bonne étape |
| L1-08 | Étapes 10 et 12 : planche des références par rôle, promotion, approbation une à une au clavier, ancre ; couverture et cohérence (`ReferenceIndex`, embedder factice) ; `POST /entities/{id}/capsule/build` ; onglet Références de la fiche ; onglet Références de S16 (version minimale) | Intégration : le manifeste ne contient que des items approuvés et son SHA-256 est stable ; Playwright : approuver 6 vues et 1 ancre rend la liste de contrôle verte ; une vue sous le seuil (embedder factice) est signalée ; un agent ne peut pas marquer d’ancre (403) |
| L1-09 | Étape 11, version minimale : voix du fournisseur ou conception depuis une description (fakes), répliques de test, choix → item `voice` | Playwright : 3 aperçus lisibles (durée et fréquence vérifiées) ; la voix choisie apparaît dans la capsule |
| L1-10 | Étapes 13 et 14 : « Proposer au canon » (`POST /entities/{id}/canonize`), carte de diff + lint, approbation ; sceau dans la bibliothèque et le sélecteur `@` | Playwright : après approbation, le sélecteur `@` montre le sceau et la carte de la bibliothèque le badge Canon v1 ; intégration : `get_entity_state` (outil du showrunner) renvoie l’entité et `capsule_version = 1` |
| L1-11 | Vidéo dans le Lab avec un personnage canonique : génération vidéo par spec (fake Muse Video), références automatiques depuis la capsule v1, durée et format, lecture dans la galerie et la visionneuse | Playwright : la carte vidéo se lit (`currentTime > 0`), durée = paramètre ± 1 image, couleur attendue ; les SHA-256 des références de la requête sont ceux des ancres de la capsule v1 |
| L1-12 | Panneau Claude v1 (avance M5-06) : `POST /chat` en SSE avec espace et sélection ; directeur artistique et ses outils ; cartes (proposition, génération chiffrée « Lancer », comparaison) ; historique par exploration | Playwright (FakeLLM) : sélectionner 2 images et demander une comparaison → la réponse cite les deux ; « propose 3 variantes » → carte avec prompts et coût ; « Lancer » démarre 3 générations ; en Director et Copilot, aucune génération ne part sans clic |
| L1-13 | Vertical slice de bout en bout et vérification des médias : `e2e/vertical-slice.spec.ts`, helpers `e2e/media.ts`, pile e2e (`scripts/e2e_stack.py` : API + worker + Temporal de dev, fournisseurs factices), planche contact en artefact CI ; `scripts/smoke_vertical_slice.py` | Critère du jalon vert en CI ; smoke réel exécuté une fois et rapport versionné dans `docs/smoke/` |

### L2 — Creative Lab complet (2,5 semaines) *(nouveau)*

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| L2-01 | Parcours Nouveau lieu et Nouvel accessoire (préréglages : angles, éclairages jour et nuit, plaques ; vues, détails, échelle) jusqu’au canon | Playwright : un lieu passe du brouillon au canon avec des références `location_plate` approuvées **État** : livré le 22 décembre 2026 (l’accessoire a le parcours guidé ; les éclairages jour, crépuscule et nuit d’un lieu sont ses plaques) |
| L2-02 | Tenues et looks : variantes avec `outfit_slug`, « essayer une tenue » sans changer l’identité, entrée au canon d’une tenue (nouvelle version de capsule) | Intégration : la capsule v2 n’est en vigueur qu’à partir de son `story_pos` ; v1 reste servie avant. État : livré le 22 décembre 2026 |
| L2-03 | Modification par zone : rectangle et lasso → masque PNG, consigne → génération `edit` (masque ou repli) ; zone et intervalle sur une vidéo → `edit` | Le masque stocké a la taille de la source ; la requête contient le masque ou le repli textuel ; Playwright : dessiner une zone et lancer l’édition depuis la visionneuse. État : livré le 22 décembre 2026 |
| L2-04 | Comparaison avancée : lecture vidéo synchronisée, volet A/B, différences de prompt, de références et de paramètres, score d’identité | Playwright : deux vidéos restent synchronisées à ± 1 image après lecture et pause. État : livré le 22 décembre 2026 |
| L2-05 | Versions et lignage : graphe de lignage d’une sortie, frise des versions d’une entité (profils, capsules), comparaison v1 ↔ v2, « restaurer comme brouillon » | Playwright : comparer v1 et v2 ; intégration : un plan publié pointe toujours vers les SHA-256 de v1. État : livré le 22 décembre 2026 |
| L2-06 | Scènes à plusieurs personnages et directions artistiques : planificateur multi-entités (quota par entité), explorations `style` → proposition de mise à jour de `universes.style` (humain seulement) | Unitaire : quota respecté ; Playwright : une image de style approuvée devient ancre de style de l’univers. État : livré le 22 décembre 2026 |
| L2-07 | Studio de voix complet : bibliothèque, conception, comparaison de répliques, dialogue à deux voix | Playwright : un dialogue à deux voix se lit dans l’ordre. État : livré le 22 décembre 2026 (voix sur fal, ADR 0010) |
| L2-08 | Références de mouvement : courtes vidéos (marche, demi-tour) avec le personnage → rôle `motion` | Vidéo ≥ 4 s, format conforme, promue en `motion`. État : livré le 22 décembre 2026 |
| L2-09 | Modes et interruptions : sélecteur, enveloppe (réservée aussi par `BudgetGuard`), `LabAutopilotWorkflow`, arrêts sur incertitude, `POST /workflows/{id}/signal` (`pause`, `resume`, `cancel`, `amend`, `set_mode`), contrôles du tiroir de jobs | Test de workflow : l’Autopilot s’arrête à la validation des références et à 80 % de l’enveloppe ; `pause` ne soumet plus de job ; `amend` change le prompt de la génération suivante. État : livré le 22 décembre 2026 (ADR 0012) |
| L2-10 | Démarrage et accueil : création d’univers (format, direction artistique avec images de style), import de l’univers de démo depuis l’interface (`POST /universes/demo`), accueil S1 | Playwright depuis une base vide : créer un univers → l’accueil propose « Nouveau personnage » ; l’import de démo est idempotent |
| L2-11 | Galerie globale : filtres (entité mentionnée, modèle, état, coût, date), filtres enregistrés, actions groupées, « plus comme celle-ci » (pgvector) | Intégration : la recherche par similarité renvoie d’abord les sorties du même personnage (embedder factice). État : livré le 22 décembre 2026 (ADR 0013) |

### M4 — Compilateur (semaines 6 et 7)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M4-01 | `lower_story` via l’agent cinématographe (FakeLLM en test) | Somme des durées = cible ± 2 s ; chaque réplique dans un plan. État : livré le 22 décembre 2026 |
| M4-02 | `derive_contracts` | Le bandage gauche de Mira devient un prédicat sur chaque plan où elle apparaît. État : livré le 22 décembre 2026 |
| M4-03 | `group_units` | Tests par propriétés : aucune unité > durée max ; ordre et couverture des plans conservés. État : livré le 22 décembre 2026 |
| M4-04 *(révisé)* | `plan_references` (rules-1) avec capsule en vigueur au `story_pos` et `reference_overrides` (`PUT /generation-units/{id}/reference-overrides`) | Contraintes dures respectées ; taille ≤ limite ; résultat déterministe ; une surcharge invalide seulement son unité ; une capsule v2 publiée à l’ép. 20 n’affecte pas l’ép. 19. État : livré le 22 décembre 2026 |
| M4-05 *(révisé)* | Dialecte Muse (Jinja2), numérotation des balises, sortie en `GenerationSpec` | Snapshots ; chaque `@ImageN` a son média ; la spec produite est acceptée par `build` des deux back ends Muse. État : livré le 22 décembre 2026 |
| M4-06 | `cache_key`, `artifacts`, `artifact_edges`, `invalidate` | Modifier une réplique invalide seulement son unité et ses descendants. État : livré le 22 décembre 2026 |

### M5 — Orchestration et agents (semaines 7 et 8)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M5-01 | Worker Temporal, enveloppes d’activités (heartbeats, politiques de retry) | L’environnement de test Temporal exécute un workflow vide. État : livré le 23 décembre 2026 (le worker et ses politiques de reprise datent de L1-03 ; les sondages courts remplacent les heartbeats) |
| M5-02 *(révisé)* | `GenerateUnitWorkflow` (section 12) avec les états de prise (section 13), chaque prise liée à une `generation` | Avec fakes : retry si `retryable`, arrêt sur `content_policy`, sortie copiée dans le stockage ; coût réglé avec `scope = 'episode'`. État : livré le 23 décembre 2026 |
| M5-03 *(révisé)* | `EpisodeBuildWorkflow` avec signaux de portes, requêtes de statut, signaux génériques (`pause`, `amend`, `replace_reference`, `regenerate`, `set_mode`) et `episodes.mode` | Test : portes signalées dans l’ordre ; annulation propre ; reprise après redémarrage du worker ; en Autopilot, la porte animatique passe seule sans avertissement de lint, jamais la porte script. État : livré le 23 décembre 2026 (production/build.py, production/episodes.py, workflows/episode_build.py) |
| M5-04 | Boucle d’agent showrunner : outils, validation, 3 retries, Langfuse | Conversation scriptée (FakeLLM) produit une `StoryIR` valide et un change set. État : livré le 23 décembre 2026 (showrunner.py, production/script.py ; réponses structurées avec recherches dans le canon) |
| M5-05 | Constructeur de context pack | Budget de tokens respecté ; priorités tronquées dans l’ordre. État : livré le 23 décembre 2026 (context_pack.py ; le canon entier quand il est petit, puis une ligne par entité) |
| M5-06 *(révisé)* | Showrunner dans le panneau Claude existant (L1-12), espace production : cartes `StoryIR` et diff de change set | Playwright : approuver un change set depuis le chat. État : livré le 23 décembre 2026 (production/chat.py, cartes script, contradiction et « Refaire », décision par une personne, e2e/episode.spec.ts) |
| M5-07 *(révisé)* | Storyboard et animatique : images clés par plan (générations d’images, régénérables), voix temporaires, diaporama FFmpeg | MP4 d’animatique produit avec les fakes ; régénérer une image clé ne recompile que son plan. État : livré le 23 décembre 2026 (production/storyboard.py, production/shotlist.py) |
| M5-08 *(révisé)* | Espace épisode S13 et S14 : onglets Script (éditeur `StoryIR` à mentions, conflits), Storyboard (cartes de plan, caméra, plateau de références modifiable, coût par unité, « Ouvrir dans le Lab »), Génération (progression, interruptions), estimation totale avant lancement | Playwright : intention → script approuvé → remplacer une référence sur un plan → animatique approuvée → estimation affichée → génération lancée ; « Ouvrir dans le Lab » crée une exploration pré-remplie sans modifier l’épisode. État : livré le 23 décembre 2026 (écrans components/production, lib/episode.ts ; parcours e2e/episode.spec.ts) |

### M6 — QC et réparation (semaines 11 à 13)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M6-01 | Échantillonnage, détection de coupes, alignement sur les plans | Clip de test à 3 coupes correctement aligné. État : livré le 23 décembre 2026 |
| M6-02 | Score d’identité (Modal), assignation hongroise, courbe de dérive | Clip de test avec personnages inversés = `ID_SWAP`. État : livré le 23 décembre 2026 (suivi GPU facultatif) |
| M6-03 | Juge VLM des prédicats (JSON strict) | FakeLLM en CI ; jeu de 20 images labellisées évalué à la main. État : livré le 23 décembre 2026 |
| M6-04 | ASR WhisperX, comparaison au script, attribution des locuteurs | WAV de test avec réplique fausse = `DIALOGUE_MISMATCH`. État : livré le 23 décembre 2026 (écoute de fal Scribe v2) |
| M6-05 | Agrégation des défauts et `take_confidence` (heuristique initiale) | Lignes `qc_checks` et `defects` écrites ; confiance entre 0 et 1. État : livré le 23 décembre 2026 |
| M6-06 | Opérateurs de réparation (edit, trim\_continue, redub, regenerate\_shot, regenerate\_unit) | Chaque opérateur crée une prise enfant liée à sa source. État : livré le 23 décembre 2026 |
| M6-07 | Planificateur de réparation intégré à `GenerateUnitWorkflow` | Test : défaut → édition → QC OK ; profondeur max respectée puis escalade en revue. État : livré le 23 décembre 2026 |
| M6-08 | `SeedanceBackend` (second back end) | Suite de contrat paramétrée passe. État : livré le 23 décembre 2026 |

### M7 — Revue et console (semaines 13 et 14)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M7-01 *(révisé)* | Boîte de validation S16 complète : onglets Références, Canon, Prises, Portes, Arrêts Autopilot ; raccourcis clavier, chips de raison | Playwright : 10 items de types mélangés traités au clavier seul. État : livré le 23 décembre 2026 |
| M7-02 *(révisé)* | Notes par zone et temps sur une prise (composant de zone de L2-03) → défaut manuel → réparation | Une note crée un défaut et lance la réparation. État : livré le 23 décembre 2026 |
| M7-03 *(révisé)* | Page de plan S15 : prises côte à côte, courbe de dérive, piste de défauts, tiroir de lignage, surcharges de références, « Adopter une génération du Lab » (`POST /takes/adopt`) | Requête exacte et références visibles pour chaque prise ; une génération adoptée passe par la QC et garde son lignage vers l’exploration. État : livré le 23 décembre 2026 |
| M7-04 *(révisé)* | Univers S12 : carte de l’histoire, chronologie du canon avec versions de capsule ; diffs de canon dans S16 | Fils ouverts affichés ; approbation d’un diff. État : livré le 23 décembre 2026 |
| M7-05 *(révisé)* | Page des coûts : par jour, espace (Lab, production), modèle, épisode, exploration | Totaux identiques à `cost_ledger`. État : livré le 23 décembre 2026 |

### M8 — Post-production, export et déploiement (semaines 9 et 10, juste après M5)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M8-01 | Timeline OTIO depuis les prises approuvées | Fichier `.otio` valide, rechargeable. État : livré le 23 décembre 2026 |
| M8-02 | Assemblage FFmpeg, mixage des re-doublages, loudness | Durée finale = somme des plans ± 1 image ; −14 LUFS ± 1. État : livré le 23 décembre 2026 |
| M8-03 | Sous-titres ASS et SRT depuis le script, alignés | Chaque réplique affichée pendant sa diction ± 150 ms. État : livré le 23 décembre 2026 |
| M8-04 | Upscale, profils d’export, variantes d’accroche | Trois fichiers 1080×1920 + proxy de revue. État : livré le 23 décembre 2026 |
| M8-05 *(révisé)* | Porte finale → fusion de branche → enrichissement des capsules avec garde de dérive ; les images retenues arrivent en références candidates dans la bibliothèque et l’onglet Références de S16 | Événements dans `main` ; images sous le seuil exclues ; candidates visibles avec leur prise d’origine. État : livré le 23 décembre 2026 |
| M8-06 | `scripts/run_golden_episode.py` en CI | L’épisode doré passe sans réseau payant. État : livré le 23 décembre 2026 |
| M8-07 | Déploiement : images Docker, Fly.io, Vercel, Temporal Cloud, Modal, Sentry | Vérification manuelle : un épisode réel produit en production |

### M9 — Échelle (phase 3, semaines 15 à 24)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M9-01 | Éditeur de Stage (R3F) : marques, caméras, proxies de personnages | Marques et caméras enregistrées et rechargées. État : livré le 23 décembre 2026 (ADR 0018) |
| M9-02 | Plaques de point de vue rendues et restylées en keyframes | Plaque liée à `stage_camera_id` utilisée comme référence. État : livré le 23 décembre 2026 (ADR 0018) |
| M9-03 | Prédicats spatiaux (`at_mark`, `left_of`) vérifiés par la perception | `SPATIAL_MISMATCH` détecté sur clip de test. État : livré le 23 décembre 2026 (ADR 0018) |
| M9-04 | Tête d’identité apprise (perte triplet), réentraînement hebdomadaire | Meilleure séparation que le centroïde sur le jeu de validation. État : livré le 23 décembre 2026 (ADR 0019) |
| M9-05 | Calibration isotone de `take_confidence` + audit aléatoire 10 % | Erreur de calibration mesurée et affichée. État : livré le 23 décembre 2026 (ADR 0019) |
| M9-06 | Planificateur de références appris (Thompson sampling) | Taux d’acceptation au premier passage ≥ rules-1 sur 50 unités en A/B. État : livré le 23 décembre 2026 (ADR 0019) |
| M9-07 | Routeur et `model_evals` avec évaluations canari nocturnes | Un nouveau modèle ajouté au YAML est évalué sans code. État : livré le 23 décembre 2026 (ADR 0020) |

### D — Diffusion (après M9, plan validé par le créateur le 27 décembre 2026, ADR 0025)

Un épisode publié part sur TikTok, Instagram, YouTube, Facebook et X depuis le studio. Buffer et Zernio envoient,
le studio tient le calendrier. Rien ne part sans la confirmation d’une personne, et chaque premier envoi réel se
demande au créateur, un par un.

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| D-01 | Socle : trois tables, contrat `Publisher`, réseaux joués, `config/distribution.yaml` | Une même suite de tests pour chaque prestataire ; une réponse perdue se retrouve sans second envoi |
| D-02 | Fichiers : contrôles par réseau, version 16:9 sur fond étendu, miniature choisie dans l’épisode | Un fichier hors limites est refusé avant tout appel, avec le motif ; la version 16:9 montre l’image entière |
| D-03 | Page « Comptes de diffusion » | Réseau, nom exact, état, vérification ; un accès révoqué bloque l’envoi et le dit |
| D-04 | Zernio : YouTube et Facebook, messages signés | Clé d’unicité ; une signature fausse est refusée ; un message reçu deux fois compte une fois |
| D-05 | Buffer : TikTok, Instagram et X | Résultats lus en groupe ; ce qui reste du quota est affiché |
| D-06 | `PublishWorkflow` : attendre l’heure, contrôler, envoyer, suivre, réconcilier | Le worker s’arrête en plein envoi, reprend, et rien n’est publié deux fois |
| D-07 | Onglet « Diffusion » de l’épisode | Une carte par destination, une confirmation qui dit tout, relance d’un seul réseau, « À valider » |
| D-08 | Répétition dans un navigateur sur des réponses enregistrées, puis essais réels (liste dans `docs/deploy.md`, section 8) | Cinq destinations dont une en échec, relancée seule ; la liste des essais attend l’accord du créateur |

### TM — Table de montage (demande du créateur du 28 décembre 2026, ADR 0026)

Le montage n’est plus seulement un assemblage : une personne a le film en main, et le studio coupe mieux tout seul.
Rien de payant : tout se passe dans le navigateur et dans FFmpeg.

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| TM-01 | Le montage est un document modifiable, avec un brouillon et des versions | Un épisode sans montage à la main garde ses fichiers et ses clés ; une copie périmée est refusée |
| TM-02 | FFmpeg rend tout ce que la table permet | Durées, couleurs et sons mesurés sur le fichier rendu |
| TM-03 | L’écran : lecteur en direct, pistes, couper, rallonger, déplacer, retirer, annuler | Playwright : le film rendu est celui que la personne a fait, plan par plan |
| TM-04 | Ajouter vidéos, images, couleurs, titres et sons ; régler chaque élément | Un fichier apporté est vu et entendu aussitôt, puis dans le film |
| TM-05 | Couper sur l’action | La demande dit la vraie durée du clip ; la coupe attend la fin du geste ; un clip déjà lancé ne change pas |
| TM-06 | Accorder les couleurs entre les plans, avec une force réglable | L’image à l’écran et celle du fichier rendu ont la même couleur ; tout se reprend en arrière |
| TM-07 | Répétition complète, captures, documentation | Toutes les suites passent ; mise en ligne après l’accord du créateur |

## 21. Fichier CLAUDE.md pour l’agent de code

Copie ce bloc à la racine du dépôt avant le premier ticket. Il résume les règles que l’agent doit relire à chaque session ; la version en vigueur est le fichier `CLAUDE.md` du dépôt, tenu à jour ticket après ticket (révision 2 : règles 11 et 12, conventions d’interface).

```markdown
# AI Animation Studio — instructions for coding agents

## What this is
An AI-native animation studio with two connected workspaces: a Creative Lab for free
experimentation (drafts only) and a Production Studio for episodes, sharing one World Engine.
Canon is an event-sourced ledger; episodes are compiled from canon into generation requests;
generators are swappable back ends; QC checks every take.
Full spec: docs/plan.md. Read sections 2, 3, 9 before changing domain code, and section 17
before any UI work. Milestone order: docs/plan.md section 20 (revision 2, ADR 0004).

## Commands
- Setup: `uv sync && pnpm install && docker compose -f infra/docker-compose.yml up -d`
- Check local services: `uv run python scripts/check_env.py`
- Migrate: `uv run alembic upgrade head`
- Demo universe: `uv run python scripts/seed_demo_universe.py` (idempotent; data in config/demo)
- GPU embeddings: `modal deploy infra/modal/embed.py`, then `uv run python scripts/smoke_embed.py a.png b.png` (paid; never in tests)
- API: `uv run uvicorn services.api.main:app --reload`
- Worker: `uv run python -m services.worker.main`
- Web: `pnpm --filter web dev`
- Tests: `uv run pytest -q` ; `pnpm --filter web test` ; `pnpm --filter web e2e` ; `uv run python scripts/run_golden_episode.py`
- Types: `uv run python scripts/export_schemas.py` after any change in studio_core/ir
- API client: `pnpm gen:api` after any change in an API route or DTO
- Lint: `uv run ruff check . && uv run ruff format --check . && uv run mypy packages/core services` ; `pnpm lint`

`pnpm --filter web e2e` starts the API itself (`scripts/e2e_api.py`) on a seeded `studio_e2e` database
of the compose Postgres; set `E2E_DATABASE_URL` to use another one.
Integration tests (`tests/integration`) start Postgres+pgvector with testcontainers; set
`TEST_DATABASE_URL` to reuse an existing database instead (it is wiped by the tests).
Storage tests start MinIO the same way; set `TEST_S3_ENDPOINT_URL` (and `TEST_S3_ACCESS_KEY_ID`,
`TEST_S3_SECRET_ACCESS_KEY`) to use a running server instead (each session uses its own bucket).

## Hard rules
1. Never call a paid provider in tests. Use Fake* backends, FakeLLM and cassettes.
2. Every paid call goes through BudgetGuard. No direct adapter calls from workflows.
3. Nothing writes canon except ChangeSetService.apply() and the publication merge
   (BranchService.publish()). Agents only propose.
4. IR models are frozen, extra="forbid". Schema change = ADR + migration + regenerated TS types, same PR.
5. Temporal workflow code is deterministic: no I/O, no datetime.now(), no random, no LLM calls.
   All of that lives in activities.
6. Copy every provider output to our object store immediately (Meta deletes after 30 days).
7. Store the exact provider request and its sha256 before submitting
   (generations.request and generations.request_hash; a take reads them through its
   generation).
8. Thresholds, budgets, model names: config files or settings, never literals in code.
9. One ticket per commit (see docs/decisions.md for the branch policy); commit messages start with the ticket ID.
10. If something is ambiguous, pick the simplest option consistent with docs/plan.md,
    write one line in docs/decisions.md, continue.
11. Experimentation never writes canon. Lab objects are drafts; only ChangeSetService.apply()
    and BranchService.publish() move an entity to approved/canonical. Anchors and canon entry
    are human decisions in every mode (Director, Copilot, Autopilot).
12. The UI is part of the product: every main user action must be doable from the UI (no
    script, SQL or manual API call). A paid action shows its estimate before launch.

## Conventions
- Python 3.12, async everywhere in I/O code, type hints required, ruff + mypy strict in core.
- Identifiers in English. Human-readable IDs like ep14.sh04 alongside UUIDs.
- SQL via SQLAlchemy 2 typed models; no raw SQL outside ledger/projections.py and migrations.
- Errors: raise domain exceptions from studio_core/errors.py; API maps them to RFC 9457.
- Logs: structlog with episode_id/unit_id/take_id bound when known.
- Frontend: server data via TanStack Query + generated client; no fetch() in components.
  Creative objects are shown visually (thumbnails at their real ratio, players), never as JSON
  tables. Lifecycle badges and colours follow docs/plan.md section 17.4. Mentions are
  `PromptDoc` segments bound to entity ids, never plain `@Name` text.
- UI tests check the media actually displayed (sha256, size, duration, fake colour fingerprint),
  not just that an element exists (docs/plan.md section 19).
- Repository layout: `packages/core/studio_core` (all domain logic), `services/api`, `services/worker`,
  `apps/web`, `packages/ts-types` (generated, never edit), `migrations` (Alembic), `config` (YAML).
  `services/*` and `apps/web` depend on `packages/*`, never the reverse.

## Definition of done
- Acceptance criteria of the ticket covered by tests that pass in CI.
- Golden episode still passes.
- Docs updated if behaviour or contracts changed.
```

## 22. Décisions ouvertes

Ces points ne bloquent pas le démarrage : l’agent applique le choix par défaut et le fondateur tranche avant le jalon indiqué. Les choix par défaut de la révision 2 ont été validés avec le plan révisé le 19 décembre 2026 ; ils restent révisables avant le jalon indiqué.

| Décision | Choix par défaut | À trancher avant |
| --- | --- | --- |
| Accès génération : Meta Model API ou fal | fal si la clé Meta n’est pas disponible ; l’adaptateur Meta reste le principal | M3 |
| Prix réel de Muse Video 2 hors promotion | Budgéter 0,16 $/s | M3 |
| Hébergement base : Neon ou Supabase | Neon | M0 |
| API et workers : Fly.io ou Render | Fly.io | M8 |
| Temporal Cloud ou auto-hébergé | Serveur de dev en local, Temporal Cloud en prod | M8 |
| Direction artistique et design « générable » de la première série | Univers de démonstration « Moon Laundromat » | M2 (décision créative du fondateur) |
| Voix : audio natif Muse ou re-doublage ElevenLabs | Audio natif, re-doublage en réparation | M6 |
| Langue des épisodes | Anglais, sous-titres FR en option | M8 |
| Upscaler 720p → 1080p | À évaluer sur 5 plans de référence | M8 |
| Conditions commerciales et droits sur les sorties de chaque fournisseur | Lecture des conditions + avis juridique | Avant la première monétisation |
| **Révision 2** — Place du Lab complet (L2) | Avant le compilateur (M4) ; alternative : après M8 pour un premier épisode vers la semaine 12, avec lieux et voix créés plus tard | ✅ Tranché le 19 décembre 2026 : avant M4 |
| **Révision 2** — Plafond quotidien du Lab et seuil de confirmation | 30 $ par jour ; confirmation au-delà de 1 $ | L1 |
| **Révision 2** — Mode par défaut | Copilot | L1 |
| **Révision 2** — Voix | Item de capsule du personnage ; une entité `voice` partagée seulement si deux personnages partagent une voix | L1-09 |
| **Révision 2** — Adopter une vidéo du Lab comme prise d’épisode | Autorisé si format et durée correspondent, avec QC obligatoire | M7-03 |
| **Révision 2** — Modèle d’image par défaut du Lab | Muse Image 2 (Meta, sinon fal) ; Seedance et autres via le registre | L1 |
| **Révision 2** — Masque de zone sans support natif | Repli : consigne localisée par Claude + recadrage en référence | L2-03 |

## Sources

Détails fournisseurs vérifiés le 18 décembre 2026 ; ils changent vite.

- [Muse Video 2 API reference (Meta)](https://dev.meta.ai/docs/muse-video)
- [Build with Muse Image 2 and Muse Video 2 (Meta developer blog)](https://dev.meta.ai/resources/blog/build-with-muse-image-2-and-muse-video-2)
- [Muse Image 2 and Muse Video 2 on fal : endpoints et limites](https://fal.ai/learn/devs/muse-image-2-and-muse-video-2)
- [Muse Video 2 reference-to-video : schéma et prix (fal)](https://fal.ai/models/meta/muse-video-2/reference-to-video/llms.txt)
- [Lancement de Muse Image 2 et Muse Video 2 (TestingCatalog)](https://www.testingcatalog.com/meta-releases-muse-image-2-and-muse-video-2-on-muse-and-apis/)
- [Seedance 2.5 quickstart (Together AI)](https://docs.together.ai/docs/seedance2.5-quickstart)
- [AI animation studio: system design (document de conception)](https://claude.ai/artifact/LPgQ8iANJGsB59GdNdrn3M)
