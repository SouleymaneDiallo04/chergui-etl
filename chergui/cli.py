"""Ligne de commande de la plateforme : `chergui --help` liste les sous-commandes."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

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


def cmd_train(args: argparse.Namespace) -> int:
    from .ml.features import build_features, load_daily
    from .ml.train import train_and_maybe_promote

    with _connect() as conn:
        features = build_features(load_daily(conn))
    r = train_and_maybe_promote(features)
    if args.decision_file:
        Path(args.decision_file).write_text(r["decision"], encoding="utf-8")
    m = r["metrics"]
    print(f"Modèle {r['model_kind']}, version {r['version']} : {r['decision']}")
    champion = r["champion_test_bss_mean"]
    print(
        f"BSS moyen sur le test : candidat {r['candidate_test_bss_mean']:.3f}"
        + ("" if champion is None else f", champion en place {champion:.3f}")
    )
    rows = []
    for h in (1, 2, 3):
        rows.append(
            (
                f"J+{h}",
                f"{m[f'test_bss_h{h}']:.3f}",
                f"{m[f'test_persistence_bss_h{h}']:.3f}",
                f"{m[f'test_pr_auc_h{h}']:.3f}",
                f"{m[f'test_climatology_pr_auc_h{h}']:.3f}",
                f"{m[f'test_roc_auc_h{h}']:.3f}",
                f"{m[f'test_precision_h{h}']:.2f}",
                f"{m[f'test_recall_h{h}']:.2f}",
                m[f"test_n_events_h{h}"],
            )
        )
    _print_table(
        rows,
        ["horizon", "BSS", "BSS persist.", "PR-AUC", "PR-AUC clim.", "ROC-AUC", "précision", "rappel", "événements"],
    )
    print("Variables les plus utiles (J+1) :", ", ".join(i["feature"] for i in r["importance"]))
    return 0


def cmd_forecast(args: argparse.Namespace) -> int:
    from .extract import build_session
    from .live import run_forecasts

    cities = load_cities()
    with _connect() as conn:
        n = run_forecasts(conn, cities, build_session())
    print(f"{n} jours de prévision enregistrés pour {len(cities)} villes")
    return 0


def cmd_predict(_: argparse.Namespace) -> int:
    from .live import today_in_morocco
    from .ml.predict import predict_today

    issued_on = today_in_morocco()
    with _connect() as conn:
        out = predict_today(conn, issued_on)
    top = out.sort_values("probability", ascending=False).head(8)
    _print_table(
        [
            (r.city_slug, f"J+{r.horizon}", r.target_day, f"{r.probability:.1%}", "oui" if r.alert else "non")
            for r in top.itertuples()
        ],
        ["ville", "échéance", "jour visé", "probabilité", "alerte"],
    )
    return 0


def cmd_monitor(args: argparse.Namespace) -> int:
    from .ml.monitor import PSI_ALERT, drift_report

    with _connect() as conn:
        r = drift_report(conn, window_days=args.window)
    if r["insufficient"]:
        print(f"{r['n_live_days']} jour(s) de prédictions sur la période : il en faut 7 pour mesurer une dérive.")
        return 0
    worst = sorted(r["psi"].items(), key=lambda kv: kv[1], reverse=True)[:6]
    _print_table([(k, f"{v:.3f}", "dérive" if v > PSI_ALERT else "") for k, v in worst], ["variable", "PSI", ""])
    print(f"{r['n_live_rows']} situations observées ; variables en dérive : {', '.join(r['drifted']) or 'aucune'}")
    return 2 if r["drifted"] and args.fail_on_drift else 0


def cmd_bulletin(_: argparse.Namespace) -> int:
    from .bulletin import gather_facts, store_bulletin, write_bulletin
    from .live import today_in_morocco

    issued_on = today_in_morocco()
    with _connect() as conn:
        facts = gather_facts(conn, issued_on)
        b = write_bulletin(facts)
        store_bulletin(conn, issued_on, facts, b)
    origin = f"Mistral ({b.llm_model}), tentative {b.attempts}" if b.source == "mistral" else "modèle de phrases"
    print(f"Bulletin du {issued_on} — {origin}")
    if b.rejected:
        print("Chiffres refusés lors des tentatives :", ", ".join(b.rejected))
    print("\n[fr]", b.text_fr, "\n\n[ar]", b.text_ar)
    return 0


def cmd_stream_produce(args: argparse.Namespace) -> int:
    from .stream import produce_forever

    produce_forever(load_cities(), interval_s=args.interval, once=args.once)
    return 0


def cmd_stream_consume(args: argparse.Namespace) -> int:
    from .stream import consume_forever

    n = consume_forever(max_messages=args.max_messages, idle_timeout_s=args.idle_timeout)
    print(f"{n} messages traités")
    return 0


def cmd_notify(args: argparse.Namespace) -> int:
    from .alerts import send_alert

    send_alert(args.text)
    return 0


def cmd_model(args: argparse.Namespace) -> int:
    import os

    from .ml import registry

    repo = args.repo or os.environ.get("CHERGUI_MODEL_REPO")
    if not repo:
        print("Indiquer --repo ou CHERGUI_MODEL_REPO.")
        return 1
    token = os.environ.get("HF_TOKEN")
    if args.action == "pull":
        found = registry.pull_champion(repo, token)
        print(f"Champion v{registry.champion_version()} récupéré" if found else "Aucun champion publié pour l'instant")
        return 0
    if not token:
        print("HF_TOKEN est nécessaire pour publier.")
        return 1
    print("Publié :", registry.push_champion(repo, token))
    return 0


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

    sub.add_parser("forecast", help="enregistre la prévision Open-Meteo du jour (J-3 à J+7)").set_defaults(
        func=cmd_forecast
    )
    sub.add_parser("predict", help="probabilités de Chergui à J+1..J+3 avec le champion").set_defaults(func=cmd_predict)
    p_mon = sub.add_parser("monitor", help="mesure la dérive des conditions vues en production")
    p_mon.add_argument("--window", type=int, default=30, help="jours examinés")
    p_mon.add_argument("--fail-on-drift", action="store_true", help="code de sortie 2 en cas de dérive")
    p_mon.set_defaults(func=cmd_monitor)

    sub.add_parser("bulletin", help="rédige le bulletin du jour (Mistral, chiffres contrôlés)").set_defaults(
        func=cmd_bulletin
    )

    p_sp = sub.add_parser("stream-produce", help="publie les conditions courantes sur Kafka")
    p_sp.add_argument("--interval", type=int, default=900, help="secondes entre deux passages")
    p_sp.add_argument("--once", action="store_true", help="un seul passage")
    p_sp.set_defaults(func=cmd_stream_produce)
    p_sc = sub.add_parser("stream-consume", help="écrit le flux en base et lève les alertes")
    p_sc.add_argument("--max-messages", type=int, help="s'arrête après ce nombre de messages")
    p_sc.add_argument("--idle-timeout", type=float, help="s'arrête après ce nombre de secondes sans message")
    p_sc.set_defaults(func=cmd_stream_consume)
    p_no = sub.add_parser("notify", help="envoie un message sur le webhook d'alerte")
    p_no.add_argument("text")
    p_no.set_defaults(func=cmd_notify)

    p_mo = sub.add_parser("model", help="récupère ou publie le champion sur le Hugging Face Hub")
    p_mo.add_argument("action", choices=["pull", "push"])
    p_mo.add_argument("--repo", help="dépôt du Hub ; sinon CHERGUI_MODEL_REPO")
    p_mo.set_defaults(func=cmd_model)

    p_train = sub.add_parser("train", help="entraîne, évalue et promeut le modèle de prévision")
    p_train.add_argument("--decision-file", help="écrit « promu » ou « rejeté » dans ce fichier")
    p_train.set_defaults(func=cmd_train)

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
