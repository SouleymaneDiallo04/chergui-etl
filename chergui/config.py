"""Configuration : villes suivies, base de données, dossiers."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CITIES_FILE = ROOT / "config" / "cities.yaml"
SQL_DIR = ROOT / "sql"
RAW_DIR = Path(os.environ.get("CHERGUI_RAW_DIR", ROOT / "data" / "raw"))

DEFAULT_DATABASE_URL = "postgresql://chergui:chergui@localhost:5433/chergui"

# Premier jour chargé lors d'un premier lancement.
HISTORY_START = date.fromisoformat(os.environ.get("CHERGUI_HISTORY_START", "2015-01-01"))

# L'archive d'Open-Meteo (réanalyse ERA5) est publiée avec quelques jours de retard.
ARCHIVE_LAG_DAYS = 6


@dataclass(frozen=True)
class City:
    slug: str
    name: str
    name_ar: str
    region: str
    lat: float
    lon: float
    coastal: bool


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def load_cities(path: Path = CITIES_FILE) -> list[City]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    cities = [City(**c) for c in data["cities"]]
    slugs = [c.slug for c in cities]
    if len(slugs) != len(set(slugs)):
        raise ValueError(f"slug en double dans {path}")
    return cities
