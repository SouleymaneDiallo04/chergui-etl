"""Ligne de commande : chergui init-db | run | transform | episodes | runs."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

import psycopg

from . import load, pipeline, warehouse
from .config import RAW_DIR, SQL_DIR, database_url, load_cities


def _connect() -> psycopg.Connection:
    return psycopg.connect(database_url())


def cmd_init_db(_: argparse.Namespace) -> int:
    with _connect() as conn:
        applied = load.apply_migrations(conn, SQL_DIR)
    print("Migrations appliquées :", ", ".join(applied))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    cities = load_cities()
    if args.city:
        unknown = set(args.city) - {c.slug for c in cities}
        if unknown:
            print(f"Villes inconnues : {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        cities = [c for c in cities if c.slug in args.city]
    with _connect() as conn:
        load.apply_migrations(conn, SQL_DIR)
        result = pipeline.run(
            conn,
            cities,
            start=args.start,
            end=args.end,
            full_refresh=args.full_refresh,
            raw_dir=None if args.no_raw_files else RAW_DIR,
        )
    c = result.counts
    print(
        f"\nExécution n° {result.run_id} : {result.api_calls} appels, {result.rows_received} jours reçus -> "
        f"{c.inserted} insérés, {c.updated} mis à jour, {c.unchanged} inchangés."
    )
    for note in result.quality:
        print("  qualité :", note)
    return 0


def _print_table(rows: list[tuple], headers: list[str]) -> None:
    widths = (
        [max(len(str(h)), *(len(str(r[i])) for r in rows)) for i, h in enumerate(headers)]
        if rows
        else [len(h) for h in headers]
    )
    print("  ".join(str(h).ljust(w) for h, w in zip(headers, widths, strict=False)))
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print("  ".join(str(v).ljust(w) for v, w in zip(r, widths, strict=False)))


def cmd_episodes(args: argparse.Namespace) -> int:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT c.city_name, e.start_day, e.end_day, e.n_days, e.peak_tmax_c, e.peak_anomaly_c, e.driest_rh_pct
            FROM marts.fct_chergui_episodes e
            JOIN marts.dim_city c USING (city_key)
            ORDER BY e.peak_anomaly_c DESC, e.n_days DESC
            LIMIT %s
            """,
            (args.top,),
        ).fetchall()
    _print_table(rows, ["ville", "début", "fin", "jours", "tmax °C", "écart °C", "HR min %"])
    return 0


def cmd_transform(args: argparse.Namespace) -> int:
    dbt_args = ["build"]
    if args.select:
        dbt_args += ["--select", args.select]
    ok = warehouse.run_dbt(dbt_args)
    if ok and args.freshness:
        ok = warehouse.run_dbt(["source", "freshness"])
    return 0 if ok else 1


def cmd_runs(args: argparse.Namespace) -> int:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT run_id, to_char(started_at, 'YYYY-MM-DD HH24:MI'), status, api_calls,
                   rows_received, rows_inserted, rows_updated, rows_unchanged
            FROM ops.etl_runs ORDER BY run_id DESC LIMIT %s
            """,
            (args.last,),
        ).fetchall()
    _print_table(rows, ["run", "début", "statut", "appels", "reçus", "insérés", "mis à jour", "inchangés"])
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chergui", description="ETL météo des villes marocaines et détection du Chergui."
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="crée ou met à jour le schéma").set_defaults(func=cmd_init_db)

    p_run = sub.add_parser("run", help="extrait, nettoie et charge (incrémental par défaut)")
    p_run.add_argument("--city", action="append", help="slug d'une ville (répétable) ; toutes par défaut")
    p_run.add_argument(
        "--start",
        type=date.fromisoformat,
        help="premier jour (AAAA-MM-JJ) ; sinon reprise après le dernier jour chargé",
    )
    p_run.add_argument(
        "--end", type=date.fromisoformat, help="dernier jour ; par défaut aujourd'hui moins le délai de l'archive"
    )
    p_run.add_argument("--full-refresh", action="store_true", help="recharge tout l'historique")
    p_run.add_argument("--no-raw-files", action="store_true", help="n'écrit pas les réponses JSON sur disque")
    p_run.set_defaults(func=cmd_run)

    p_tr = sub.add_parser("transform", help="construit et teste l'entrepôt dbt (seeds, modèles, tests)")
    p_tr.add_argument("--select", help="sélection dbt, par exemple marts+ ou fct_daily_weather")
    p_tr.add_argument("--freshness", action="store_true", help="vérifie aussi la fraîcheur des sources")
    p_tr.set_defaults(func=cmd_transform)

    p_ep = sub.add_parser("episodes", help="épisodes de Chergui les plus marqués")
    p_ep.add_argument("--top", type=int, default=15)
    p_ep.set_defaults(func=cmd_episodes)

    p_runs = sub.add_parser("runs", help="dernières exécutions")
    p_runs.add_argument("--last", type=int, default=10)
    p_runs.set_defaults(func=cmd_runs)
    return parser


def main(argv: list[str] | None = None) -> int:
    # Accents et lettres arabes lisibles même dans une console Windows.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
