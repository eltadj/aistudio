# 0025 — Diffuser un épisode publié sur les réseaux

- Statut : accepté
- Date : 2026-12-27
- Tickets : D-01 à D-08

## Contexte

Demande du créateur : envoyer un épisode validé sur TikTok, Instagram, YouTube, Facebook et X depuis le
studio, sans abonnement nouveau si possible. La comparaison et le plan ont été validés le 27 décembre 2026.
TikTok refuse les applications faites pour publier sur les comptes de leur propre auteur : il faut un
intermédiaire déjà agréé. Rien n’a encore été essayé avec de vrais comptes.

## Décision

1. **Deux prestataires gratuits.** Buffer pour TikTok, Instagram et X ; Zernio pour YouTube et Facebook. Qui
   sert quel réseau est une ligne de `config/distribution.yaml`. Repli si un prérequis bloque : Post for Me
   (10 $ par mois), avec l’accord du créateur.
2. **Un module à part** (`studio_core/distribution`), qui commence après la publication d’un épisode, lit ses
   fichiers et n’écrit jamais dedans. Son contrat (`Publisher`) ne partage rien avec les générateurs.
3. **Le studio tient le calendrier.** Une publication programmée attend dans notre base et part à l’heure
   dite ; rien ne dort chez un prestataire. L’annuler reste possible jusqu’au départ.
4. **Trois tables** (migration 0019). `distribution_accounts` : les comptes, jamais un jeton.
   `publications` : une ligne par épisode, fichier exact (son sha256) et compte ; un double clic retombe
   dessus. Renvoyer le même fichier au même compte est un autre tour (`round`), demandé exprès.
   `publication_events` : le journal, en ajout seul ; un message de prestataire porte son identifiant et ne
   compte qu’une fois.
5. **Ce qui est confirmé est ce qui part.** La confirmation garde l’empreinte du compte, du fichier, des
   mots, des réglages et de la date. Modifier une carte retire la confirmation ; le worker vérifie
   l’empreinte avant d’envoyer.
6. **Jamais de renvoi à l’aveugle.** Une erreur dit ce qu’on sait : refusé, accès perdu, plafond atteint,
   service absent (rien n’est parti), ou incertain. Après un envoi incertain ou un worker arrêté en plein
   envoi, `find` cherche la publication avant toute nouvelle demande. Sans réponse claire, la publication
   s’arrête en « action manuelle requise ».
7. **Une clé par essai.** Le même essai garde sa clé, que Zernio reconnaît pendant 24 h ; une relance après
   un échec certain en prend une autre. Buffer n’a pas de clé : on y retrouve une publication par son compte,
   son texte et son heure.
8. **Les limites avant l’appel.** `distribution/rules.py` contrôle durée, poids, forme, codec, mots, visibilité
   et déclarations, sans aucune requête. Le format (Short, Reel, vidéo) se déduit du fichier, comme le font
   les réseaux.
9. **Trois réponses n’appartiennent qu’à une personne** : envoyer, dire si la vidéo est conçue pour les
   enfants, et reprendre après un doute. Un agent ne peut ni confirmer, ni relancer.
10. **Aucune dépense.** Les deux offres sont gratuites et refusent au lieu de facturer. Les textes proposés
    par Claude passent par BudgetGuard, à part de la génération.

## Conséquences

- Changer de prestataire pour un réseau : un adaptateur qui passe `tests/unit/test_distribution_contract.py`,
  et un mot dans la configuration.
- Deux clés et un secret de plus sur Fly.io (`BUFFER_API_KEY`, `ZERNIO_API_KEY`, `ZERNIO_WEBHOOK_SECRET`) ; sans
  eux, les écrans disent quoi faire et rien ne part.
- Hors production, sans clé, les réseaux sont joués (`distribution/fake.py`) : aucun test n’envoie rien.
- Les statistiques (vues, rétention) viendront à part.
