# Chergui : prévoir le vent chaud du Maroc, de la donnée brute au bulletin

[![CI](https://github.com/SouleymaneDiallo04/chergui-etl/actions/workflows/ci.yml/badge.svg)](https://github.com/SouleymaneDiallo04/chergui-etl/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue)
![dbt](https://img.shields.io/badge/dbt-1.10-FF694B)
![Airflow](https://img.shields.io/badge/Airflow-3.4-017CEE)
![Kafka](https://img.shields.io/badge/Kafka-4.4%20KRaft-231F20)
![MLflow](https://img.shields.io/badge/MLflow-3-0194E2)

Le **Chergui** est un vent d'est chaud et sec qui fait bondir le thermomètre sur la côte atlantique marocaine : le 11 août 2023, il a porté Agadir à un record national de chaleur. Cette plateforme le suit de bout en bout, pour 12 villes depuis 2015 :

1. elle **ingère** chaque jour la météo observée (réanalyse ERA5) et les prévisions d'Open-Meteo, ainsi qu'un flux temps réel par **Kafka** ;
2. elle **modélise** les données dans un entrepôt **dbt** en étoile, avec un climat de référence par ville et par jour de l'année ;
3. elle **prévoit** la probabilité d'un Chergui à J+1, J+2 et J+3 avec un modèle calibré, suivi dans **MLflow** et promu seulement s'il bat le modèle en place ;
4. elle **vérifie** chaque prévision quand la vraie météo arrive, et surveille la **dérive** des données ;
5. elle **rédige** un bulletin en français et en arabe avec **Mistral**, dont chaque chiffre est contrôlé contre la base ;
6. elle **publie** le tout sur un tableau de bord, orchestré par **Airflow** en local ou par **GitHub Actions** dans le cloud.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        ERA5["Open-Meteo<br/>archive ERA5"]
        FC["Open-Meteo<br/>prévisions J+7"]
        CUR["Open-Meteo<br/>conditions actuelles"]
    end

    subgraph Ingestion
        ETL["chergui run / forecast<br/>reprises, idempotent"]
        PROD["Producteur Kafka"] --> TOPIC[["weather.current"]]
        TOPIC --> CONS["Consommateur<br/>validation, DLQ"]
    end

    subgraph PostgreSQL
        RAW[("raw · core · forecast")]
        DBT["dbt : staging → intermediate → marts<br/>étoile, climat de référence, tests"]
        MARTS[("marts")]
    end

    subgraph IA
        TRAIN["Entraînement<br/>MLflow, porte de promotion"]
        HUB[("Champion<br/>Hugging Face Hub")]
        PRED["Prédiction J+1..J+3"]
        DRIFT["Dérive (PSI)"]
        LLM["Bulletin Mistral<br/>chiffres vérifiés"]
    end

    ERA5 & FC --> ETL --> RAW
    CUR --> PROD
    CONS --> RAW
    CONS -- "Chergui en cours" --> ALERT[["chergui.alerts<br/>+ webhook"]]
    RAW --> DBT --> MARTS
    MARTS --> TRAIN --> HUB --> PRED --> RAW
    MARTS --> DRIFT
    MARTS --> LLM
    MARTS --> APP["Tableau de bord<br/>Streamlit"]
```

| Couche | Outil | Ce qu'il fait ici |
|---|---|---|
| Ingestion par lots | Python, requests, psycopg | archive ERA5 et prévisions, reprises sur 429 et 5xx, upsert qui ne réécrit que ce qui a changé |
| Temps réel | Kafka 4.4 (KRaft), confluent-kafka | observations toutes les 15 minutes, file d'erreurs (DLQ), alerte quand le Chergui souffle |
| Entrepôt | dbt 1.10 sur PostgreSQL 16 | schéma en étoile, climat de référence glissant, épisodes, vérification des prévisions, tests |
| Modèle | scikit-learn, MLflow 3 | gradient boosting calibré, comparé à la climatologie et à la persistance |
| Registre | MLflow et Hugging Face Hub | le champion n'est remplacé que s'il fait mieux sur la même période de test |
| Surveillance | PSI, dbt | dérive des variables d'entrée, score des prévisions vérifiées |
| IA générative | Mistral | bulletin bilingue, chaque nombre cité est contrôlé, repli sur un gabarit |
| Orchestration | Airflow 3.4 ou GitHub Actions | une seule ligne de commande `chergui`, deux planificateurs |
| Restitution | Streamlit, Altair | bulletin, carte du risque, historique 2015-2026, fiche du modèle |

## Ce que le modèle sait faire

La cible : demain, après-demain ou dans trois jours, la ville connaîtra-t-elle un jour de Chergui ? La règle qui définit ce jour est écrite une seule fois, en SQL, dans l'entrepôt :

- au moins **8 °C au-dessus de la normale** de cette ville pour ce jour de l'année (médiane 2015-2024, fenêtre de ±15 jours) ;
- **humidité minimale sous 20 %** ;
- **vent d'est**, entre 0 et 180°.

Les seuils sont dans une table de référence : on les change sans toucher au code.

Sur l'historique, la règle trouve **781 jours de Chergui en 472 épisodes**. Elle retrouve le record d'Agadir du 11 août 2023 : 48,1 °C, 6 % d'humidité, 17,8 °C au-dessus de la normale. Un test dbt échoue si ce jour n'est plus détecté.

**Découpage dans le temps, sans fuite :** entraînement jusqu'à fin 2023, calibration et choix du modèle sur 2024, test sur 2025-2026. Le gradient boosting a été préféré à la régression logistique sur la période de calibration, pas sur le test.

Résultats sur la période de test (135 jours de Chergui) :

| Horizon | Brier skill score | Persistance | PR-AUC | PR-AUC du hasard | ROC-AUC | Précision | Rappel |
|---|---:|---:|---:|---:|---:|---:|---:|
| J+1 | **0,165** | 0,101 | **0,316** | 0,043 | 0,948 | 30 % | 55 % |
| J+2 | **0,032** | −0,005 | 0,124 | 0,043 | 0,872 | 16 % | 24 % |
| J+3 | **0,009** | −0,016 | 0,076 | 0,043 | 0,832 | 8 % | 46 % |

Le Brier skill score se lit par rapport à la climatologie : 0 veut dire « pas mieux que la fréquence habituelle ». À J+1, le modèle fait nettement mieux que la persistance (« demain sera comme aujourd'hui »). À J+3, il reste au-dessus de la persistance mais apporte peu : l'événement est rare (4 % des jours) et se prévoit mal à trois jours. Les seuils d'alerte sont choisis sur 2024, pour le meilleur F1.

Les variables qui comptent le plus : l'écart à la normale du jour, la latitude, le vent d'est, la température maximale et l'écart moyen dans la région.

**En production**, chaque prédiction est enregistrée avec ses variables d'entrée. Quand la vraie météo arrive, dbt la compare à la prévision (`fct_forecast_verification`, `mart_forecast_skill`) : le score réel du modèle se mesure jour après jour, pas seulement sur le test.

## Le bulletin rédigé par Mistral

Un LLM qui rédige un bulletin météo peut inventer un chiffre. Ici, il ne reçoit que les faits tirés de la base, en JSON : villes, probabilités, écarts à la normale, dates en français et en arabe. Avant publication :

1. tous les nombres du texte sont extraits, chiffres arabes-indiens et virgule décimale compris ;
2. chacun doit correspondre à un fait fourni, à l'arrondi près ;
3. si un nombre n'existe pas dans les faits, le modèle reçoit la liste de ses erreurs et réécrit une fois ;
4. s'il échoue encore, ou sans clé d'API, le bulletin est produit par un gabarit.

La source du bulletin (`mistral` ou `modèle`) est enregistrée avec lui et affichée sur le tableau de bord.

## Le flux temps réel

```bash
docker compose --profile streaming up -d kafka
chergui stream-produce --interval 900      # conditions actuelles des 12 villes, toutes les 15 min
chergui stream-consume                     # validation, écriture, alerte
```

- **Producteur idempotent :** une observation renvoyée après une coupure n'est pas dupliquée.
- **Consommateur :** il valide chaque message et l'écrit en base, puis seulement valide son offset. Un message mal formé part dans `weather.current.dlq` avec la cause de l'erreur, sans bloquer le flux.
- **Alerte :** quand une ville dépasse sa normale avec un air très sec et un vent d'est, un message part sur `chergui.alerts` et sur un webhook (Discord, Slack). Une même ville n'alerte pas plus d'une fois toutes les 6 heures.

## Lancer la plateforme

Prérequis : Docker et Python 3.12 ou plus.

```bash
git clone https://github.com/SouleymaneDiallo04/chergui-etl.git && cd chergui-etl
cp .env.example .env                     # mot de passe, et au besoin MISTRAL_API_KEY
docker compose up -d db                  # PostgreSQL 16 sur localhost:5433

python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -e ".[dev,train,stream]"
export $(grep -v '^#' .env | xargs)

chergui init-db
chergui run                  # 12 villes depuis 2015 : environ 4 minutes, puis incrémental
chergui forecast             # prévisions Open-Meteo à 7 jours
chergui transform            # dbt build : modèles et tests
chergui train                # entraîne, journalise dans MLflow, promeut si meilleur
chergui predict              # probabilités J+1..J+3 du jour
chergui transform --select "fct_chergui_outlook+"
chergui bulletin             # bulletin en français et en arabe
streamlit run dashboard/app.py
```

Autres commandes : `chergui monitor` (dérive), `chergui episodes` (plus forts épisodes), `chergui runs` (journal), `chergui model push|pull` (registre Hugging Face). `chergui --help` les liste toutes.

**Avec Airflow** (image d'environ 3 Go) :

```bash
docker compose --profile airflow up -d   # http://localhost:8080, DAG chergui_daily
```

Le DAG enchaîne ingestion, entrepôt, réentraînement le lundi, prédiction, vérification, dérive et bulletin. Une tâche en échec déclenche l'alerte.

## Déploiement gratuit dans le cloud

| Élément | Service | Rôle |
|---|---|---|
| Base | Neon (PostgreSQL) | entrepôt complet ; le tableau de bord lit avec un rôle en lecture seule |
| Planification | GitHub Actions | `daily.yml` chaque matin, `train.yml` chaque lundi, `deploy.yml` à chaque mise à jour |
| Modèle | Hugging Face Hub | le champion et sa fiche, avec ses métriques |
| Tableau de bord | Hugging Face Spaces | application Streamlit publique |
| Documentation des données | GitHub Pages | `dbt docs` : lignage et description de chaque table |

Secrets GitHub attendus : `DATABASE_URL`, `DATABASE_URL_READONLY`, `MISTRAL_API_KEY`, `HF_TOKEN`, et en option `CHERGUI_ALERT_WEBHOOK`. Variables : `CHERGUI_MODEL_REPO` et `CHERGUI_SPACE`. Aucun secret n'est dans le code ni dans l'historique. Le rôle en lecture seule se crée avec `scripts/create_readonly_role.sql`.

## Qualité et tests

- **dbt :** unicité et non-nullité des clés, bornes physiques, relations entre tables, fraîcheur de la source (avertissement à 9 jours, échec à 15), épisodes qui ne se chevauchent pas, détection du record d'Agadir.
- **Python :** 50 tests, dont l'absence de fuite d'information dans les variables, le contrôle des chiffres du bulletin, la DLQ du flux et 5 tests d'intégration sur un vrai PostgreSQL.
- **CI :** ruff, tests sur Python 3.12 et 3.13, chargement réel de 10 ans d'Agadir suivi de `dbt build`, chargement du DAG dans Airflow 3.4, construction de l'image Docker.

## Structure

```
chergui/            ingestion, flux Kafka, alertes, bulletin, ligne de commande
chergui/ml/         variables, entraînement, évaluation, prédiction, dérive, registre
warehouse/          projet dbt : staging, intermediate, marts, seeds, tests
orchestration/      image et DAG Airflow, test du DAG
dashboard/          application Streamlit, déployée telle quelle sur Spaces
sql/                migrations PostgreSQL
.github/workflows/  CI, pipeline quotidien, entraînement hebdomadaire, déploiement
```

## Limites

- **Réanalyse, pas stations :** ERA5 a une maille d'environ 25 km. Les records locaux peuvent différer de quelques degrés ; le record officiel d'Agadir est de 50,4 °C à la station.
- **Vent journalier moyen :** un Chergui qui se lève l'après-midi peut passer inaperçu dans la direction moyenne du jour.
- **Prévoir à partir de prévisions :** le modèle est entraîné sur des observations, mais en production ses variables viennent des prévisions d'Open-Meteo, moins exactes. L'archive des prévisions passées était trop lacunaire (humidité et vent manquants) pour s'entraîner dessus. La vérification en production mesure cet écart.
- **Événement rare :** 135 jours de Chergui sur la période de test, répartis inégalement entre les villes. Les scores par ville restent indicatifs.

## Sources et licence

Données météo : [Open-Meteo](https://open-meteo.com/) (archive ERA5 de Copernicus et prévisions), sous licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Contour du Maroc : [Natural Earth](https://www.naturalearthdata.com/), domaine public. Code sous licence MIT.
