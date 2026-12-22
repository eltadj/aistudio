# 0013 — La galerie d’un univers : filtres enregistrés et « Plus comme celle-ci »

- Statut : accepté
- Date : 2026-12-22
- Ticket : L2-11

## Contexte

Le plan (S11, 17.5) demande un écran où retrouver tout ce qu’un univers a produit : par entité
mentionnée, modèle, état, coût et date, avec des filtres enregistrés, des actions groupées et une
recherche par ressemblance. Le schéma ne prévoyait pas de table pour les filtres. La ressemblance
passe par des vecteurs d’images (ADR 0009), or aucun service d’embedding n’est configuré en production.

## Décision

1. **`saved_filters`** (migration 0011) garde un nom et les filtres d’un écran, par univers. Les filtres
   sont ceux de l’URL, relus par le même schéma ; un nom ne sert qu’une fois par écran. L’écran n’est
   aujourd’hui que `gallery`. Ce sont des réglages de travail, pas du canon : une personne les crée et les
   oublie librement.
2. **« Parle de » une entité** : l’entité de l’exploration, ou une mention du prompt. Les mentions se
   cherchent dans `prompt_doc` par un index GIN (`jsonb_path_ops`), sans colonne dérivée.
3. **Le cycle de vie d’une sortie est son usage** : libre, proposée en référence, référence approuvée. Une
   sortie n’est jamais elle-même au canon (règle 11) ; c’est sa référence qui l’est.
4. **Deux façons de comparer, dites à l’écran.** Par l’image quand un service d’embedding est configuré :
   les images jamais lues sont lues une fois, à travers `BudgetGuard`, prix affiché avant ; les vecteurs
   des capsules sont repris. Sinon par les mots : qui est dessus, ce qui a été demandé, la même case de
   planche ; gratuit, et sans pourcentage. Une vidéo ou un son se compare toujours par les mots.
5. La recherche par image classe un ensemble borné (`ui.gallery.similar_pool`) par distance exacte : à
   cette taille, un index approché ferait perdre des résultats sans rien gagner.

## Conséquences

- « Plus comme celle-ci » marche dès aujourd’hui en production, par les mots, et devient visuelle le jour
  où Modal est configuré, sans changement d’écran.
- `gallery` est un nom réservé : aucune entité ne peut l’avoir pour adresse.
