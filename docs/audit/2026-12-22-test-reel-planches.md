# Test réel du créateur : les planches (22 décembre 2026)

Le créateur a testé la version `b6cf989` avec les vraies API. Son retour : « pour les planches on peut pas en valider plus de trois ? je comprends pas comment valider les planches et quand je veux refaire une photo d’une planche ça ne marche pas ». Il n’existe aucune limite de trois. Les causes ci-dessous ont été reproduites dans un navigateur, sur le code en ligne. Correction : ticket ST-25.

| Ce que le créateur voyait | Cause | Correction |
| --- | --- | --- |
| Des images validées disparaissent ; le haut de la page dit « 3 validées », le bas « 1 image validée sur 12 » | La planche ne lisait que les 20 générations les plus récentes. Après deux « Refaire les non validées », les images validées n’étaient plus chargées. Elles n’étaient pas perdues : la base et les références les gardaient | La planche lit toute l’exploration ; le compte est le même partout |
| « Presque identique à une autre image » sur presque chaque image, et une confirmation à chaque « Valider » | Le contrôle automatique comparait des empreintes trop grossières : les 15 paires de 6 expressions d’un même visage étaient signalées | Comparaison sur le détail (32 × 32) : aucune fausse alerte sur 6 expressions et 6 vues synthétiques, les 4 vraies copies trouvées. Les anciennes mesures ne sont plus lues. Deux versions d’une même case ne sont plus comparées |
| Le bouton « Valider » semble ne rien faire | La question de confirmation s’affichait en haut de la page, hors de vue, pendant que l’écran passait à l’image suivante | Le doute est écrit à côté du bouton (« Valider quand même ») ; l’écran n’avance qu’une fois l’image validée |
| « Comment valider ? » | Deux notions, « Garder » et « Approuver » ; la coche n’apparaissait qu’au survol ; « Valider » passait sous la barre du bas sur un petit écran | Un seul mot, « Valider » ; la coche est toujours visible ; « Tout valider (N) » |
| « Refaire ne marche pas » | La nouvelle image d’une case validée n’apparaissait que comme une petite vignette ; un refus ou un échec ne disait rien | La nouvelle image vient en grand, avec « Valider la nouvelle » et « Garder l’ancienne » ; un refus ou un échec est dit sur l’image |
| « Ne plus valider » laissait l’image parmi les références | Seul le choix de la case était effacé | La référence est retirée aussi, sauf une référence officielle |

Le seuil du contrôle de ressemblance a été réglé sur des portraits dessinés par programme, pas sur de vraies images de Nano Banana. Si de vraies copies passent, ou si de fausses alertes reviennent, régler `sheet_checks` dans `config/lab_presets.yaml`.
