"""Surveillance de la dérive : les conditions vues en production ressemblent-elles à l'entraînement ?

Indice de stabilité de population (PSI) par variable, sur 10 tranches définies par les
quantiles de l'entraînement. Repères usuels : < 0,1 stable, 0,1 à 0,25 à surveiller, > 0,25 dérive.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from chergui.ml.features import FEATURES, build_features, load_daily
from chergui.ml.train import TRAIN_END

PSI_ALERT = 0.25
MIN_LIVE_DAYS = 7  # en dessous, un PSI mesure surtout le hasard d'une semaine particulière
# Ni les indicateurs 0/1, ni la géographie, ni le calendrier : ils changent par construction.
MONITORED = [
    f
    for f in FEATURES
    if f
    not in {
        "chergui_0",
        "hot_0",
        "dry_0",
        "continental_0",
        "chergui_1",
        "is_coastal",
        "latitude",
        "longitude",
        "doy_sin",
        "doy_cos",
    }
]


def psi(reference: np.ndarray, live: np.ndarray, bins: int = 10) -> float:
    reference, live = reference[~np.isnan(reference)], live[~np.isnan(live)]
    if len(reference) == 0 or len(live) == 0:
        return float("nan")
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return 0.0
    edges[0], edges[-1] = -np.inf, np.inf
    ref = np.histogram(reference, edges)[0] / len(reference)
    cur = np.histogram(live, edges)[0] / len(live)
    ref, cur = np.clip(ref, 1e-4, None), np.clip(cur, 1e-4, None)
    return float(np.sum((cur - ref) * np.log(cur / ref)))


def drift_report(conn: psycopg.Connection, window_days: int = 30, today: date | None = None) -> dict:
    today = today or date.today()
    start = today - timedelta(days=window_days)
    rows = conn.execute(
        "SELECT issued_on, features FROM forecast.ml_predictions WHERE horizon = 1 AND issued_on BETWEEN %s AND %s",
        (start, today),
    ).fetchall()
    live = pd.DataFrame([r[1] for r in rows])
    n_days = len({r[0] for r in rows})
    if n_days < MIN_LIVE_DAYS:
        return {
            "n_live_rows": len(live),
            "n_live_days": n_days,
            "psi": {},
            "drifted": [],
            "max_psi": 0.0,
            "insufficient": True,
        }
    train = build_features(load_daily(conn))
    train = train[train["day"] <= TRAIN_END]
    # Même saison que la fenêtre surveillée : sinon on mesurerait l'hiver contre toute l'année.
    months = {(start + timedelta(days=i)).month for i in range(window_days + 1)}
    train = train[train["month"].isin(months)]
    values = {f: psi(train[f].to_numpy(float), live[f].to_numpy(float)) for f in MONITORED if f in live}
    values = {k: round(v, 4) for k, v in values.items() if not np.isnan(v)}
    drifted = sorted(k for k, v in values.items() if v > PSI_ALERT)
    report = {
        "window_start": start,
        "window_end": today,
        "n_live_rows": len(live),
        "n_live_days": n_days,
        "insufficient": False,
        "psi": values,
        "drifted": drifted,
        "max_psi": max(values.values(), default=0.0),
    }
    with conn.transaction():
        conn.execute(
            """INSERT INTO ops.drift_reports (window_start, window_end, n_live_rows, max_psi, drifted, psi)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (start, today, len(live), report["max_psi"], drifted, Jsonb(values)),
        )
    return report
