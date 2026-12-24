"""Pont entre l'ingestion et l'entrepôt dbt : une seule configuration, DATABASE_URL."""

from __future__ import annotations

import os
from collections.abc import Sequence

from psycopg.conninfo import conninfo_to_dict

from chergui.config import ROOT, database_url

WAREHOUSE_DIR = ROOT / "warehouse"


def dbt_env(url: str) -> dict[str, str]:
    """Découpe DATABASE_URL en variables lues par warehouse/profiles.yml."""
    parts = conninfo_to_dict(url)
    missing = [k for k in ("host", "user", "dbname") if not parts.get(k)]
    if missing:
        raise ValueError(f"DATABASE_URL incomplète : il manque {', '.join(missing)}")
    return {
        "CHERGUI_PGHOST": str(parts["host"]),
        "CHERGUI_PGPORT": str(parts.get("port") or 5432),
        "CHERGUI_PGUSER": str(parts["user"]),
        "CHERGUI_PGPASSWORD": str(parts.get("password") or ""),
        "CHERGUI_PGDATABASE": str(parts["dbname"]),
        "CHERGUI_PGSSLMODE": str(parts.get("sslmode") or "prefer"),
    }


def run_dbt(args: Sequence[str], url: str | None = None) -> bool:
    """Lance une commande dbt sur l'entrepôt ; renvoie True si elle a réussi."""
    from dbt.cli.main import dbtRunner  # import tardif : dbt est lourd à charger

    os.environ.update(dbt_env(url or database_url()))
    result = dbtRunner().invoke([*args, "--project-dir", str(WAREHOUSE_DIR), "--profiles-dir", str(WAREHOUSE_DIR)])
    if result.exception is not None:
        raise result.exception
    return bool(result.success)
