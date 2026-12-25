# Journal des versions

## 1.11.2

- **Correction** : une coupure passagère du flux temps réel ne fait plus disparaître tous les bus de la carte. Chaque bus garde sa dernière position, puis devient indisponible après 5 minutes sans nouvelles.
- Les erreurs de délai dépassé ont maintenant un message lisible dans les journaux (il était vide).

## 1.11.1

- **Correction** : au terminus, un bus déjà à quai n'est plus annoncé « maintenant » pour ses départs suivants (avances de 39 ou 122 minutes). Au-delà de 10 minutes d'avance, l'horaire théorique est affiché.

## 1.11.0

- **Nouvelle carte `custom:palmbus-horaires-card`** : panneau des prochains passages façon arrêt de bus, avec couleur des lignes, temps réel, retard et perturbations.
- **Nouveau capteur « C'est le moment de partir »** : passe à oui quand il faut partir pour attraper le prochain bus, selon ton temps de marche.

## 1.10.0

- **Carte des bus refaite** : plan interactif Leaflet embarqué (fonctionne sans accès à un CDN).
- **Nouveaux capteurs** : retard du prochain bus, flux temps réel, perturbation en cours.
- **Bouton « Actualiser les données GTFS »**.
- L'action des prochains passages accepte un **temps de marche** et peut ne garder que les **bus atteignables**.
- **Réparations** : alerte si l'arrêt configuré disparaît des horaires ou si une entité suivie n'existe plus.
- Choix du bon quai et de la bonne direction quand plusieurs arrêts correspondent à la recherche.
- Les bus qui quittent le flux passent indisponibles après 5 minutes puis sont retirés après 1 heure.
- Icônes pour toutes les entités, textes français et anglais complets.

## 1.9.0

- **Reconfigurer** : changez d'arrêt, ou de personne suivie pour « Arrêts autour de moi », sans supprimer l'intégration. Les entités et les automatisations sont conservées ; le temps de marche est à régler pour le nouvel arrêt.

## 1.8.0

- **Capteur « Dernier bus »** et blueprint pour être prévenu avant.
- Carte : « Partir dans », dernier bus, et comparaison **bus ou scooter** avec ton trajet Waze.

## 1.7.0

- **Capteur « Partir dans »** : réglez votre temps de marche jusqu'à l'arrêt (Configurer) ; le capteur indique quand partir et ignore les bus impossibles à attraper.
- **Événement « Nouvelle perturbation »** : une notification dès qu'une perturbation apparaît, sans être prévenu en double.

## 1.6.0

- Nouveau mode **Arrêts autour de moi** : prochains passages aux arrêts proches d'une
  personne ou d'un traceur, recalculés quand elle se déplace.
- Blueprint « Prévenir quand le bus approche » et carte de tableau de bord prête à l'emploi.

## 1.5.1

- Icônes déclarées dans `icons.json` ; le capteur perturbations passe en coche verte quand il n'y en a aucune.

## 1.5.0

- Nouvelle action `palmbus.get_departures` (prochains passages renvoyés en réponse).
- Les flux temps réel sont téléchargés une seule fois pour tous les arrêts et la carte
  des bus (cache de 10 s) : moins de requêtes vers transport.data.gouv.fr.
- Coordinateurs rattachés explicitement à leur entrée (compatibilité HA 2026).
- Version minimale de Home Assistant : 2024.11.

## 1.4.3
- Nouvelle URL publique `GET /api/palmbus/lignes.geojson` (tracés seuls, filtre `?lignes=A,1`) pour afficher les lignes sur d'autres cartes, par exemple Google Map Card (`geojson_layers`).

## 1.4.2
- Carte : ne plante plus quand une autre carte du tableau de bord remplace la bibliothèque Leaflet (`L.icon is not a function`).

## 1.4.1
- Carte : fond OpenStreetMap affiché correctement dans Home Assistant (tuiles « Access blocked » corrigées).

## 1.4.0
- Nouvelle carte `custom:palmbus-carte` : tracés des lignes, arrêts, bus en temps réel et mise en avant d'une ligne, à la manière de My Bus Finder.
- Numéro du bus attendu sur chaque passage (attribut `bus`), et position du prochain bus (`latitude_bus`, `longitude_bus`).
- API `GET /api/palmbus/reseau` (plan du réseau en GeoJSON).

## 1.3.1
- Tests du config flow et des options, cache GTFS isolé entre les tests.
- Linter ruff et Dependabot dans la CI, releases GitHub automatiques.
- Lien de documentation du manifest corrigé, résumé en anglais dans le README.

## 1.3.0
- Horaires théoriques en secours du temps réel (calendrier GTFS, courses après minuit, changement d'heure, propagation des retards, courses annulées).
- Nouveaux capteurs : « prochain bus dans » (minutes) et prochain passage par ligne.
- Attribut `horaire_theorique` désormais renseigné, nouvel attribut `dans_minutes`.
- Les bus qui ne circulent plus sont supprimés de Home Assistant au bout d'une heure.
- Téléchargement des diagnostics.
- Traductions anglaises complètes.
- Version minimale de Home Assistant corrigée : 2024.4.
- Tests automatisés (pytest) dans la CI.
