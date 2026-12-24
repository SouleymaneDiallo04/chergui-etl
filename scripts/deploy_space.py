"""Publie le tableau de bord sur un Space Hugging Face et lui transmet ses réglages.

Variables : HF_TOKEN, CHERGUI_SPACE (ex. utilisateur/chergui), DATABASE_URL_READONLY,
CHERGUI_MODEL_REPO.
"""

import os
from pathlib import Path

from huggingface_hub import HfApi

space = os.environ["CHERGUI_SPACE"]
api = HfApi(token=os.environ["HF_TOKEN"])
api.create_repo(space, repo_type="space", space_sdk="streamlit", exist_ok=True)
api.add_space_secret(space, "DATABASE_URL", os.environ["DATABASE_URL_READONLY"])
api.add_space_variable(space, "CHERGUI_MODEL_REPO", os.environ["CHERGUI_MODEL_REPO"])
info = api.upload_folder(
    repo_id=space,
    repo_type="space",
    folder_path=str(Path(__file__).resolve().parent.parent / "dashboard"),
    commit_message=f"Tableau de bord {os.environ.get('GITHUB_SHA', 'local')[:7]}",
)
print("Space mis à jour :", info.commit_url)
