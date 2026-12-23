import numpy as np
import pandas as pd
import pytest

from chergui.ml.evaluate import best_threshold, brier_skill_score, reliability
from chergui.ml.features import FEATURES, build_features
from chergui.ml.model import CherguiForecaster
from chergui.ml.monitor import psi


def _daily(n_days=40, cities=("agadir", "fes"), seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for k, slug in enumerate(cities):
        for d in pd.date_range("2024-06-01", periods=n_days):
            anom = rng.normal(0, 4)
            rows.append(
                {
                    "city_slug": slug,
                    "day": d,
                    "is_coastal": k == 0,
                    "latitude": 30.0 + k,
                    "longitude": -9.0 + k,
                    "tmax_c": 30 + anom,
                    "tmin_c": 20.0,
                    "precip_mm": 0.0,
                    "wind_max_kmh": 20.0,
                    "wind_dir_deg": float(rng.uniform(0, 359)),
                    "rh_min_pct": float(rng.uniform(5, 60)),
                    "rh_mean_pct": 50.0,
                    "tmax_anomaly_c": anom,
                    "is_hot_anomaly": anom >= 8,
                    "is_very_dry": False,
                    "is_continental_wind": True,
                    "is_chergui": anom >= 8,
                }
            )
    return pd.DataFrame(rows)


def test_features_never_look_ahead():
    daily = _daily()
    base = build_features(daily)
    cutoff = pd.Timestamp("2024-06-20")
    future = daily.copy()
    mask = future["day"] > cutoff
    future.loc[mask, ["tmax_anomaly_c", "rh_min_pct", "wind_dir_deg", "precip_mm"]] = 99.0
    future.loc[mask, "is_chergui"] = True
    altered = build_features(future)
    past = base["day"] <= cutoff
    pd.testing.assert_frame_equal(base.loc[past, FEATURES], altered.loc[past, FEATURES])


def test_targets_are_future_chergui_flags():
    f = build_features(_daily())
    agadir = f[f["city_slug"] == "agadir"].reset_index(drop=True)
    assert agadir.loc[0, "y_h1"] == agadir.loc[1, "chergui_0"]
    assert agadir.loc[0, "y_h3"] == agadir.loc[3, "chergui_0"]
    assert pd.isna(agadir["y_h1"].iloc[-1])


def test_missing_day_does_not_shift_lags():
    daily = _daily(n_days=10, cities=("agadir",))
    daily = daily[daily["day"] != pd.Timestamp("2024-06-05")]
    f = build_features(daily).set_index("day")
    # le 6 juin : la veille (5 juin) manque, donc anom_1 est vide au lieu de valoir le 4 juin
    assert pd.isna(f.loc[pd.Timestamp("2024-06-06"), "anom_1"])


def test_brier_skill_score_reference_is_zero():
    y = np.array([0, 0, 1, 0, 1])
    p = np.full(5, 0.4)
    assert brier_skill_score(y, p, p) == pytest.approx(0.0)
    assert brier_skill_score(y, y.astype(float), p) == pytest.approx(1.0)


def test_best_threshold_separates_perfect_scores():
    y = np.array([0, 0, 0, 1, 1])
    p = np.array([0.1, 0.2, 0.3, 0.8, 0.9])
    t = best_threshold(y, p)
    assert 0.3 < t <= 0.8


def test_reliability_bins_cover_all_rows():
    rng = np.random.default_rng(1)
    p = rng.uniform(size=500)
    y = rng.uniform(size=500) < p
    assert sum(n for _, _, n in reliability(y, p)) == 500


def test_psi_detects_shift_only_when_present():
    rng = np.random.default_rng(2)
    ref = rng.normal(0, 1, 5000)
    assert psi(ref, rng.normal(0, 1, 2000)) < 0.05
    assert psi(ref, rng.normal(1.5, 1, 2000)) > 0.25


class _Const:
    def __init__(self, p):
        self.p = p

    def predict_proba(self, x):
        return np.column_stack([1 - np.full(len(x), self.p), np.full(len(x), self.p)])


def test_forecaster_roundtrip(tmp_path):
    fc = CherguiForecaster(
        features=["a", "b"],
        models={1: _Const(0.2), 2: _Const(0.1)},
        thresholds={1: 0.5, 2: 0.5},
        trained_until="2023-12-31",
    )
    path = fc.save(tmp_path / "m.joblib")
    loaded = CherguiForecaster.load(path)
    out = loaded.predict_proba(pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]}))
    assert list(out.columns) == ["p_h1", "p_h2"]
    assert out["p_h1"].tolist() == pytest.approx([0.2, 0.2])
    with pytest.raises(ValueError, match="b"):
        loaded.predict_proba(pd.DataFrame({"a": [1.0]}))
