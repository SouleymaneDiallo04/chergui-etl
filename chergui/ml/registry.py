"""Le champion publié sur le Hugging Face Hub : c'est là que le déploiement en ligne le lit.

MLflow garde l'historique complet des essais ; le Hub ne garde que le modèle en service, sa
fiche et ses scores, versionnés par les commits du dépôt.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from chergui.ml.train import CHAMPION_CARD, CHAMPION_PATH


def pull_champion(repo_id: str, token: str | None = None) -> bool:
    """Copie le champion publié dans models/ ; False si le dépôt n'en contient pas encore."""
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import EntryNotFoundError, RepositoryNotFoundError

    try:
        model = hf_hub_download(repo_id, "champion.joblib", token=token)
        card = hf_hub_download(repo_id, "champion.json", token=token)
    except (EntryNotFoundError, RepositoryNotFoundError):
        return False
    CHAMPION_PATH.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(model, CHAMPION_PATH)
    shutil.copy(card, CHAMPION_CARD)
    return True


def model_card(card: dict) -> str:
    m = card["metrics"]
    rows = "\n".join(
        f"| J+{h} | {m[f'test_bss_h{h}']:.3f} | {m[f'test_persistence_bss_h{h}']:.3f} | "
        f"{m[f'test_pr_auc_h{h}']:.3f} | {m[f'test_climatology_pr_auc_h{h}']:.3f} | "
        f"{m[f'test_recall_h{h}']:.2f} | {m[f'test_precision_h{h}']:.2f} |"
        for h in (1, 2, 3)
    )
    return f"""---
license: mit
library_name: scikit-learn
tags: [weather, morocco, chergui, tabular-classification, calibrated-probabilities]
---

# Chergui forecaster

Probabilité qu'un jour soit un jour de **Chergui** (vent chaud et très sec venu des terres) dans
12 villes marocaines, 1 à 3 jours à l'avance. Gradient boosting par échéance, probabilités
calibrées (sigmoïde), entraîné sur ERA5 2015-2023, calibré sur 2024.

Version {card["model_version"]}, promue le {card["promoted_at"][:10]}.

## Évaluation sur 2025-2026 (jamais vues pendant l'entraînement)

| Échéance | Gain de Brier vs climatologie | Idem, persistance | PR-AUC | PR-AUC climatologie | Rappel | Précision |
|---|---|---|---|---|---|---|
{rows}

Au-delà d'un jour, les observations seules apportent peu : la plateforme s'appuie alors sur la
prévision numérique. Code, données et méthode : https://github.com/SouleymaneDiallo04/chergui-platform
"""


def push_champion(repo_id: str, token: str) -> str:
    from huggingface_hub import HfApi

    card = json.loads(CHAMPION_CARD.read_text(encoding="utf-8"))
    api = HfApi(token=token)
    api.create_repo(repo_id, repo_type="model", exist_ok=True)
    staging = CHAMPION_PATH.parent / "_hub"
    staging.mkdir(exist_ok=True)
    shutil.copy(CHAMPION_PATH, staging / "champion.joblib")
    shutil.copy(CHAMPION_CARD, staging / "champion.json")
    (staging / "README.md").write_text(model_card(card), encoding="utf-8")
    info = api.upload_folder(
        repo_id=repo_id, folder_path=str(staging), commit_message=f"Champion v{card['model_version']}"
    )
    shutil.rmtree(staging)
    return info.commit_url


def champion_version(path: Path = CHAMPION_CARD) -> str | None:
    return str(json.loads(path.read_text(encoding="utf-8"))["model_version"]) if path.exists() else None
