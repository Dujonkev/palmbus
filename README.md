<p align="center"><img src="custom_components/palmbus/brand/logo@2x.png" alt="Palm Bus" width="220"></p>

# 🌴🚌 Palm Bus – Home Assistant

Intégration Home Assistant non officielle pour le réseau de transport en commun **Palm Bus** (Cannes Pays de Lérins), basée sur les flux **GTFS** et **GTFS-Realtime** publiés en open data.

[![Validate](https://github.com/Dujonkev/palmbus/actions/workflows/validate.yaml/badge.svg)](https://github.com/Dujonkev/palmbus/actions/workflows/validate.yaml)
[![HACS](https://img.shields.io/badge/HACS-custom-41BDF5.svg)](https://hacs.xyz)
![Home Assistant 2024.11+](https://img.shields.io/badge/Home%20Assistant-2024.11%2B-blue.svg)

*English summary at the [end of this page](#-english).*

![Palm Bus](custom_components/palmbus/brand/logo.png)

## ✨ Fonctionnalités

- Configuration entièrement via l'interface Home Assistant (`config_flow`), sans YAML.
- Suivi d'un ou plusieurs arrêts de bus, avec filtrage par ligne.
- Un capteur **prochain passage** par arrêt (`device_class: timestamp`) avec l'horaire du prochain bus, temps réel si disponible.
- Un capteur **« prochain bus dans »** (en minutes), idéal pour un tableau de bord ou une automatisation (« prévenir quand le bus est à 5 min »).
- Un capteur **par ligne** suivie à l'arrêt (« Prochain passage ligne 2 », « … ligne 21 »…).
- **Horaires théoriques en secours** : si une course n'apparaît pas dans le flux temps réel (ou si le flux est en panne), l'horaire théorique du GTFS est affiché (`temps_reel: false`). Les retards annoncés sur les arrêts précédents sont reportés sur votre arrêt, et les courses annulées ou ne desservant pas l'arrêt sont retirées.
- Attributs détaillés sur chaque capteur : ligne, direction, horaire théorique, horaire estimé, retard, couleur de la ligne, et la liste des prochains passages à venir.
- Un capteur **perturbations** par arrêt, avec le nombre de perturbations en cours sur les lignes concernées.
- 🗺️ **Bus en temps réel sur la carte** : chaque bus en circulation apparaît sur la carte de Home Assistant, avec une pastille à la couleur de sa ligne, son numéro et une flèche de direction (mise à jour toutes les 15 secondes).
- 🧭 **Carte du réseau `custom:palmbus-carte`** (fournie avec l'intégration, inspirée de [My Bus Finder](https://mybusfinder.fr/app/)) : tracé de chaque ligne à sa couleur, arrêts avec leurs lignes, bus en temps réel qui glissent d'une position à l'autre, et barre de lignes pour mettre une ligne en avant.
- 🔢 **Numéro du bus attendu** sur chaque passage (« 14 min · bus 427 »), avec sa position pour le prochain bus.
- Rafraîchissement automatique des données en temps réel (toutes les 30 secondes par défaut).
- Données statiques (arrêts, lignes, horaires théoriques) mises en cache et rafraîchies toutes les 24 heures.
- Logo et icônes dédiés, intégrés nativement dans Home Assistant (page Intégrations).

## 📦 Installation

### Via HACS (dépôt personnalisé)

1. Dans HACS, ajoutez ce dépôt comme dépôt personnalisé (type *Intégration*) : `https://github.com/Dujonkev/palmbus`
2. Installez l'intégration **Palm Bus**.
3. Redémarrez Home Assistant.

### Manuelle

1. Copiez le dossier `custom_components/palmbus` dans le dossier `custom_components` de votre configuration Home Assistant.
2. Redémarrez Home Assistant.

## ⚙️ Configuration

1. Allez dans **Paramètres → Appareils et services → Ajouter une intégration**.
2. Recherchez **Palm Bus**.
3. Recherchez et sélectionnez le ou les arrêts à suivre, puis, si besoin, filtrez par ligne.

Chaque arrêt configuré crée les capteurs suivants :

| Capteur | Description |
|---|---|
| `sensor.<arret>_prochain_passage` | Horaire du prochain bus (timestamp), avec la liste des prochains passages en attribut |
| `sensor.<arret>_prochain_bus_dans` | Minutes avant le prochain bus (0 = à l'approche) |
| `sensor.<arret>_prochain_passage_ligne_<n>` | Prochain passage d'une ligne donnée (un capteur par ligne suivie) |
| `sensor.<arret>_perturbations` | Nombre de perturbations en cours sur les lignes de cet arrêt |
| `sensor.<arret>_partir_dans` | Minutes avant de partir pour attraper le prochain bus atteignable (tient compte du **temps de marche** réglé dans les options) |
| `sensor.<arret>_dernier_bus` | Dernier bus de la soirée à cet arrêt (horaire théorique, bus de nuit compris) |
| `event.<arret>_nouvelle_perturbation` | Se déclenche à chaque **nouvelle** perturbation (ligne, titre, description) : idéal pour une notification |

La liste des lignes suivies (et donc des capteurs par ligne) se modifie dans les **options** de l'arrêt ; les capteurs des lignes retirées sont supprimés automatiquement.

### Exemple d'attributs du capteur « prochain passage »

```yaml
nom_arret: Blanchisserie
ligne: "2"
direction: Blanchisserie
horaire_theorique: "2026-09-03T22:03:00+00:00"
horaire_estime: "2026-09-03T22:05:54+00:00"
temps_reel: true
retard_minutes: 3
couleur_ligne: "#3fb5e8"
bus: "427"
latitude_bus: 43.5531
longitude_bus: 6.9712
dans_minutes: 4
prochains_passages:
  - ligne: "2"
    direction: Blanchisserie
    horaire_theorique: "2026-09-03T22:03:00+00:00"
    horaire_estime: "2026-09-03T22:05:54+00:00"
    temps_reel: true
    retard_minutes: 3
    couleur_ligne: "#3fb5e8"
    dans_minutes: 4
  - ligne: "2"
    direction: Les Bastides
    horaire_theorique: "2026-09-03T22:20:00+00:00"
    horaire_estime: "2026-09-03T22:20:00+00:00"
    temps_reel: false
    retard_minutes: null
    couleur_ligne: "#3fb5e8"
    dans_minutes: 18
```

## 📍 Arrêts autour de moi

**Ajouter l'intégration → Arrêts autour de moi** : choisis une personne (ou un traceur),
un rayon (400 m par défaut) et le nombre d'arrêts à suivre. L'intégration retient les
arrêts les plus proches de cette position (les deux quais d'un arrêt comptent pour un)
et fusionne leurs prochains passages, temps réel compris. Tout se recalcule dès que la
position bouge de plus de 50 m.

Entités créées : **Prochain passage**, **Prochain bus dans**, **Perturbations** et
**Arrêt le plus proche** (avec la distance et la liste des arrêts retenus). Chaque
passage indique son arrêt (`nom_arret`) et sa distance (`distance_arret_m`) ;
l'action `palmbus.get_departures` les renvoie aussi (`arret`, `distance_m`).

## 🚌 Bus en temps réel sur la carte

1. **Paramètres → Appareils et services → Ajouter une intégration → Palm Bus**.
2. Choisissez **« Bus en temps réel sur la carte »**, puis les lignes à afficher (vide = toutes).

Chaque bus devient une entité `device_tracker.palm_bus_bus_en_temps_reel_bus_<numéro>` visible sur la carte,
avec les attributs suivants :

```yaml
vehicule: "457"
ligne: A
direction: Gare SNCF de Cannes
statut: En route vers
arret: Passero
vitesse_kmh: 25.2
cap: 2
couleur_ligne: "#00e5ff"
derniere_position: "2026-10-09T18:55:19+00:00"
```

Un bus absent du flux depuis plus de 5 minutes devient indisponible et disparaît de la carte.
Au bout d'une heure sans nouvelles (fin de service), son entité est supprimée : elle sera recréée automatiquement quand le bus reprendra du service. Plus d'entités « fantômes » qui s'accumulent.
Avec une carte filtrée (ex. `auto-entities`), utilisez le motif `device_tracker.palm_bus_bus_en_temps_reel_*`.

## 🧭 Carte du réseau (`custom:palmbus-carte`)

La carte est servie par l'intégration et chargée automatiquement : rien à ajouter dans les ressources du tableau de bord.
Après mise à jour et redémarrage, ajoutez une carte **Manuel** :

```yaml
type: custom:palmbus-carte
titre: Palm Bus
hauteur: 450          # en pixels
lignes: ["A", "1", "2"] # facultatif : n'afficher que ces lignes
arrets: true          # arrêts visibles à partir du zoom 15 (zoom_arrets)
zoom: 14              # centrée sur la maison (ou centre: [43.55, 6.97])
barre_lignes: true    # pastilles des lignes : un clic met la ligne en avant
```

- Les **tracés** viennent du GTFS (`shapes.txt`) ; si le réseau n'en publie pas, les arrêts de chaque ligne sont reliés dans l'ordre.
- Les **bus** sont ceux de l'entrée « Bus en temps réel sur la carte » (à ajouter si ce n'est pas déjà fait) ; un clic ouvre la fiche du bus.
- En thème sombre, le fond de carte passe automatiquement en mode nuit.
- Le plan du réseau est aussi disponible en GeoJSON via l'API authentifiée `GET /api/palmbus/reseau`.
- Les tracés seuls (données publiques) sont servis sans authentification sur `GET /api/palmbus/lignes.geojson` (filtre facultatif `?lignes=A,1,2`), avec la couleur de chaque ligne en propriété `stroke`. Exemple avec Google Map Card :

  ```yaml
  geojson_layers:
    - url: /api/palmbus/lignes.geojson?lignes=2
      stroke_color: "#3FB5E8"
      stroke_width: 4
  ```

## 🗣️ Action `palmbus.get_departures`

Renvoie les prochains passages d'un arrêt dans une variable, pratique pour un script,
une notification ou l'assistant vocal :

```yaml
actions:
  - action: palmbus.get_departures
    data:
      config_entry_id: <choisir l'arrêt dans l'éditeur>
      line: "2"     # facultatif
      limit: 3      # facultatif (5 par défaut)
    response_variable: bus
  - action: notify.mobile_app_mon_telephone
    data:
      message: >-
        Prochain {{ bus.passages[0].ligne }} vers {{ bus.passages[0].direction }}
        dans {{ bus.passages[0].dans_minutes }} min
```

Chaque passage contient `ligne`, `direction`, `horaire_theorique`, `horaire_estime`,
`dans_minutes`, `temps_reel`, `retard_minutes` et `bus`.

## 🎨 Carte prête à l'emploi

Uniquement des cartes natives de Home Assistant : rien à installer. Tableau de bord →
✏️ **Modifier** → **+ Ajouter une carte** → **Manuel**, puis colle le YAML ci-dessous
(aussi dans [`examples/carte-dashboard.yaml`](examples/carte-dashboard.yaml)).

<details>
<summary>Afficher le YAML de la carte</summary>

```yaml
# Carte « Prochains bus » prête à l'emploi (cartes natives de Home Assistant uniquement).
# Remplace « blanchisserie » par le nom de ton arrêt (tel qu'il apparaît dans les entités).
type: vertical-stack
cards:
  - type: heading
    heading: Blanchisserie
    icon: mdi:bus-stop
    badges:
      - type: entity
        entity: sensor.palm_bus_blanchisserie_perturbations
        show_state: true
        visibility:
          - condition: numeric_state
            entity: sensor.palm_bus_blanchisserie_perturbations
            above: 0
  - type: tile
    entity: sensor.palm_bus_blanchisserie_prochain_bus_dans
    name: Prochain bus dans
    vertical: false
    state_content:
      - state
      - ligne
      - direction
  - type: grid
    columns: 2
    square: false
    cards:
      - type: tile
        entity: sensor.palm_bus_blanchisserie_partir_dans
        name: Partir dans
        icon: mdi:walk
        color: green
        vertical: true
      - type: tile
        entity: sensor.palm_bus_blanchisserie_dernier_bus
        name: Dernier bus
        icon: mdi:weather-night
        color: indigo
        vertical: true
        state_content:
          - state
          - ligne
  # Bus ou scooter ? Remplace le capteur Waze par ton trajet (minutes).
  - type: markdown
    content: |-
      {% set bus = states('sensor.palm_bus_blanchisserie_prochain_bus_dans') | int(-1) %}
      {% set waze = states('sensor.waze_trajet_maison_vers_cosmo') | float(-1) %}
      {% if bus >= 0 and waze >= 0 %}
      🚌 Bus dans **{{ bus }} min** · 🛵 Scooter **{{ waze | round(0) | int }} min** de trajet
      {% if bus > 15 %}→ **Le scooter est plus rapide ce soir.**{% else %}→ Le bus passe bientôt.{% endif %}
      {% endif %}
  - type: markdown
    content: |-
      {% set p = state_attr('sensor.palm_bus_blanchisserie_prochain_passage', 'prochains_passages') or [] %}
      | Ligne | Direction | Dans | |
      |:-:|:--|--:|:-:|
      {% for d in p[:6] -%}
      | **{{ d.ligne }}** | {{ d.direction }} | {{ d.dans_minutes }} min | {{ '🛰️' if d.temps_reel else '🕒' }}{{ ' +' ~ d.retard_minutes if d.retard_minutes }} |
      {% else -%}
      | | Aucun passage prévu | | |
      {% endfor %}

      <sub>🛰️ temps réel · 🕒 horaire théorique</sub>
  - type: conditional
    conditions:
      - condition: numeric_state
        entity: sensor.palm_bus_blanchisserie_perturbations
        above: 0
    card:
      type: markdown
      content: |-
        {% for a in state_attr('sensor.palm_bus_blanchisserie_perturbations', 'perturbations') or [] %}
        ⚠️ **{{ a.ligne or 'Réseau' }}** — {{ a.titre }}
        {% endfor %}
```

</details>

## 🤖 Blueprint : Prévenir quand le bus approche

[![Importer le blueprint dans Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fpalmbus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpalmbus%2Fbus_approche.yaml)

Notification quand le prochain bus passe sous X minutes, dans une plage horaire et des jours choisis, pour une ligne ou toutes. Clique sur le bouton, puis **Paramètres → Automatisations
et scènes → Blueprints → Prévenir quand le bus approche** pour créer l'automatisation.
Fichier : [`blueprints/automation/palmbus/bus_approche.yaml`](blueprints/automation/palmbus/bus_approche.yaml).

## 🌙 Blueprint : Prévenir avant le dernier bus

[![Importer le blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fpalmbus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpalmbus%2Fdernier_bus.yaml)

Une notification X minutes avant le dernier bus de la soirée.

## 🩺 Diagnostics

En cas de souci, **Paramètres → Appareils et services → Palm Bus → ⋮ → Télécharger les diagnostics** produit un résumé (version du GTFS, nombre d'horaires chargés pour l'arrêt, disponibilité du temps réel, prochains passages calculés) à joindre à une [issue](https://github.com/Dujonkev/palmbus/issues).

## 🧪 Développement

```bash
pip install -r requirements_test.txt
pytest
ruff check .   # linter, aussi lancé par la CI
```

Pour publier une version : mettre à jour `version` dans `manifest.json`, puis pousser un tag `vX.Y.Z`. La release GitHub (avec ses notes) est créée automatiquement.

Les tests s'appuient sur un petit réseau GTFS fictif (`tests/conftest.py`) et des flux GTFS-RT construits à la main ; ils sont lancés automatiquement par GitHub Actions avec hassfest et la validation HACS.

## 📝 Nouveautés

### 1.8.0

- **Capteur « Dernier bus »** et blueprint pour être prévenu avant.
- Carte : « Partir dans », dernier bus, et comparaison **bus ou scooter** avec ton trajet Waze.

### 1.7.0

- **Capteur « Partir dans »** : réglez votre temps de marche jusqu'à l'arrêt (Configurer) ; le capteur indique quand partir et ignore les bus impossibles à attraper.
- **Événement « Nouvelle perturbation »** : une notification dès qu'une perturbation apparaît, sans être prévenu en double.

### 1.6.0

- Nouveau mode **Arrêts autour de moi** : prochains passages aux arrêts proches d'une
  personne ou d'un traceur, recalculés quand elle se déplace.
- Blueprint « Prévenir quand le bus approche » et carte de tableau de bord prête à l'emploi.

### 1.5.1

- Icônes déclarées dans `icons.json` ; le capteur perturbations passe en coche verte quand il n'y en a aucune.

### 1.5.0

- Nouvelle action `palmbus.get_departures` (prochains passages renvoyés en réponse).
- Les flux temps réel sont téléchargés une seule fois pour tous les arrêts et la carte
  des bus (cache de 10 s) : moins de requêtes vers transport.data.gouv.fr.
- Coordinateurs rattachés explicitement à leur entrée (compatibilité HA 2026).
- Version minimale de Home Assistant : 2024.11.

### 1.4.3
- Nouvelle URL publique `GET /api/palmbus/lignes.geojson` (tracés seuls, filtre `?lignes=A,1`) pour afficher les lignes sur d'autres cartes, par exemple Google Map Card (`geojson_layers`).

### 1.4.2
- Carte : ne plante plus quand une autre carte du tableau de bord remplace la bibliothèque Leaflet (`L.icon is not a function`).

### 1.4.1
- Carte : fond OpenStreetMap affiché correctement dans Home Assistant (tuiles « Access blocked » corrigées).

### 1.4.0
- Nouvelle carte `custom:palmbus-carte` : tracés des lignes, arrêts, bus en temps réel et mise en avant d'une ligne, à la manière de My Bus Finder.
- Numéro du bus attendu sur chaque passage (attribut `bus`), et position du prochain bus (`latitude_bus`, `longitude_bus`).
- API `GET /api/palmbus/reseau` (plan du réseau en GeoJSON).

### 1.3.1
- Tests du config flow et des options, cache GTFS isolé entre les tests.
- Linter ruff et Dependabot dans la CI, releases GitHub automatiques.
- Lien de documentation du manifest corrigé, résumé en anglais dans le README.

### 1.3.0
- Horaires théoriques en secours du temps réel (calendrier GTFS, courses après minuit, changement d'heure, propagation des retards, courses annulées).
- Nouveaux capteurs : « prochain bus dans » (minutes) et prochain passage par ligne.
- Attribut `horaire_theorique` désormais renseigné, nouvel attribut `dans_minutes`.
- Les bus qui ne circulent plus sont supprimés de Home Assistant au bout d'une heure.
- Téléchargement des diagnostics.
- Traductions anglaises complètes.
- Version minimale de Home Assistant corrigée : 2024.4.
- Tests automatisés (pytest) dans la CI.

## 🗺️ Source des données

Cette intégration s'appuie sur les jeux de données GTFS et GTFS-RT publiés en open data pour le réseau Palmbus (Cannes Pays de Lérins) :
https://www.data.gouv.fr/datasets/horaires-theoriques-et-temps-reel-gtfs-gtfs-rt-du-reseau-palmbus-cannes-pays-de-lerins/

## ⚠️ Avertissement

Ce projet est une intégration communautaire non officielle et n'est affilié ni à Palm Bus, ni à la Communauté d'Agglomération Cannes Pays de Lérins, ni à Home Assistant / Open Home Foundation.

## 📄 Licence

Distribué sous licence MIT — voir le fichier [LICENSE](LICENSE).

## 🇬🇧 English

**Palm Bus** is an unofficial Home Assistant integration for the Palm Bus public
transport network (Cannes Pays de Lérins, France), built on the open GTFS and
GTFS-Realtime feeds.

- UI-only setup: search for a stop, pick the lines to follow, done.
- Next-departure sensors per stop and per line, a "next bus in N minutes" sensor and
  a disruptions sensor, using real-time data with a fallback to the timetable.
- Optional live map of every bus on the network (`device_tracker` entities).
- Bundled `custom:palmbus-carte` Lovelace card: route shapes in line colours, stops,
  live buses and a line picker; plus the vehicle number of each upcoming bus.
- "Leave in" sensor: minutes before you need to leave to catch the next reachable bus,
  taking your walking time (set in the options) into account.
- "Last bus" sensor: the last bus of the evening at each stop, night buses included.
- Blueprint to get notified when your bus is approaching, and a dashboard example
  comparing the bus with your scooter travel time.
- Diagnostics download and full English/French translations.

Install it through HACS (custom repository `https://github.com/Dujonkev/palmbus`,
category *Integration*), restart Home Assistant, then add **Palm Bus** from
**Settings → Devices & services**. Requires Home Assistant 2024.11 or newer. The `palmbus.get_departures` action returns the next departures of a stop as response data.
