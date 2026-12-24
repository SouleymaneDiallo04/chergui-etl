"""Probabilités du jour : le champion appliqué aux conditions d'aujourd'hui.

Les conditions du jour viennent de la prévision numérique (J-2 à J), car l'archive ERA5 a
environ 6 jours de retard. C'est un léger changement de source par rapport à l'entraînement :
`chergui monitor` le surveille.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from chergui.ml.features import DAILY_COLUMNS, build_features
from chergui.ml.model import CherguiForecaster

log = logging.getLogger(__name__)

LIVE_QUERY = """
SELECT f.city_slug, f.day, c.is_coastal, c.latitude, c.longitude,
       f.tmax_c, f.tmin_c, f.precip_mm, f.wind_max_kmh, f.wind_dir_deg, f.rh_min_pct, f.rh_mean_pct,
       f.tmax_anomaly_c, f.is_hot_anomaly, f.is_very_dry, f.is_continental_wind, f.is_chergui
FROM intermediate.int_forecast_enriched f
JOIN marts.dim_city c USING (city_slug)
WHERE f.issued_on = %(issued_on)s AND f.day BETWEEN %(issued_on)s::date - 2 AND %(issued_on)s::date
ORDER BY f.city_slug, f.day
"""


def load_champion() -> tuple[CherguiForecaster, str]:
    """Le champion local s'il existe, sinon celui publié sur le Hub (déploiement en ligne)."""
    from chergui.ml.train import CHAMPION_CARD, CHAMPION_PATH

    path, card = CHAMPION_PATH, CHAMPION_CARD
    if not path.exists():
        repo = os.environ.get("CHERGUI_MODEL_REPO")
        if not repo:
            raise FileNotFoundError("aucun champion local et CHERGUI_MODEL_REPO n'est pas défini")
        from huggingface_hub import hf_hub_download

        path = Path(hf_hub_download(repo, "champion.joblib"))
        card = Path(hf_hub_download(repo, "champion.json"))
    version = json.loads(card.read_text(encoding="utf-8")).get("model_version", "?") if card.exists() else "?"
    return CherguiForecaster.load(path), str(version)


def live_features(conn: psycopg.Connection, issued_on: date) -> pd.DataFrame:
    cur = conn.execute(LIVE_QUERY, {"issued_on": issued_on})
    daily = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    if daily.empty:
        raise RuntimeError(
            f"aucune prévision émise le {issued_on} : lancer d'abord `chergui forecast` puis `transform`"
        )
    daily["day"] = pd.to_datetime(daily["day"])
    for col in DAILY_COLUMNS:
        daily[col] = pd.to_numeric(daily[col].astype("float"), errors="coerce")
    feats = build_features(daily)
    return feats[feats["day"] == pd.Timestamp(issued_on)].reset_index(drop=True)


def predict_today(conn: psycopg.Connection, issued_on: date) -> pd.DataFrame:
    model, version = load_champion()
    feats = live_features(conn, issued_on)
    proba = model.predict_proba(feats)
    rows = []
    for i, r in feats.iterrows():
        x = {f: (None if pd.isna(r[f]) else round(float(r[f]), 4)) for f in model.features}
        for h in model.horizons:
            p = float(proba.loc[i, f"p_h{h}"])
            rows.append(
                (
                    issued_on,
                    r["city_slug"],
                    h,
                    issued_on + timedelta(days=h),
                    p,
                    model.thresholds[h],
                    p >= model.thresholds[h],
                    version,
                    Jsonb(x),
                )
            )
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO forecast.ml_predictions
                   (issued_on, city_slug, horizon, target_day, probability, threshold, alert, model_version, features)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (issued_on, city_slug, horizon) DO UPDATE
               SET probability = EXCLUDED.probability, threshold = EXCLUDED.threshold, alert = EXCLUDED.alert,
                   model_version = EXCLUDED.model_version, features = EXCLUDED.features, created_at = now()""",
            rows,
        )
    out = pd.DataFrame(
        rows,
        columns=[
            "issued_on",
            "city_slug",
            "horizon",
            "target_day",
            "probability",
            "threshold",
            "alert",
            "model_version",
            "features",
        ],
    )
    log.info("%d probabilités enregistrées (modèle v%s)", len(out), version)
    return out.drop(columns="features")
