"""Variables explicatives et cibles, calculées uniquement avec ce qui est connu le jour J.

Chaque ligne décrit une ville au jour J. Les cibles `y_h1`, `y_h2`, `y_h3` disent si J+1, J+2
ou J+3 a été un jour de Chergui. Aucune variable ne lit une valeur postérieure à J.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

HORIZONS = (1, 2, 3)

DAILY_COLUMNS = [
    "tmax_c",
    "tmin_c",
    "precip_mm",
    "wind_max_kmh",
    "wind_dir_deg",
    "rh_min_pct",
    "rh_mean_pct",
    "tmax_anomaly_c",
    "is_hot_anomaly",
    "is_very_dry",
    "is_continental_wind",
    "is_chergui",
]

FEATURES = [
    # la ville ce jour-là
    "anom_0",
    "tmax_0",
    "tmin_0",
    "rh_min_0",
    "rh_mean_0",
    "wind_max_0",
    "wind_from_east_0",
    "wind_from_north_0",
    "precip_0",
    "chergui_0",
    "hot_0",
    "dry_0",
    "continental_0",
    # les deux jours précédents
    "anom_1",
    "anom_2",
    "anom_trend_2d",
    "rh_min_1",
    "wind_from_east_1",
    "chergui_1",
    "precip_3d",
    # tout le pays ce jour-là : un Chergui naît souvent à l'intérieur avant d'atteindre la côte
    "region_mean_anom_0",
    "region_max_anom_0",
    "region_inland_mean_anom_0",
    "region_n_chergui_0",
    "region_n_continental_0",
    # saison et géographie
    "doy_sin",
    "doy_cos",
    "is_coastal",
    "latitude",
    "longitude",
]

QUERY = """
SELECT f.city_slug, f.day, c.is_coastal, c.latitude, c.longitude,
       {columns}
FROM marts.fct_daily_weather f
JOIN marts.dim_city c USING (city_key)
ORDER BY f.city_slug, f.day
""".format(columns=", ".join(f"f.{c}" for c in DAILY_COLUMNS))


def load_daily(conn) -> pd.DataFrame:
    """Lit le fait journalier de l'entrepôt."""
    cur = conn.execute(QUERY)
    cols = [d.name for d in cur.description]
    df = pd.DataFrame(cur.fetchall(), columns=cols)
    df["day"] = pd.to_datetime(df["day"])
    return df


def _complete_calendar(daily: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par ville et par jour, jours manquants compris (valeurs vides) : un décalage
    d'une ligne vaut alors toujours un jour."""
    frames = []
    for slug, g in daily.groupby("city_slug", sort=True):
        full = pd.date_range(g["day"].min(), g["day"].max(), freq="D")
        g = g.set_index("day").reindex(full)
        g.index.name = "day"
        g["city_slug"] = slug
        for col in ("is_coastal", "latitude", "longitude"):
            g[col] = g[col].ffill().bfill()
        frames.append(g.reset_index())
    return pd.concat(frames, ignore_index=True)


def build_features(daily: pd.DataFrame) -> pd.DataFrame:
    """Ajoute les variables explicatives et les cibles ; une ligne par ville et par jour."""
    df = _complete_calendar(daily).sort_values(["city_slug", "day"]).reset_index(drop=True)
    for col in ("is_hot_anomaly", "is_very_dry", "is_continental_wind", "is_chergui"):
        df[col] = df[col].astype("float")

    rad = np.deg2rad(df["wind_dir_deg"].astype(float))
    df["wind_from_east_0"] = np.sin(rad)
    df["wind_from_north_0"] = np.cos(rad)

    df["anom_0"] = df["tmax_anomaly_c"]
    df["tmax_0"] = df["tmax_c"]
    df["tmin_0"] = df["tmin_c"]
    df["rh_min_0"] = df["rh_min_pct"]
    df["rh_mean_0"] = df["rh_mean_pct"]
    df["wind_max_0"] = df["wind_max_kmh"]
    df["precip_0"] = df["precip_mm"]
    df["chergui_0"] = df["is_chergui"]
    df["hot_0"] = df["is_hot_anomaly"]
    df["dry_0"] = df["is_very_dry"]
    df["continental_0"] = df["is_continental_wind"]

    by_city = df.groupby("city_slug", sort=False)
    df["anom_1"] = by_city["anom_0"].shift(1)
    df["anom_2"] = by_city["anom_0"].shift(2)
    df["anom_trend_2d"] = df["anom_0"] - df["anom_2"]
    df["rh_min_1"] = by_city["rh_min_0"].shift(1)
    df["wind_from_east_1"] = by_city["wind_from_east_0"].shift(1)
    df["chergui_1"] = by_city["chergui_0"].shift(1)
    df["precip_3d"] = by_city["precip_0"].transform(lambda s: s.rolling(3, min_periods=1).sum())

    by_day = df.groupby("day")
    df["region_mean_anom_0"] = by_day["anom_0"].transform("mean")
    df["region_max_anom_0"] = by_day["anom_0"].transform("max")
    inland = df["anom_0"].where(df["is_coastal"] == 0)
    df["region_inland_mean_anom_0"] = inland.groupby(df["day"]).transform("mean")
    df["region_n_chergui_0"] = by_day["chergui_0"].transform("sum")
    df["region_n_continental_0"] = by_day["continental_0"].transform("sum")

    doy = df["day"].dt.day_of_year
    df["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
    df["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
    df["is_coastal"] = df["is_coastal"].astype(float)

    for h in HORIZONS:
        df[f"y_h{h}"] = by_city["chergui_0"].shift(-h)
    df["month"] = df["day"].dt.month
    return df[["city_slug", "day", "month", *FEATURES, *(f"y_h{h}" for h in HORIZONS)]]
