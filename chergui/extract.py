"""Extraction : appel de l'API d'archive Open-Meteo et conservation de la réponse brute."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import City

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

DAILY_VARIABLES = (
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "wind_speed_10m_max",
    "wind_direction_10m_dominant",
    "relative_humidity_2m_min",
    "relative_humidity_2m_mean",
)

# Champs de la réponse qui varient d'un appel à l'autre sans que les données changent.
VOLATILE_KEYS = frozenset({"generationtime_ms"})


@dataclass(frozen=True)
class RawResponse:
    """Une réponse de l'API, telle que reçue, avec de quoi la retrouver."""

    city_slug: str
    start: date
    end: date
    url: str
    payload: dict
    fetched_at: datetime

    @property
    def sha256(self) -> str:
        """Empreinte du contenu, sans le temps de calcul que l'API renvoie et qui change à chaque appel."""
        content = {k: v for k, v in self.payload.items() if k not in VOLATILE_KEYS}
        canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_session() -> requests.Session:
    """Session HTTP qui réessaie sur les erreurs passagères (429, 5xx), avec attente croissante."""
    retry = Retry(
        total=5,
        backoff_factor=1.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "chergui-etl/1.0"
    return session


def year_windows(start: date, end: date) -> list[tuple[date, date]]:
    """Découpe [start, end] en fenêtres d'une année civile au plus, pour garder des réponses de taille raisonnable."""
    if start > end:
        return []
    windows = []
    cursor = start
    while cursor <= end:
        window_end = min(date(cursor.year, 12, 31), end)
        windows.append((cursor, window_end))
        cursor = date(cursor.year + 1, 1, 1)
    return windows


def fetch_city(session: requests.Session, city: City, start: date, end: date, timeout: float = 60) -> RawResponse:
    params = {
        "latitude": city.lat,
        "longitude": city.lon,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": ",".join(DAILY_VARIABLES),
        "timezone": "Africa/Casablanca",
    }
    response = session.get(ARCHIVE_URL, params=params, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise RuntimeError(f"Open-Meteo a refusé la requête pour {city.slug} : {payload.get('reason')}")
    if "daily" not in payload:
        raise RuntimeError(f"réponse sans bloc 'daily' pour {city.slug}")
    return RawResponse(
        city_slug=city.slug,
        start=start,
        end=end,
        url=response.url,
        payload=payload,
        fetched_at=datetime.now(UTC),
    )


def save_raw_file(raw: RawResponse, raw_dir: Path) -> Path:
    """Écrit la réponse brute sur disque : data/raw/<ville>/<début>_<fin>__<empreinte>.json."""
    folder = raw_dir / raw.city_slug
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{raw.start}_{raw.end}__{raw.sha256[:10]}.json"
    if not path.exists():
        path.write_text(json.dumps(raw.payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
