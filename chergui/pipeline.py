"""Enchaîne extraction, nettoyage et chargement, ville par ville, en journalisant l'exécution."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import psycopg
import requests

from . import extract, load, transform
from .config import ARCHIVE_LAG_DAYS, HISTORY_START, City

log = logging.getLogger("chergui")


@dataclass
class RunResult:
    run_id: int
    api_calls: int = 0
    rows_received: int = 0
    counts: load.LoadCounts = field(default_factory=load.LoadCounts)
    quality: list[str] = field(default_factory=list)


def latest_available_day(today: date | None = None) -> date:
    return (today or date.today()) - timedelta(days=ARCHIVE_LAG_DAYS)


def plan_window(
    conn: psycopg.Connection, city: City, start: date | None, end: date, full_refresh: bool
) -> tuple[date, date]:
    """Fenêtre à charger pour une ville : incrémentale par défaut, à partir du lendemain du dernier jour chargé."""
    if start is not None:
        return start, end
    if full_refresh:
        return HISTORY_START, end
    last = load.last_loaded_day(conn, city.slug)
    return (last + timedelta(days=1) if last else HISTORY_START), end


def run(
    conn: psycopg.Connection,
    cities: list[City],
    *,
    start: date | None = None,
    end: date | None = None,
    full_refresh: bool = False,
    raw_dir: Path | None = None,
    session: requests.Session | None = None,
) -> RunResult:
    end = end or latest_available_day()
    session = session or extract.build_session()
    load.upsert_cities(conn, cities)
    conn.commit()

    result = RunResult(run_id=load.start_run(conn, [c.slug for c in cities], start, end))
    try:
        for city in cities:
            city_start, city_end = plan_window(conn, city, start, end, full_refresh)
            windows = extract.year_windows(city_start, city_end)
            if not windows:
                log.info("%-12s à jour", city.slug)
                continue
            for w_start, w_end in windows:
                raw = extract.fetch_city(session, city, w_start, w_end)
                result.api_calls += 1
                if raw_dir is not None:
                    extract.save_raw_file(raw, raw_dir)
                frame, report = transform.clean(transform.payload_to_frame(raw.payload, city.slug))
                result.rows_received += report.rows_in
                if report.rows_out != report.rows_in or report.out_of_range_nulled or report.inconsistent_tmin_tmax:
                    result.quality.append(f"{city.slug} {w_start}..{w_end} : {report.summary()}")
                with conn.transaction():
                    response_id = load.store_raw(conn, raw)
                    counts = load.upsert_daily(conn, frame, response_id)
                result.counts += counts
                log.info(
                    "%-12s %s..%s  %4d jours : %4d insérés, %4d mis à jour, %4d inchangés",
                    city.slug,
                    w_start,
                    w_end,
                    report.rows_out,
                    counts.inserted,
                    counts.updated,
                    counts.unchanged,
                )
    except Exception as exc:
        conn.rollback()
        load.finish_run(
            conn,
            result.run_id,
            status="failed",
            api_calls=result.api_calls,
            rows_received=result.rows_received,
            counts=result.counts,
            quality_notes="\n".join(result.quality) or None,
            error=f"{type(exc).__name__}: {exc}",
        )
        raise
    load.finish_run(
        conn,
        result.run_id,
        status="success",
        api_calls=result.api_calls,
        rows_received=result.rows_received,
        counts=result.counts,
        quality_notes="\n".join(result.quality) or None,
    )
    return result
