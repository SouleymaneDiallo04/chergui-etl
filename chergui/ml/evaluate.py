"""Scores probabilistes pour un événement rare."""

from __future__ import annotations

import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score


def brier_skill_score(y, p, p_reference) -> float:
    """1 = parfait, 0 = aussi bon que la référence, négatif = pire."""
    return 1.0 - brier_score_loss(y, p) / brier_score_loss(y, p_reference)


def best_threshold(y, p) -> float:
    """Seuil d'alerte qui maximise le F1, choisi sur la période de calibration, jamais sur le test."""
    grid = np.unique(np.round(p, 3))
    best, best_f1 = 0.5, -1.0
    for t in grid[(grid > 0) & (grid < 1)]:
        alert = p >= t
        tp = float(np.sum(alert & (y == 1)))
        if tp == 0:
            continue
        precision, recall = tp / alert.sum(), tp / (y == 1).sum()
        f1 = 2 * precision * recall / (precision + recall)
        if f1 > best_f1:
            best, best_f1 = float(t), f1
    return best


def scores(y, p, p_reference, threshold: float) -> dict[str, float]:
    y = np.asarray(y, dtype=int)
    p = np.asarray(p, dtype=float)
    alert = p >= threshold
    tp = int(np.sum(alert & (y == 1)))
    return {
        "brier": float(brier_score_loss(y, p)),
        "bss": float(brier_skill_score(y, p, p_reference)),
        "pr_auc": float(average_precision_score(y, p)),
        "roc_auc": float(roc_auc_score(y, p)),
        "precision": tp / int(alert.sum()) if alert.any() else 0.0,
        "recall": tp / int(y.sum()) if y.any() else 0.0,
        "n_events": int(y.sum()),
        "n_alerts": int(alert.sum()),
    }


def reliability(y, p, bins: int = 10) -> list[tuple[float, float, int]]:
    """(probabilité moyenne annoncée, fréquence observée, effectif) par tranche de probabilité."""
    y, p = np.asarray(y, dtype=float), np.asarray(p, dtype=float)
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    idx = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, bins - 1)
    out = []
    for b in range(bins):
        m = idx == b
        if m.any():
            out.append((float(p[m].mean()), float(y[m].mean()), int(m.sum())))
    return out
