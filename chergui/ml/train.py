"""Entraînement, évaluation honnête et promotion du modèle de prévision du Chergui.

Découpage dans le temps, jamais au hasard :
- entraînement : 2015 à 2023 ;
- calibration des probabilités et choix du seuil d'alerte : 2024 ;
- test : 2025 et après, hors de la période de référence du climat normal (2015-2024).

Un modèle n'est promu « champion » que s'il fait mieux que le champion en place,
les deux étant notés sur la même période de test.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.frozen import FrozenEstimator
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from chergui.config import ROOT
from chergui.ml.evaluate import best_threshold, reliability, scores
from chergui.ml.features import FEATURES, HORIZONS
from chergui.ml.model import CherguiForecaster

log = logging.getLogger(__name__)

TRAIN_END = "2023-12-31"
CALIB_START, CALIB_END = "2024-01-01", "2024-12-31"
TEST_START = "2025-01-01"
MODEL_NAME = "chergui-forecaster"
CHAMPION_PATH = ROOT / "models" / "champion.joblib"
CHAMPION_CARD = ROOT / "models" / "champion.json"


def make_estimator(kind: str):
    if kind == "hgb":
        return HistGradientBoostingClassifier(
            learning_rate=0.05,
            max_iter=300,
            max_leaf_nodes=15,
            min_samples_leaf=40,
            l2_regularization=1.0,
            random_state=0,
        )
    if kind == "logreg":
        return make_pipeline(
            SimpleImputer(strategy="median"), StandardScaler(), LogisticRegression(C=0.3, max_iter=5000)
        )
    raise ValueError(kind)


@dataclass
class Periods:
    train: pd.DataFrame
    calib: pd.DataFrame
    test: pd.DataFrame


def split(df: pd.DataFrame) -> Periods:
    return Periods(
        train=df[df["day"] <= TRAIN_END],
        calib=df[(df["day"] >= CALIB_START) & (df["day"] <= CALIB_END)],
        test=df[df["day"] >= TEST_START],
    )


def _xy(df: pd.DataFrame, h: int) -> tuple[pd.DataFrame, np.ndarray, pd.DataFrame]:
    rows = df[df[f"y_h{h}"].notna()]
    return rows[FEATURES].astype(float), rows[f"y_h{h}"].to_numpy(dtype=int), rows


def climatology(train: pd.DataFrame, rows: pd.DataFrame, h: int) -> np.ndarray:
    """Référence : fréquence du Chergui pour la ville et le mois du jour visé, apprise en entraînement."""
    freq = train.groupby(["city_slug", "month"])["chergui_0"].mean()
    target_month = (rows["day"] + pd.Timedelta(days=h)).dt.month
    keys = pd.MultiIndex.from_arrays([rows["city_slug"], target_month])
    return np.clip(freq.reindex(keys).fillna(train["chergui_0"].mean()).to_numpy(), 1e-4, 1)


def persistence(train: pd.DataFrame, rows: pd.DataFrame, h: int) -> np.ndarray:
    """Référence : « demain ressemblera à aujourd'hui », en probabilité apprise en entraînement."""
    t = train[train[f"y_h{h}"].notna()]
    rate = t.groupby(t["chergui_0"].fillna(0))[f"y_h{h}"].mean()
    return rows["chergui_0"].fillna(0).map(rate).fillna(rate.mean()).to_numpy()


def fit(periods: Periods, kind: str) -> CherguiForecaster:
    models, thresholds = {}, {}
    for h in HORIZONS:
        xtr, ytr, _ = _xy(periods.train, h)
        xca, yca, _ = _xy(periods.calib, h)
        base = make_estimator(kind).fit(xtr, ytr)
        calibrated = CalibratedClassifierCV(FrozenEstimator(base), method="sigmoid").fit(xca, yca)
        models[h] = calibrated
        thresholds[h] = best_threshold(yca, calibrated.predict_proba(xca)[:, 1])
    return CherguiForecaster(features=list(FEATURES), models=models, thresholds=thresholds, trained_until=TRAIN_END)


def evaluate(forecaster: CherguiForecaster, periods: Periods, part: str) -> dict[str, float]:
    df = getattr(periods, part)
    out: dict[str, float] = {}
    for h in forecaster.horizons:
        x, y, rows = _xy(df, h)
        p = forecaster.models[h].predict_proba(x)[:, 1]
        ref = climatology(periods.train, rows, h)
        for k, v in scores(y, p, ref, forecaster.thresholds[h]).items():
            out[f"{part}_{k}_h{h}"] = v
        for name, pb in (("climatology", ref), ("persistence", persistence(periods.train, rows, h))):
            s = scores(y, pb, ref, 0.5)
            out[f"{part}_{name}_brier_h{h}"] = s["brier"]
            out[f"{part}_{name}_bss_h{h}"] = s["bss"]
            out[f"{part}_{name}_pr_auc_h{h}"] = s["pr_auc"]
    out[f"{part}_bss_mean"] = float(np.mean([out[f"{part}_bss_h{h}"] for h in forecaster.horizons]))
    return out


def _plots(forecaster: CherguiForecaster, periods: Periods, outdir: Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.metrics import precision_recall_curve

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.5))
    for h in forecaster.horizons:
        x, y, _ = _xy(periods.test, h)
        p = forecaster.models[h].predict_proba(x)[:, 1]
        rel = reliability(y, p, bins=8)
        ax1.plot([r[0] for r in rel], [r[1] for r in rel], marker="o", label=f"J+{h}")
        prec, rec, _ = precision_recall_curve(y, p)
        ax2.plot(rec, prec, label=f"J+{h}")
    ax1.plot([0, 1], [0, 1], color="grey", lw=1, ls="--")
    ax1.set(xlabel="probabilité annoncée", ylabel="fréquence observée", title="Fiabilité (test 2025-2026)")
    ax2.set(xlabel="rappel", ylabel="précision", title="Précision-rappel (test 2025-2026)")
    for ax in (ax1, ax2):
        ax.legend()
        ax.grid(alpha=0.3)
    fig.tight_layout()
    path = outdir / "test_reliability_pr.png"
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return [path]


def _importance(forecaster: CherguiForecaster, periods: Periods) -> pd.DataFrame:
    from sklearn.inspection import permutation_importance

    x, y, _ = _xy(periods.calib, 1)
    r = permutation_importance(forecaster.models[1], x, y, scoring="average_precision", n_repeats=5, random_state=0)
    return (
        pd.DataFrame({"feature": x.columns, "importance": r.importances_mean})
        .sort_values("importance", ascending=False)
        .reset_index(drop=True)
    )


def _tracking_uri() -> str:
    return os.environ.get("MLFLOW_TRACKING_URI", f"sqlite:///{(ROOT / 'mlflow.db').as_posix()}")


def train_and_maybe_promote(features: pd.DataFrame) -> dict:
    """Entraîne les deux familles, garde la meilleure sur la calibration, la compare au champion."""
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow
    from mlflow.tracking import MlflowClient

    periods = split(features)
    mlflow.set_tracking_uri(_tracking_uri())
    mlflow.set_experiment("chergui-forecast")
    client = MlflowClient()

    candidates = {}
    for kind in ("logreg", "hgb"):
        fc = fit(periods, kind)
        calib = evaluate(fc, periods, "calib")
        test = evaluate(fc, periods, "test")
        fc.metrics = {**calib, **test}
        candidates[kind] = fc
        log.info("%s : BSS moyen calibration %.3f, test %.3f", kind, calib["calib_bss_mean"], test["test_bss_mean"])
    kind = max(candidates, key=lambda k: candidates[k].metrics["calib_bss_mean"])
    best = candidates[kind]

    with (
        mlflow.start_run(run_name=f"{kind}-{datetime.now(UTC):%Y%m%d-%H%M}") as run,
        tempfile.TemporaryDirectory() as tmp,
    ):
        tmpdir = Path(tmp)
        mlflow.log_params(
            {
                "model_kind": kind,
                "train_end": TRAIN_END,
                "calib_period": f"{CALIB_START}..{CALIB_END}",
                "test_start": TEST_START,
                "test_end": str(periods.test["day"].max().date()),
                "n_features": len(FEATURES),
                "n_train_rows": len(periods.train),
                "calibration": "sigmoid",
            }
        )
        mlflow.log_metrics(best.metrics)
        for other, fc in candidates.items():
            if other != kind:
                mlflow.log_metrics({f"alt_{other}_{k}": v for k, v in fc.metrics.items() if k.endswith("bss_mean")})
        for path in _plots(best, periods, tmpdir):
            mlflow.log_artifact(str(path))
        imp = _importance(best, periods)
        imp.to_csv(tmpdir / "permutation_importance_h1.csv", index=False)
        mlflow.log_artifact(str(tmpdir / "permutation_importance_h1.csv"))
        model_path = best.save(tmpdir / "forecaster.joblib")
        info = mlflow.pyfunc.log_model(
            name="model",
            python_model=_PyfuncForecaster(),
            artifacts={"forecaster": str(model_path)},
            registered_model_name=MODEL_NAME,
        )
        version = info.registered_model_version

        decision = _promote(client, best, periods, version, run.info.run_id)
        mlflow.set_tag("promotion", decision["decision"])
    return {
        "run_id": run.info.run_id,
        "model_kind": kind,
        "version": version,
        **decision,
        "metrics": best.metrics,
        "importance": imp.head(8).to_dict("records"),
    }


def _promote(client, candidate: CherguiForecaster, periods: Periods, version, run_id: str) -> dict:
    new_score = candidate.metrics["test_bss_mean"]
    champion_score = None
    if CHAMPION_PATH.exists():
        champion = CherguiForecaster.load(CHAMPION_PATH)
        champion_score = evaluate(champion, periods, "test")["test_bss_mean"]  # même période que le candidat
    promote = champion_score is None or new_score > champion_score
    if promote:
        client.set_registered_model_alias(MODEL_NAME, "champion", version)
        candidate.save(CHAMPION_PATH)
        CHAMPION_CARD.write_text(
            json.dumps(
                {
                    "model_version": int(version),
                    "run_id": run_id,
                    "trained_until": candidate.trained_until,
                    "promoted_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "thresholds": {f"h{h}": t for h, t in candidate.thresholds.items()},
                    "metrics": {k: round(v, 4) for k, v in candidate.metrics.items() if k.startswith("test_")},
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    return {
        "decision": "promu" if promote else "rejeté",
        "candidate_test_bss_mean": new_score,
        "champion_test_bss_mean": champion_score,
    }


try:
    import mlflow.pyfunc as _pf

    class _PyfuncForecaster(_pf.PythonModel):
        def load_context(self, context):
            self.forecaster = CherguiForecaster.load(Path(context.artifacts["forecaster"]))

        def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
            return self.forecaster.predict_proba(model_input)
except ImportError:  # mlflow absent : seule la prédiction est possible
    _PyfuncForecaster = None  # type: ignore[assignment,misc]
