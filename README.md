# chergui-etl : le Chergui en données

[![CI](https://github.com/SouleymaneDiallo04/chergui-etl/actions/workflows/ci.yml/badge.svg)](https://github.com/SouleymaneDiallo04/chergui-etl/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791)

Un ETL qui récupère la météo quotidienne de **12 villes marocaines depuis 2015** (API publique Open-Meteo), la nettoie et la charge dans PostgreSQL. Il se relance sans jamais créer de doublon. Les données servent à repérer les **épisodes de Chergui**, ce vent d'est chaud et sec qui fait bondir le thermomètre sur la côte atlantique.

> Le 11 août 2023, Agadir a battu le record national de chaleur. Dans la base, ce jour-là : 48,1 °C, 6 % d'humidité, vent de nord-est. C'est 17,7 °C au-dessus de la normale d'août à Agadir. La vue `core.v_chergui_episodes` le retrouve sans qu'on le lui demande.

## Ce que fait le projet

- **Extraction :** appel de l'archive Open-Meteo (réanalyse ERA5) par ville et par année. Les erreurs passagères (429, 5xx) sont réessayées avec une attente croissante. Chaque réponse JSON est gardée telle quelle, sur disque et en base.
- **Nettoyage :** typage, valeurs hors bornes physiques mises à vide, jours où tmin dépasse tmax, lignes vides, doublons. Chaque lot produit un rapport de qualité.
- **Chargement idempotent :** clé unique `(ville, jour)` et `INSERT … ON CONFLICT DO UPDATE … WHERE … IS DISTINCT FROM`. Une ligne n'est réécrite que si une valeur a vraiment changé.
- **Incrémental :** par défaut, chaque ville reprend au lendemain du dernier jour chargé.
- **Journal des exécutions :** pour chaque lancement, le nombre d'appels, de jours reçus, insérés, mis à jour et inchangés, ou l'erreur.
- **Analyse en SQL :** normale mensuelle par ville, jours de Chergui, épisodes consécutifs.

## Architecture

```mermaid
flowchart LR
    API["API Open-Meteo<br/>archive ERA5"] -->|"GET par ville et par année<br/>reprises sur 429 / 5xx"| EX["extract.py"]
    EX -->|"JSON brut"| FILES[("data/raw/&lt;ville&gt;/*.json")]
    EX --> TR["transform.py<br/>types, bornes, doublons"]
    EX -->|"réponse brute"| RAW[("raw.weather_responses")]
    TR -->|"COPY puis upsert"| CORE[("core.daily_weather")]
    CORE --> V1["core.v_city_month_baseline"]
    V1 --> V2["core.v_chergui_days"]
    V2 --> V3["core.v_chergui_episodes"]
    EX -. compteurs .-> RUNS[("ops.etl_runs")]
```

## Schéma des tables

```mermaid
erDiagram
    CITIES ||--o{ DAILY_WEATHER : "a"
    WEATHER_RESPONSES ||--o{ DAILY_WEATHER : "source de"
    CITIES {
        text city_slug PK
        text name
        text name_ar
        text region
        numeric lat
        numeric lon
        boolean coastal
    }
    DAILY_WEATHER {
        text city_slug PK,FK
        date day PK
        real tmax_c
        real tmin_c
        real precip_mm
        real wind_max_kmh
        real wind_dir_deg
        real rh_min_pct
        real rh_mean_pct
        bigint response_id FK
        timestamptz loaded_at
        timestamptz updated_at
    }
    WEATHER_RESPONSES {
        bigint response_id PK
        text city_slug
        date request_start
        date request_end
        jsonb payload
        char payload_sha256 UK
        timestamptz first_fetched_at
        timestamptz last_fetched_at
    }
    ETL_RUNS {
        bigint run_id PK
        text status
        int api_calls
        int rows_received
        int rows_inserted
        int rows_updated
        int rows_unchanged
        text error
    }
```

Trois schémas séparent les rôles : `raw` (ce que l'API a renvoyé), `core` (données propres et vues) et `ops` (journal). La table brute garde la traçabilité : chaque jour propre pointe vers la réponse dont il vient.

## Lancer le projet

Prérequis : Docker. Python 3.12+ seulement pour lancer l'ETL hors conteneur.

```bash
git clone https://github.com/SouleymaneDiallo04/chergui-etl.git
cd chergui-etl
cp .env.example .env            # puis choisir un mot de passe dans .env
docker compose up -d db         # PostgreSQL 16 sur localhost:5433

# Tout dans Docker :
docker compose --profile etl run --rm etl init-db
docker compose --profile etl run --rm etl run            # 12 villes depuis 2015 : environ 4 minutes
docker compose --profile etl run --rm etl episodes --top 10
```

Ou en local :

```bash
python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -e ".[dev]"
export $(grep -v '^#' .env | xargs)                 # charge DATABASE_URL
chergui run                       # incrémental : reprend après le dernier jour chargé
chergui run --city agadir --start 2023-08-01 --end 2023-08-31
chergui run --full-refresh        # recharge tout l'historique
chergui runs                      # journal des exécutions
```

## Relancer sans doublon

Trois exécutions réelles à la suite, telles que les affiche `chergui runs` :

| Exécution | Ce qui a été lancé | Appels API | Jours reçus | Insérés | Mis à jour | Inchangés |
|---|---|---:|---:|---:|---:|---:|
| 1 | `chergui run` (base vide) | 144 | 52 428 | 52 428 | 0 | 0 |
| 2 | `chergui run` (incrémental) | 0 | 0 | 0 | 0 | 0 |
| 3 | `chergui run --start 2026-01-01` (recharge forcée) | 12 | 4 212 | 0 | 0 | 4 212 |

La troisième exécution relit une année entière : aucune ligne n'est dupliquée ni réécrite. Si l'archive corrige une valeur, seule cette ligne passe en « mis à jour », et son `updated_at` change ; un test d'intégration le vérifie.

Côté brut, l'empreinte SHA-256 de chaque réponse est calculée sans le champ `generationtime_ms`, qui change à chaque appel. Une même réponse relue n'est donc pas stockée deux fois.

## Détecter le Chergui

Un jour compte comme jour de Chergui si les trois conditions sont réunies :

| Condition | Seuil par défaut | Pourquoi |
|---|---|---|
| Chaleur anormale | tmax ≥ médiane du mois pour la ville + 8 °C | 40 °C est banal à Marrakech en juillet, exceptionnel à Rabat en mai |
| Air très sec | humidité relative minimale ≤ 20 % | le Chergui vient du désert |
| Vent d'est | direction dominante entre 0° et 180° | il souffle des terres vers la mer |

Les seuils vivent dans la table `core.chergui_rule` : on les ajuste par un simple `UPDATE`, sans toucher aux vues. Les jours consécutifs d'une même ville forment un épisode (méthode *gaps and islands*).

La règle est une heuristique, vérifiée sur un cas connu. À Agadir, elle retient les 11 et 12 août 2023 mais pas le 10, où il faisait déjà 45,7 °C : ce jour-là, le vent dominant venait du nord (350°), pas des terres.

## Exemples de requêtes

Toutes les requêtes sont dans [`sql/queries.sql`](sql/queries.sql). Résultats sur les données chargées (2015-01-01 au 2026-12-17).

**Les épisodes les plus marqués**

```sql
SELECT city, start_day, end_day, n_days, peak_tmax_c, peak_anomaly_c, driest_rh_pct
FROM core.v_chergui_episodes
ORDER BY peak_anomaly_c DESC, n_days DESC
LIMIT 10;
```

| Ville | Début | Fin | Jours | tmax max (°C) | Écart à la normale (°C) | HR min (%) |
|---|---|---|---:|---:|---:|---:|
| Dakhla | 2023-03-30 | 2023-04-01 | 3 | 41,9 | 19,4 | 5 |
| Rabat | 2015-05-13 | 2015-05-13 | 1 | 41,6 | 18,9 | 11 |
| Rabat | 2023-06-26 | 2023-06-26 | 1 | 43,0 | 18,7 | 7 |
| Laâyoune | 2015-05-11 | 2015-05-15 | 5 | 44,3 | 18,1 | 4 |
| Agadir | 2023-08-11 | 2023-08-12 | 2 | 48,1 | 17,7 | 6 |
| Laâyoune | 2023-03-29 | 2023-03-31 | 3 | 40,7 | 17,2 | 5 |
| Rabat | 2026-05-26 | 2026-05-26 | 1 | 39,9 | 17,2 | 9 |
| Agadir | 2015-05-11 | 2015-05-14 | 4 | 42,6 | 17,1 | 6 |
| Dakhla | 2023-10-03 | 2023-10-07 | 5 | 44,1 | 16,8 | 8 |
| Dakhla | 2024-04-11 | 2024-04-14 | 4 | 40,0 | 16,7 | 6 |

La vague de chaleur de mi-mai 2015 apparaît dans trois villes à la fois.

**Quand le Chergui frappe-t-il ?** Les 785 jours détectés se concentrent au printemps et en octobre, pas au cœur de l'été : c'est là que l'écart à la normale est le plus fort.

| Mois | jan | fév | mars | avr | mai | juin | juil | août | sept | oct | nov | déc |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Jours | 24 | 42 | 119 | 99 | 120 | 91 | 34 | 41 | 60 | 96 | 52 | 7 |

**Où ?** Les villes côtières dominent (Laâyoune 146 jours, Dakhla 142, Agadir 131), contre 2 à Errachidia : à la porte du désert, un air chaud et sec n'a rien d'anormal.

## Qualité des données

| Contrôle | Traitement |
|---|---|
| Valeur hors bornes physiques (ex. tmax hors de −25 à 55 °C) | mise à vide, la ligne reste ; compté dans le rapport |
| tmin > tmax | les deux mises à vide : impossible de savoir laquelle est fausse |
| Vent à 360° | ramené à 0° (même direction) |
| Jour sans aucune mesure | ligne retirée |
| Même jour deux fois | dernière version gardée |
| Contraintes en base | `CHECK` sur chaque mesure : une erreur qui passerait le nettoyage serait refusée par PostgreSQL |

Sur les 52 428 jours chargés, aucune valeur n'a été écartée : l'archive ERA5 est propre. Les contrôles servent de filet si la source change.

## Tests

```bash
pytest                                  # tests unitaires, sans réseau ni base
TEST_DATABASE_URL=postgresql://… pytest # + tests d'intégration sur PostgreSQL
```

19 tests, dont 5 d'intégration sur un vrai PostgreSQL, avec l'API simulée par une vraie réponse enregistrée (Agadir, août 2023) :
- une relance ne crée aucun doublon ;
- une valeur corrigée est mise à jour, pas dupliquée ;
- les exécutions réussies et échouées sont journalisées ;
- les migrations se rejouent sans erreur.

La CI GitHub Actions lance ruff, puis les tests sur Python 3.12 et 3.13 avec un service PostgreSQL, et construit l'image Docker.

## Structure

```
chergui/          extract.py · transform.py · load.py · pipeline.py · cli.py
config/           cities.yaml : les 12 villes (nom arabe, région, côtière ou non)
sql/              001_schema.sql · 002_views.sql · queries.sql
tests/            tests unitaires et d'intégration, réponse API enregistrée
```

## Limites

- Les données sont une **réanalyse** (ERA5, maille d'environ 25 km), pas des relevés de stations : les records locaux peuvent différer de quelques degrés.
- La direction « dominante » du vent est une moyenne journalière : un Chergui qui se lève l'après-midi peut passer inaperçu.
- La normale mensuelle est calculée sur l'historique chargé (2015-2026), pas sur une normale climatique de 30 ans.

## Sources et licence

Données météo : [Open-Meteo](https://open-meteo.com/) (archive ERA5 de Copernicus), sous licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Code sous licence MIT.
