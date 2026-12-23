"""Le modèle livré : un classifieur calibré par horizon, et la liste des variables attendues."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import joblib
import pandas as pd


@dataclass
class CherguiForecaster:
    features: list[str]
    models: dict[int, object]
    thresholds: dict[int, float]
    trained_until: str
    metrics: dict[str, float] = field(default_factory=dict)

    @property
    def horizons(self) -> list[int]:
        return sorted(self.models)

    def predict_proba(self, X: pd.DataFrame) -> pd.DataFrame:
        missing = [f for f in self.features if f not in X.columns]
        if missing:
            raise ValueError(f"variables manquantes : {', '.join(missing)}")
        x = X[self.features].astype(float)
        return pd.DataFrame({f"p_h{h}": self.models[h].predict_proba(x)[:, 1] for h in self.horizons}, index=X.index)

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)
        return path

    @staticmethod
    def load(path: Path) -> CherguiForecaster:
        obj = joblib.load(path)
        if not isinstance(obj, CherguiForecaster):
            raise TypeError(f"{path} ne contient pas un CherguiForecaster")
        return obj
