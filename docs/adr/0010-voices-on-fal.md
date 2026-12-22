# 0010 — Les voix passent par fal ; une voix conçue est son extrait

- Statut : accepté
- Date : 2026-12-22
- Ticket : L2-07

## Contexte

Le plan prévoyait ElevenLabs en direct (`elevenlabs.*`, M3-07). Le studio en ligne n’a que deux
clés, Claude et fal, et un service absent ne doit jamais bloquer un épisode (L2-00). Un personnage a
besoin d’une voix qui redise n’importe quelle réplique : pour l’animatique, le re-doublage et la
post-production. Un aperçu de conception n’est, chez ElevenLabs, qu’un identifiant temporaire à
enregistrer dans leur compte.

## Décision

1. Deux modèles de voix sur fal, avec la clé déjà en place :
   - `fal.eleven-v3` : les voix prêtes d’ElevenLabs v3, nommées (`params.voice_id`) ;
   - `fal.qwen3-voice` : la conception d’une voix depuis une description, et la lecture d’une
     réplique avec une voix donnée par un extrait (clonage de l’extrait, puis synthèse).
2. **Une voix conçue est son extrait** : l’asset audio choisi (rôle `voice` de la capsule) et les mots
   qu’il dit (`assets.meta.voice.text`). Rien ne dépend de ce qu’un fournisseur garde ; la même voix
   peut être relue par un autre modèle qui sait partir d’un extrait.
3. Deux champs de contrat dans `ModelCapabilities` :
   - `supports.voice_clip` : le modèle parle avec la voix d’un extrait (une référence audio, rôle
     `voice`) ;
   - `voices` : la bibliothèque de voix prêtes du modèle, décrite dans `config/voices.yaml`.
4. Des répliques lancées ensemble (une comparaison, un dialogue) sont une génération chacune et
   partagent `generations.sheet` (ADR 0005) : ensemble `audition` ou `dialogue`, `group_id`, voix demandée.
   Le workflow des planches les exécute l’une après l’autre.

Les entrées `elevenlabs.*` restent, pour un studio qui aurait la clé.

## Conséquences

- Aucune migration : `generations.sheet` est du JSON, lu avec de nouveaux champs facultatifs.
- Un lecteur de `sheet` qui veut des images doit exclure `media = audio`.
- Les sons compressés de fal sont décodés en WAV par FFmpeg avant stockage : la voix est écrite dans
  le fichier, et tout ce qui suit (durée, forme d’onde, montage) lit un seul format.
- Cloner la voix d’une vraie personne n’est pas proposé (plan, section 19) : un extrait vient toujours
  d’une voix prête ou d’une voix conçue ici.
