import json
import os
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def agadir_payload() -> dict:
    """Vraie réponse d'Open-Meteo pour Agadir, du 9 au 12 août 2023 (record national de chaleur le 11)."""
    return json.loads((FIXTURES / "agadir_2023-08-09_2023-08-12.json").read_text(encoding="utf-8"))


@pytest.fixture
def pg_conn():
    """Connexion à une base de test ; les tests d'intégration sont sautés sans TEST_DATABASE_URL."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL non défini")
    psycopg = pytest.importorskip("psycopg")
    conn = psycopg.connect(url)
    conn.execute("DROP SCHEMA IF EXISTS raw, core, ops CASCADE")
    conn.commit()
    yield conn
    conn.close()
