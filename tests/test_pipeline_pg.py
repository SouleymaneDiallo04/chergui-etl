"""Tests d'intégration sur un vrai PostgreSQL (TEST_DATABASE_URL), sans réseau : l'API est simulée."""

import copy
from datetime import date

from chergui import load, pipeline
from chergui.config import SQL_DIR, City

AGADIR = City("agadir", "Agadir", "أكادير", "Souss-Massa", 30.4278, -9.5981, True)
WINDOW = dict(start=date(2023, 8, 9), end=date(2023, 8, 12))


class FakeResponse:
    def __init__(self, payload):
        self._payload, self.url = payload, "https://archive-api.open-meteo.com/v1/archive?test"

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload

    def get(self, url, params, timeout):
        return FakeResponse(self.payload)


def _run(conn, payload):
    return pipeline.run(conn, [AGADIR], session=FakeSession(payload), **WINDOW)


def test_rerun_creates_no_duplicates(pg_conn, agadir_payload):
    load.apply_migrations(pg_conn, SQL_DIR)
    first = _run(pg_conn, agadir_payload)
    second = _run(pg_conn, agadir_payload)

    assert (first.counts.inserted, first.counts.updated) == (4, 0)
    assert (second.counts.inserted, second.counts.updated, second.counts.unchanged) == (0, 0, 4)
    assert pg_conn.execute("SELECT count(*) FROM core.daily_weather").fetchone()[0] == 4
    # La même réponse brute n'est stockée qu'une fois.
    assert pg_conn.execute("SELECT count(*) FROM raw.weather_responses").fetchone()[0] == 1


def test_corrected_value_is_updated_not_duplicated(pg_conn, agadir_payload):
    load.apply_migrations(pg_conn, SQL_DIR)
    _run(pg_conn, agadir_payload)
    revised = copy.deepcopy(agadir_payload)
    revised["daily"]["temperature_2m_max"][0] += 0.5  # l'archive a corrigé une valeur
    result = _run(pg_conn, revised)

    assert (result.counts.inserted, result.counts.updated, result.counts.unchanged) == (0, 1, 3)
    assert pg_conn.execute("SELECT count(*) FROM core.daily_weather").fetchone()[0] == 4


def test_runs_are_journaled(pg_conn, agadir_payload):
    load.apply_migrations(pg_conn, SQL_DIR)
    _run(pg_conn, agadir_payload)
    status, calls, inserted = pg_conn.execute(
        "SELECT status, api_calls, rows_inserted FROM ops.etl_runs ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    assert (status, calls, inserted) == ("success", 1, 4)


def test_failed_run_is_journaled(pg_conn, agadir_payload):
    load.apply_migrations(pg_conn, SQL_DIR)
    broken = copy.deepcopy(agadir_payload)
    del broken["daily"]["temperature_2m_max"]
    try:
        _run(pg_conn, broken)
    except ValueError:
        pass
    status, error = pg_conn.execute("SELECT status, error FROM ops.etl_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    assert status == "failed" and "temperature_2m_max" in error


def test_migrations_are_replayable(pg_conn):
    expected = sorted(p.name for p in SQL_DIR.glob("[0-9][0-9][0-9]_*.sql"))
    load.apply_migrations(pg_conn, SQL_DIR)
    assert load.apply_migrations(pg_conn, SQL_DIR) == expected
    assert expected[0] == "001_schema.sql" and len(expected) >= 5
