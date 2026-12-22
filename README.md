<p align="center"><img src="custom_components/palmbus/brand/logo@2x.png" alt="Palm Bus" width="220"></p>

<h1 align="center">🌴🚌 Palm Bus pour Home Assistant</h1>

<p align="center">
  <b>Les prochains bus de Cannes Pays de Lérins, en temps réel, dans Home Assistant.</b><br>
  Horaires temps réel et théoriques, bus sur la carte, perturbations, « Partir dans », dernier bus.
</p>

<p align="center">
  <a href="https://github.com/Dujonkev/palmbus/releases/latest"><img src="https://img.shields.io/github/v/release/Dujonkev/palmbus?label=version" alt="Dernière version"></a>
  <img src="https://img.shields.io/badge/Marketplace-officiel-41BDF5.svg" alt="Dans le Marketplace officiel">
  <img src="https://img.shields.io/badge/Home%20Assistant-2025.2%2B-blue.svg" alt="Home Assistant 2025.2+">
  <a href="https://github.com/Dujonkev/palmbus/actions/workflows/validate.yaml"><img src="https://github.com/Dujonkev/palmbus/actions/workflows/validate.yaml/badge.svg" alt="Validation"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/Dujonkev/palmbus" alt="Licence MIT"></a>
</p>

<p align="center"><i>English summary at the <a href="#-english">end of this page</a>.</i></p>

Intégration **non officielle** pour le réseau **Palm Bus** (Cannes, Le Cannet, Mandelieu-La Napoule, Mougins, Théoule-sur-Mer), basée sur les flux open data **GTFS** et **GTFS-Realtime**. Tout se configure depuis l'interface, sans YAML.


<p align="center"><img src="docs/apercu.png" alt="Aperçu" width="900"></p>

## Sommaire

- [Démarrage rapide](#-démarrage-rapide)
- [Fonctionnalités](#-fonctionnalités)
- [Installation](#-installation)
- [Suivre un arrêt](#-suivre-un-arrêt)
- [Arrêts autour de moi](#-arrêts-autour-de-moi)
- [Bus en temps réel sur la carte](#-bus-en-temps-réel-sur-la-carte)
- [Carte du réseau](#-carte-du-réseau-custompalmbus-carte)
- [Carte « Prochains bus » prête à l'emploi](#-carte--prochains-bus--prête-à-lemploi)
- [Automatisations et blueprints](#-automatisations-et-blueprints)
- [Action `palmbus.get_departures`](#️-action-palmbusget_departures)
- [Dépannage](#-dépannage)
- [Développement](#-développement)

## 🚀 Démarrage rapide

1. **Installer** depuis le Marketplace, puis redémarrer Home Assistant :

   **Paramètres → Marketplace**, cherchez **Palm Bus** et installez-le.

2. **Ajouter un arrêt** :

   [![Ajouter l'intégration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=palmbus)

   Recherchez votre arrêt (par exemple « Blanchisserie ») et choisissez les lignes à suivre.

3. **Afficher** le capteur « Prochain bus dans » sur un tableau de bord, ou collez la [carte prête à l'emploi](#-carte--prochains-bus--prête-à-lemploi).

## ✨ Fonctionnalités

| | |
| --- | --- |
| 🕒 **Prochains passages** | Par arrêt et par ligne, en temps réel quand le flux le permet, sinon à l'horaire théorique (retards reportés, courses annulées retirées). |
| ⏱️ **Prochain bus dans** | Les minutes avant le prochain bus : idéal pour un tableau de bord ou une notification. |
| 🚶 **Partir dans** | Quand partir de chez vous pour attraper un bus, d'après votre temps de marche jusqu'à l'arrêt. |
| 🌙 **Dernier bus** | Le dernier bus de la soirée à votre arrêt, bus de nuit compris. |
| ⚠️ **Perturbations** | Le nombre de perturbations en cours, et un événement à chaque nouvelle perturbation. |
| 📍 **Arrêts autour de moi** | Les passages aux arrêts proches d'une personne, recalculés quand elle se déplace. |
| 🗺️ **Bus sur la carte** | Chaque bus en circulation sur la carte de Home Assistant, à la couleur de sa ligne, avec sa direction. |
| 🧭 **Carte du réseau** | Carte `custom:palmbus-carte` fournie : tracés des lignes, arrêts et bus qui se déplacent en direct. |
| 🔢 **Numéro du bus** | Le numéro du bus attendu sur chaque passage (« 14 min · bus 427 »). |
| 🤖 **Blueprints et action** | « Bus qui approche », « Dernier bus », et l'action `palmbus.get_departures` pour vos scripts ou l'assistant vocal. |

Les données temps réel sont rafraîchies toutes les 30 secondes (bus sur la carte : 15 secondes). Les données statiques (arrêts, lignes, horaires) sont mises en cache et actualisées chaque jour.

## 📦 Installation

### Avec le Marketplace (recommandé)

1. **Paramètres → Marketplace**, cherchez **Palm Bus**.
2. Installez **Palm Bus**, puis redémarrez Home Assistant.

### Manuelle

1. Copiez `custom_components/palmbus` dans le dossier `custom_components` de votre configuration.
2. Redémarrez Home Assistant.

Prérequis : Home Assistant **2025.2 ou ultérieur**.

## 🚏 Suivre un arrêt

**Paramètres → Appareils et services → Ajouter une intégration → Palm Bus → Suivre un arrêt**, puis recherchez l'arrêt et choisissez les lignes (vide = toutes).

Chaque arrêt crée :

| Entité | Description |
|---|---|
| `sensor.<arret>_prochain_passage` | Horaire du prochain bus (timestamp), avec la liste des prochains passages en attribut |
| `sensor.<arret>_prochain_bus_dans` | Minutes avant le prochain bus (0 = à l'approche) |
| `sensor.<arret>_retard_du_prochain_bus` | Retard en minutes du prochain bus (`unknown` si inconnu / théorique) |
| `sensor.<arret>_prochain_passage_ligne_<n>` | Prochain passage d'une ligne donnée (un capteur par ligne suivie) |
| `sensor.<arret>_partir_dans` | Minutes avant de partir pour attraper le prochain bus atteignable |
| `binary_sensor.<arret>_c_est_le_moment_de_partir` | Actif (`on`) quand il reste 2 minutes ou moins avant de devoir partir |
| `sensor.<arret>_dernier_bus` | Dernier bus de la soirée (horaire théorique, bus de nuit compris) |
| `sensor.<arret>_perturbations` | Nombre de perturbations actives sur les lignes de l'arrêt |
| `binary_sensor.<arret>_perturbation_en_cours` | Actif (`on`) dès qu'une perturbation touche l'arrêt ou ses lignes |
| `binary_sensor.<arret>_flux_temps_reel` | Diagnostic : indique si le flux temps réel GTFS-RT répond |
| `button.<arret>_actualiser_les_donnees_gtfs` | Diagnostic : force le rechargement immédiat du GTFS statique |
| `event.<arret>_nouvelle_perturbation` | Se déclenche à chaque **nouvelle** perturbation (ligne, titre, description) |

Lors de la recherche d'un arrêt, l'assistant affiche les **lignes et directions** desservies par chaque quai pour éviter toute confusion de sens. Si un arrêt configuré (ou une entité suivie en mode « Arrêts autour de moi ») disparaît, une **Réparation** Home Assistant vous prévient automatiquement.

**Changer d'arrêt** : menu ⋮ de l'entrée → **Reconfigurer**. Les entités et automatisations sont conservées.

**Options** (bouton **Configurer** de l'arrêt) :
- **Lignes suivies** : les capteurs des lignes retirées sont supprimés automatiquement.
- **Temps de marche jusqu'à l'arrêt** : utilisé par « Partir dans », qui ignore les bus impossibles à attraper.
- **Nombre de prochains passages** : taille de la liste `prochains_passages` du capteur « Prochain passage ».

<details>
<summary>Exemple d'attributs du capteur « Prochain passage »</summary>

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

`temps_reel: false` signifie que l'horaire affiché est l'horaire théorique (course absente du flux temps réel, ou flux indisponible).
</details>

## 📍 Arrêts autour de moi

**Ajouter l'intégration → Palm Bus → Arrêts autour de moi** : choisissez une personne (ou un traceur), un rayon (400 m par défaut) et le nombre d'arrêts. Rayon et nombre d'arrêts restent modifiables avec **Configurer**. L'intégration retient les arrêts les plus proches (les deux quais d'un arrêt comptent pour un) et fusionne leurs prochains passages, temps réel compris. Tout est recalculé dès que la position bouge de plus de 50 m.

Entités créées : **Prochain passage**, **Prochain bus dans**, **Perturbations** et **Arrêt le plus proche** (distance et arrêts retenus en attributs). Chaque passage indique son arrêt (`nom_arret`) et sa distance (`distance_arret_m`).

## 🚌 Bus en temps réel sur la carte

**Ajouter l'intégration → Palm Bus → Bus en temps réel sur la carte**, puis choisissez les lignes à afficher (vide = toutes).

Chaque bus devient une entité `device_tracker.palm_bus_bus_en_temps_reel_bus_<numéro>` affichée sur la carte :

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

Un bus absent du flux depuis plus de 5 minutes devient indisponible. Après une heure sans nouvelles (fin de service), son entité est supprimée, puis recréée quand il reprend du service : pas d'entités « fantômes ». Avec une carte filtrée (par exemple `auto-entities`), utilisez le motif `device_tracker.palm_bus_bus_en_temps_reel_*`.

## 🧭 Carte du réseau (`custom:palmbus-carte`)

La carte est servie et chargée automatiquement par l'intégration : rien à ajouter dans les ressources. Ajoutez une carte **Manuel** :

```yaml
type: custom:palmbus-carte
titre: Palm Bus
hauteur: 450                 # en pixels
lignes: ["A", "1", "2"]      # facultatif : n'afficher que ces lignes
arrets: true                 # arrêts visibles à partir du zoom 15 (zoom_arrets)
zoom: 14                     # centrée sur la maison (ou centre: [43.55, 6.97])
barre_lignes: true           # pastilles des lignes : un clic met la ligne en avant
afficher_perturbations: true # bannière des perturbations actives sur les lignes filtrées
```

- **Éditeur visuel intégré** : configurez la carte directement depuis le sélecteur de cartes Lovelace, sans YAML.
- **100 % autonome** : Leaflet 1.9.4 est embarqué localement dans l'intégration (aucune dépendance CDN externe).
- **Arrêts interactifs** : cliquez sur un arrêt pour afficher les **prochains passages en direct**.
- **Suivi d'un bus et recentrage** : boutons intégrés sur la carte pour verrouiller la vue sur un bus en mouvement ou recentrer instantanément.
- **Perturbations actives** : lorsqu'une ou plusieurs lignes sont filtrées ou sélectionnées, une bannière affiche les perturbations en cours.
- Les **tracés** viennent du GTFS (`shapes.txt`) ; à défaut, les arrêts de chaque ligne sont reliés dans l'ordre.
- Les **bus** affichés sont ceux de l'entrée « Bus en temps réel sur la carte » ; un clic ouvre la fiche du bus (ou le suit en mode suivi).
- En thème sombre, le fond de carte passe en mode nuit.

<details>
<summary>Réutiliser les tracés sur une autre carte (GeoJSON)</summary>

- Plan complet du réseau (API authentifiée) : `GET /api/palmbus/reseau`.
- Tracés seuls, sans authentification : `GET /api/palmbus/lignes.geojson` (filtre facultatif `?lignes=A,1,2`), avec la couleur de chaque ligne en propriété `stroke`.

Exemple avec Google Map Card :

```yaml
geojson_layers:
  - url: /api/palmbus/lignes.geojson?lignes=2
    stroke_color: "#3FB5E8"
    stroke_width: 4
```
</details>

## 🃏 Carte dédiée (`custom:palmbus-horaires-card`)

<p align="center"><img src="docs/carte.png" alt="Carte Palm Bus, thèmes clair et sombre" width="720"></p>

Panneau des prochains passages : couleur des lignes, temps réel, retard, perturbations et rappel **« Pars maintenant »** selon ton temps de marche. Option `max` pour le nombre de bus affichés.

La carte est fournie et chargée automatiquement par l'intégration. Tableau de bord → **Modifier** → **+ Ajouter une carte** → cherche « Palm Bus », ou en YAML :

```yaml
type: custom:palmbus-horaires-card
```

Elle retrouve les entités toute seule. Avec plusieurs appareils, choisis le bon dans l'éditeur de la carte.

## 🎨 Carte « Prochains bus » prête à l'emploi

Uniquement des cartes natives : rien à installer. **Tableau de bord → ✏️ Modifier → + Ajouter une carte → Manuel**, puis collez le YAML (aussi dans [`examples/carte-dashboard.yaml`](examples/carte-dashboard.yaml)). Remplacez `blanchisserie` par le nom de votre arrêt.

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
  # Bus ou scooter ? Remplace sensor.mon_trajet_scooter par ton capteur de trajet (Waze, en minutes).
  - type: markdown
    content: |-
      {% set bus = states('sensor.palm_bus_blanchisserie_prochain_bus_dans') | int(-1) %}
      {% set waze = states('sensor.mon_trajet_scooter') | float(-1) %}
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

**Autre carte : arrêts autour de moi.** Pour une entrée « Arrêts autour de moi » : arrêt le plus proche, prochain bus, perturbations et tableau des prochains passages avec la distance de chaque arrêt. YAML : [`examples/carte-arrets-autour.yaml`](examples/carte-arrets-autour.yaml).

## 🤖 Automatisations et blueprints

| Blueprint | Rôle | Import |
| --- | --- | --- |
| **Prévenir quand le bus approche** | Notification quand le prochain bus passe sous X minutes, sur une plage horaire et des jours choisis, pour une ligne ou toutes | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fpalmbus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpalmbus%2Fbus_approche.yaml) |
| **Prévenir avant le dernier bus** | Notification X minutes avant le dernier bus de la soirée | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fpalmbus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpalmbus%2Fdernier_bus.yaml) |
| **C'est l'heure de partir** | Notification quand « Partir dans » arrive sous X minutes : le bus atteignable, compte tenu du temps de marche, pour une ligne ou toutes | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fpalmbus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpalmbus%2Fpartir_maintenant.yaml) |
| **Perturbation sur ma ligne** | Notification à chaque nouvelle perturbation sur les lignes choisies, avec le titre et le détail | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fpalmbus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpalmbus%2Fperturbation_ligne.yaml) |

Après l'import : **Paramètres → Automatisations et scènes → Blueprints**, puis créez l'automatisation.


## 🗣️ Action `palmbus.get_departures`

Renvoie les prochains passages d'un arrêt dans une variable, pour un script, une notification ou l'assistant vocal :

```yaml
actions:
  - action: palmbus.get_departures
    data:
      config_entry_id: <choisir l'arrêt dans l'éditeur>
      line: "2"            # facultatif
      limit: 3             # facultatif (5 par défaut)
      walk_minutes: 5      # facultatif (temps de marche)
      only_reachable: true # facultatif (ignore les bus trop proches)
    response_variable: bus
  - action: notify.mobile_app_mon_telephone
    data:
      message: "{{ bus.summary }}"
```

Chaque réponse inclut un champ **`summary`** prêt à être lu par **Assist**, ainsi que la liste `passages` (`ligne`, `direction`, `horaire_theorique`, `horaire_estime`, `dans_minutes`, `temps_reel`, `retard_minutes`, `bus`, plus `atteignable` / `partir_dans_minutes` si un temps de marche est fourni, et `arret` / `distance_m` en mode « Arrêts autour de moi »).

## 🩺 Dépannage

<details>
<summary>Les horaires affichent 🕒 (théorique) au lieu de 🛰️ (temps réel)</summary>

La course n'apparaît pas dans le flux temps réel, ou le flux est momentanément indisponible. L'intégration affiche alors l'horaire théorique, en reportant les retards connus.
</details>

<details>
<summary>La carte du réseau n'affiche aucun bus</summary>

Ajoutez l'entrée **Bus en temps réel sur la carte** (Ajouter l'intégration → Palm Bus). La nuit, hors service, aucun bus n'est en circulation.
</details>

<details>
<summary>Télécharger les diagnostics</summary>

**Paramètres → Appareils et services → Palm Bus → ⋮ → Télécharger les diagnostics** : version du GTFS, horaires chargés pour l'arrêt, état du temps réel, prochains passages calculés. Joignez ce fichier à une [issue](https://github.com/Dujonkev/palmbus/issues).
</details>

## 🧪 Développement

```bash
pip install -r requirements_test.txt
pytest
ruff check .
```

Les tests s'appuient sur un petit réseau GTFS fictif (`tests/conftest.py`) et des flux GTFS-RT construits à la main. GitHub Actions lance les tests, Ruff, hassfest et la validation HACS à chaque modification.

Pour publier une version : mettez à jour `version` dans `manifest.json` et le [journal des versions](CHANGELOG.md), puis poussez un tag `vX.Y.Z` : la release GitHub est créée automatiquement.

## 🗺️ Source des données

Jeux de données GTFS et GTFS-RT du réseau Palm Bus publiés sur [data.gouv.fr](https://www.data.gouv.fr/datasets/horaires-theoriques-et-temps-reel-gtfs-gtfs-rt-du-reseau-palmbus-cannes-pays-de-lerins/). Les flux temps réel sont téléchargés une seule fois pour tous les arrêts et la carte (cache de 10 secondes).

## ⚠️ Avertissement et licence

Projet communautaire **non officiel**, sans lien avec Palm Bus, la Communauté d'Agglomération Cannes Pays de Lérins ou Home Assistant / Open Home Foundation. Distribué sous licence [MIT](LICENSE). Historique des versions : [CHANGELOG.md](CHANGELOG.md).

## 🇬🇧 English

**Palm Bus** is an unofficial Home Assistant integration for the Palm Bus public transport network (Cannes Pays de Lérins, France), built on the open GTFS and GTFS-Realtime feeds.

- UI-only setup with platform/direction disambiguation and automatic Repair issues when a stop or tracked entity disappears.
- Sensors & binary sensors per stop and per line: next departure, "next bus in N minutes", next bus delay, "leave in" (based on your walking time), last bus of the night, disruptions, real-time connectivity diagnostic, and a GTFS refresh button.
- "Stops around me" mode following a person, and a live map of every bus (`device_tracker` entities).
- Bundled `custom:palmbus-carte` card (v2): local offline Leaflet 1.9.4, visual editor, route shapes in line colours, clickable stops with live departures, disruption banner, follow-bus & recenter controls.
- `palmbus.get_departures` action with `walk_minutes`, `only_reachable`, and Assist-ready `summary`, blueprints, diagnostics and English/French translations.

Install it from the Home Assistant Marketplace (**Settings → Marketplace**, search for *Palm Bus*), restart Home Assistant, then add **Palm Bus** from **Settings → Devices & services**. Requires Home Assistant 2025.2 or newer.
