"""Lectures de l'entrepôt pour le tableau de bord. Connexion en lecture seule (DATABASE_URL)."""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st

TTL = 600  # secondes : les données changent une fois par jour


def _url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        st.error("La variable DATABASE_URL n'est pas définie : le tableau de bord ne sait pas où lire.")
        st.stop()
    return url


@st.cache_data(ttl=TTL, show_spinner=False)
def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    with psycopg.connect(_url(), connect_timeout=15) as conn:
        cur = conn.execute(sql, params)
        df = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    # Les colonnes NUMERIC arrivent en Decimal : en flottants, les graphiques les lisent comme des nombres.
    for col in df.columns:
        if df[col].dtype == object and df[col].map(lambda v: isinstance(v, Decimal)).any():
            df[col] = df[col].astype(float)
    return df


def latest_issue() -> pd.Timestamp | None:
    df = query("SELECT max(issued_on) AS d FROM marts.fct_chergui_outlook")
    return None if df.empty or pd.isna(df.loc[0, "d"]) else df.loc[0, "d"]


def outlook(issued_on) -> pd.DataFrame:
    return query(
        """SELECT c.city_name, c.city_name_ar, c.latitude, c.longitude, c.exposure, o.day, o.lead_days,
                  o.tmax_c, o.tmax_anomaly_c, o.rh_min_pct, o.wind_dir_deg, o.nwp_rule_chergui,
                  o.ml_probability, o.ml_alert, o.model_version
           FROM marts.fct_chergui_outlook o JOIN marts.dim_city c USING (city_key)
           WHERE o.issued_on = %s ORDER BY c.city_name, o.day""",
        (issued_on,),
    )


def bulletin(issued_on) -> pd.DataFrame:
    return query(
        "SELECT source, llm_model, attempts, text_fr, text_ar, rejected_numbers "
        "FROM ops.bulletins WHERE issued_on = %s",
        (issued_on,),
    )


def monthly() -> pd.DataFrame:
    return query(
        """SELECT city_name, exposure, year, month, month_name, n_days_measured, n_chergui_days, max_tmax_c
           FROM marts.mart_chergui_monthly"""
    )


def episodes(limit: int = 15) -> pd.DataFrame:
    return query(
        """SELECT c.city_name AS ville, e.start_day AS début, e.end_day AS fin, e.n_days AS jours,
                  e.peak_tmax_c AS "tmax max (°C)", e.peak_anomaly_c AS "écart max (°C)",
                  e.driest_rh_pct AS "humidité min (%%)"
           FROM marts.fct_chergui_episodes e JOIN marts.dim_city c USING (city_key)
           ORDER BY e.peak_anomaly_c DESC, e.n_days DESC LIMIT %s""",
        (limit,),
    )


def forecast_skill() -> pd.DataFrame:
    return query("SELECT * FROM marts.mart_forecast_skill ORDER BY lead_days")


def drift() -> pd.DataFrame:
    return query(
        "SELECT created_at, window_start, window_end, n_live_rows, max_psi, drifted "
        "FROM ops.drift_reports ORDER BY created_at DESC LIMIT 1"
    )


def runs(limit: int = 10) -> pd.DataFrame:
    return query(
        """SELECT run_id, started_at, status, api_calls, rows_received, rows_inserted, rows_updated, error
           FROM ops.etl_runs ORDER BY run_id DESC LIMIT %s""",
        (limit,),
    )


@st.cache_data(ttl=3600, show_spinner=False)
def champion_card() -> dict | None:
    local = Path(__file__).resolve().parent.parent / "models" / "champion.json"
    if local.exists():
        return json.loads(local.read_text(encoding="utf-8"))
    repo = os.environ.get("CHERGUI_MODEL_REPO")
    if not repo:
        return None
    try:
        from huggingface_hub import hf_hub_download

        return json.loads(Path(hf_hub_download(repo, "champion.json")).read_text(encoding="utf-8"))
    except Exception:  # le tableau de bord reste utilisable sans la fiche du modèle
        return None
