# 0002 — Extensions additives du contrat fournisseurs

- Statut : accepté
- Date : 2026-12-19
- Ticket : M3-01

## Contexte

La section 10 du plan fixe l'interface des back ends (`studio_core/providers/base.py`) et un
exemple de `config/capabilities.yaml`. L'exemple ne couvre que la vidéo, alors que la même
section décrit en prose les contraintes des images (côtés multiples de 16, 262 144 à
4 608 000 pixels, 1 à 10 sorties) et que M3-07 ajoute des voix ElevenLabs. Le registre est
validé strictement (`extra="forbid"`) : toute clé que le modèle ne connaît pas arrête le
démarrage, il faut donc nommer ces champs.

## Décision

Les signatures de `VideoBackend` et `ImageBackend` sont inchangées. Ajouts :

- `JobStatus.error_code` est l'énumération `ErrorCode` (mêmes valeurs que le commentaire du
  plan : `content_policy`, `overloaded`, `invalid`, `rate_limited`, `unknown`) ; nouveau champ
  `error_message`. Un job `failed` a toujours un code, les autres jamais.
- `ProviderRequest` vérifie que `request_hash` est le SHA-256 du JSON canonique (clés triées,
  sans espaces) et se construit par `ProviderRequest.of(...)`.
- `ModelCapabilities` : `kind` accepte `voice` ; nouveaux champs `max_ref_audio_bytes`,
  `image_sizes` (`multiple`, `min_pixels`, `max_pixels`), `max_outputs`,
  `cost_usd_per_image`, `cost_usd_per_1k_chars`, `poll_interval_s`, `timeout_s`. Chaque
  type exige son tarif (et la plage de durée pour la vidéo, les tailles pour l'image).
- `ResolvedReferences` porte les références dans l'ordre du prompt et calcule les balises
  (`@Image1`, `@Video1`, `@Audio1`, numérotées par média) ; `ResolvedVideo` décrit une
  vidéo source (URL, durée, taille, fps).
- `provider_exception(code, …)` traduit un code normalisé en exception du domaine :
  `ContentPolicyViolation` (jamais retentée), `RateLimited` et `ProviderUnavailable`
  (retentables), `ProviderError` non retentable pour `invalid`.

## Conséquences

Les adaptateurs ne lèvent que ces exceptions ; Temporal s'appuie sur leurs noms. Un champ de
capacité de plus demande de modifier `ModelCapabilities` et cet ADR. Les adaptateurs sont
importés à la première construction (`CapabilityRegistry.build`), pas au démarrage : une
entrée dont le module manque n'échoue qu'à l'usage.

## Complément (M3-11, révision 2) : catalogue des modèles

ADR 0004 prévoit un schéma `params` par modèle pour le sélecteur du Lab. Ajouts à
`ModelCapabilities` :

- `params` : paramètres réglables, chacun décrit par `ParamSpec` (`type` parmi `int`,
  `number`, `enum`, `bool`, `text` ; `label`, `default`, `min`/`max`, `values`, `max_length`,
  `help`, `operators`). Le nom doit être connu de la spec pour ce type de modèle
  (`PARAM_NAMES` : `n_outputs`, `duration`, `ratio`, `size`, `seed`…) et ses bornes doivent
  tenir dans les capacités du modèle (durées, formats, tailles, nombre de sorties, seed). Sinon
  le démarrage s'arrête. `check_params` refuse une valeur hors bornes avec `InvalidInput` (422).
- `secret` : nom de la variable d'environnement qui rend un back end réel disponible
  (`META_MODEL_API_KEY`, `FAL_KEY`, `ELEVENLABS_API_KEY`). Il est obligatoire hors fakes et doit
  nommer un secret de `Settings`. Un fake est reconnu à son adaptateur
  (`studio_core.providers.fake:`).
- `supports.tts` : le modèle sait dire une réplique avec une voix. Une entrée de conception de
  voix ne le sait pas ; `check_spec` refuse alors `tts` comme tout opérateur non pris en charge.
- Propriétés dérivées pour `GET /capabilities` : `operators` (dans l'ordre du catalogue),
  `cost` (`CostFormula` : unité et prix unitaire), `is_fake`.
