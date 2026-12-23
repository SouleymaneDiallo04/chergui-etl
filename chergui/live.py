"""Prévisions numériques du jour : Open-Meteo, mêmes variables journalières que l'archive."""

from __future__ import annotations

import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg
import requests

from chergui.config import City
from chergui.extract import DAILY_VARIABLES
from chergui.transform import MEASURES, clean, payload_to_frame

log = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TZ = ZoneInfo("Africa/Casablanca")
PAST_DAYS = 3  # J-3 à J : de quoi calculer les variables « veille » et « avant-veille » du modèle
FORECAST_DAYS = 8  # J à J+7


def today_in_morocco() -> date:
    return datetime.now(TZ).date()


def fetch_forecast(session: requests.Session, city: City, timeout: float = 30) -> dict:
    params = {
        "latitude": city.lat,
        "longitude": city.lon,
        "daily": ",".join(DAILY_VARIABLES),
        "timezone": "Africa/Casablanca",
        "past_days": PAST_DAYS,
        "forecast_days": FORECAST_DAYS,
    }
    r = session.get(FORECAST_URL, params=params, timeout=timeout)
    r.raise_for_status()
    payload = r.json()
    if payload.get("error"):
        raise RuntimeError(f"Open-Meteo : {payload.get('reason')}")
    return payload


def forecast_frame(payload: dict, city_slug: str) -> pd.DataFrame:
    frame, _report = clean(payload_to_frame(payload, city_slug))
    return frame


def store_forecast(conn: psycopg.Connection, issued_on: date, city_slug: str, frame: pd.DataFrame) -> int:
    cols = ", ".join(MEASURES)
    placeholders = ", ".join(["%s"] * (len(MEASURES) + 3))
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in MEASURES)
    rows = [
        (issued_on, city_slug, r.day, *(None if pd.isna(getattr(r, c)) else float(getattr(r, c)) for c in MEASURES))
        for r in frame.itertuples(index=False)
    ]
    with conn.cursor() as cur:
        cur.executemany(
            f"""INSERT INTO forecast.daily_forecasts (issued_on, city_slug, day, {cols})
                VALUES ({placeholders})
                ON CONFLICT (issued_on, city_slug, day) DO UPDATE SET {updates}, fetched_at = now()""",
            rows,
        )
    return len(rows)


def run_forecasts(
    conn: psycopg.Connection, cities: list[City], session: requests.Session, issued_on: date | None = None
) -> int:
    issued_on = issued_on or today_in_morocco()
    total = 0
    for city in cities:
        frame = forecast_frame(fetch_forecast(session, city), city.slug)
        with conn.transaction():
            total += store_forecast(conn, issued_on, city.slug, frame)
        log.info("%s : %d jours de prévision (émise le %s)", city.slug, len(frame), issued_on)
    return total
