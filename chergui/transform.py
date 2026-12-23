"""Nettoyage : types, valeurs hors bornes, lignes vides, doublons."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

# Nom de l'API -> nom de colonne dans la base.
COLUMNS = {
    "time": "day",
    "temperature_2m_max": "tmax_c",
    "temperature_2m_min": "tmin_c",
    "precipitation_sum": "precip_mm",
    "wind_speed_10m_max": "wind_max_kmh",
    "wind_direction_10m_dominant": "wind_dir_deg",
    "relative_humidity_2m_min": "rh_min_pct",
    "relative_humidity_2m_mean": "rh_mean_pct",
}
MEASURES = [c for c in COLUMNS.values() if c != "day"]

# Bornes physiques plausibles au Maroc : une valeur hors bornes est une erreur, pas un record.
BOUNDS = {
    "tmax_c": (-25.0, 55.0),
    "tmin_c": (-30.0, 45.0),
    "precip_mm": (0.0, 400.0),
    "wind_max_kmh": (0.0, 250.0),
    "wind_dir_deg": (0.0, 360.0),
    "rh_min_pct": (0.0, 100.0),
    "rh_mean_pct": (0.0, 100.0),
}


@dataclass
class QualityReport:
    rows_in: int = 0
    rows_out: int = 0
    empty_rows_dropped: int = 0
    duplicates_dropped: int = 0
    out_of_range_nulled: dict[str, int] = field(default_factory=dict)
    inconsistent_tmin_tmax: int = 0

    def summary(self) -> str:
        nulled = sum(self.out_of_range_nulled.values())
        return (
            f"{self.rows_in} lignes reçues, {self.rows_out} gardées "
            f"({self.empty_rows_dropped} vides, {self.duplicates_dropped} doublons retirés ; "
            f"{nulled} valeurs hors bornes mises à vide ; "
            f"{self.inconsistent_tmin_tmax} jours tmin > tmax)"
        )


def payload_to_frame(payload: dict, city_slug: str) -> pd.DataFrame:
    """Met le bloc `daily` de la réponse à plat : une ligne par jour."""
    daily = payload["daily"]
    missing = [k for k in COLUMNS if k not in daily]
    if missing:
        raise ValueError(f"variables absentes de la réponse : {missing}")
    frame = pd.DataFrame({new: daily[old] for old, new in COLUMNS.items()})
    frame.insert(0, "city_slug", city_slug)
    return frame


def clean(frame: pd.DataFrame) -> tuple[pd.DataFrame, QualityReport]:
    report = QualityReport(rows_in=len(frame))
    df = frame.copy()

    df["day"] = pd.to_datetime(df["day"], errors="coerce").dt.date
    df = df[df["day"].notna()]
    for col in MEASURES:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")

    # Hors bornes -> vide (la ligne reste, les autres mesures du jour sont bonnes).
    for col, (low, high) in BOUNDS.items():
        bad = df[col].notna() & ~df[col].between(low, high)
        if bad.any():
            report.out_of_range_nulled[col] = int(bad.sum())
            df.loc[bad, col] = float("nan")

    # 360° et 0° désignent le même vent du nord.
    df.loc[df["wind_dir_deg"] == 360, "wind_dir_deg"] = 0.0

    # tmin > tmax : on ne sait pas laquelle est fausse, on vide les deux.
    swapped = df["tmin_c"].notna() & df["tmax_c"].notna() & (df["tmin_c"] > df["tmax_c"])
    report.inconsistent_tmin_tmax = int(swapped.sum())
    df.loc[swapped, ["tmin_c", "tmax_c"]] = float("nan")

    empty = df[MEASURES].isna().all(axis=1)
    report.empty_rows_dropped = int(empty.sum())
    df = df[~empty]

    before = len(df)
    df = df.drop_duplicates(subset=["city_slug", "day"], keep="last")
    report.duplicates_dropped = before - len(df)

    df = df.sort_values(["city_slug", "day"]).reset_index(drop=True)
    report.rows_out = len(df)
    return df, report
