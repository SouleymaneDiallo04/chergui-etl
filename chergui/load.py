"""Chargement dans PostgreSQL : migrations, réponses brutes, upsert idempotent, journal des exécutions."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd
import psycopg

from .config import City
from .extract import RawResponse
from .transform import MEASURES


@dataclass
class LoadCounts:
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0

    def __iadd__(self, other: LoadCounts) -> LoadCounts:
        self.inserted += other.inserted
        self.updated += other.updated
        self.unchanged += other.unchanged
        return self


def apply_migrations(conn: psycopg.Connection, sql_dir: Path) -> list[str]:
    applied = []
    for path in sorted(sql_dir.glob("[0-9][0-9][0-9]_*.sql")):
        conn.execute(path.read_text(encoding="utf-8"))
        applied.append(path.name)
    conn.commit()
    return applied


def upsert_cities(conn: psycopg.Connection, cities: list[City]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO core.cities (city_slug, name, name_ar, region, lat, lon, coastal)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (city_slug) DO UPDATE
               SET name = EXCLUDED.name, name_ar = EXCLUDED.name_ar, region = EXCLUDED.region,
                   lat = EXCLUDED.lat, lon = EXCLUDED.lon, coastal = EXCLUDED.coastal
            """,
            [(c.slug, c.name, c.name_ar, c.region, c.lat, c.lon, c.coastal) for c in cities],
        )


def last_loaded_day(conn: psycopg.Connection, city_slug: str) -> date | None:
    row = conn.execute("SELECT max(day) FROM core.daily_weather WHERE city_slug = %s", (city_slug,)).fetchone()
    return row[0]


def store_raw(conn: psycopg.Connection, raw: RawResponse) -> int:
    """Stocke la réponse brute ; si la même réponse existe déjà, met seulement à jour sa date de lecture."""
    row = conn.execute(
        """
        INSERT INTO raw.weather_responses
            (city_slug, request_start, request_end, url, payload, payload_sha256, first_fetched_at, last_fetched_at)
        VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s)
        ON CONFLICT (payload_sha256) DO UPDATE SET last_fetched_at = EXCLUDED.last_fetched_at
        RETURNING response_id
        """,
        (
            raw.city_slug,
            raw.start,
            raw.end,
            raw.url,
            json.dumps(raw.payload),
            raw.sha256,
            raw.fetched_at,
            raw.fetched_at,
        ),
    ).fetchone()
    return row[0]


def _none_if_nan(value):
    return None if isinstance(value, float) and math.isnan(value) else value


def upsert_daily(conn: psycopg.Connection, frame: pd.DataFrame, response_id: int) -> LoadCounts:
    """Insère les nouveaux jours, met à jour ceux qui ont changé, ne touche pas aux autres.

    Le `WHERE ... IS DISTINCT FROM` évite de réécrire une ligne identique : relancer le script
    ne crée ni doublon ni écriture inutile, et `updated_at` ne bouge que si une valeur a changé.
    """
    if frame.empty:
        return LoadCounts()
    columns = ["city_slug", "day", *MEASURES]
    with conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE stage (LIKE core.daily_weather INCLUDING DEFAULTS) ON COMMIT DROP")
        with cur.copy(f"COPY stage ({', '.join(columns)}, response_id) FROM STDIN") as copy:
            for record in frame[columns].itertuples(index=False):
                copy.write_row([_none_if_nan(v) for v in record] + [response_id])
        set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in MEASURES)
        target = ", ".join(f"core.daily_weather.{c}" for c in MEASURES)
        excluded = ", ".join(f"EXCLUDED.{c}" for c in MEASURES)
        cur.execute(
            f"""
            INSERT INTO core.daily_weather ({", ".join(columns)}, response_id)
            SELECT {", ".join(columns)}, response_id FROM stage
            ON CONFLICT (city_slug, day) DO UPDATE
               SET {set_clause}, response_id = EXCLUDED.response_id, updated_at = now()
             WHERE ({target}) IS DISTINCT FROM ({excluded})
            RETURNING (xmax = 0) AS inserted
            """
        )
        flags = [r[0] for r in cur.fetchall()]
        cur.execute("DROP TABLE stage")
    inserted = sum(flags)
    updated = len(flags) - inserted
    return LoadCounts(inserted=inserted, updated=updated, unchanged=len(frame) - len(flags))


def start_run(conn: psycopg.Connection, cities: list[str], start: date | None, end: date | None) -> int:
    run_id = conn.execute(
        "INSERT INTO ops.etl_runs (cities, window_start, window_end) VALUES (%s, %s, %s) RETURNING run_id",
        (cities, start, end),
    ).fetchone()[0]
    conn.commit()
    return run_id


def finish_run(
    conn: psycopg.Connection,
    run_id: int,
    *,
    status: str,
    api_calls: int,
    rows_received: int,
    counts: LoadCounts,
    quality_notes: str | None = None,
    error: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE ops.etl_runs
           SET finished_at = now(), status = %s, api_calls = %s, rows_received = %s,
               rows_inserted = %s, rows_updated = %s, rows_unchanged = %s, quality_notes = %s, error = %s
         WHERE run_id = %s
        """,
        (
            status,
            api_calls,
            rows_received,
            counts.inserted,
            counts.updated,
            counts.unchanged,
            quality_notes,
            error,
            run_id,
        ),
    )
    conn.commit()
