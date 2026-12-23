"""Alertes sortantes : un webhook (Discord, Slack ou autre) défini par CHERGUI_ALERT_WEBHOOK.

Sans webhook, l'alerte est seulement journalisée : rien ne casse en développement.
"""

from __future__ import annotations

import logging
import os

import requests

log = logging.getLogger(__name__)


def send_alert(text: str, webhook: str | None = None, session=None) -> bool:
    url = webhook if webhook is not None else os.environ.get("CHERGUI_ALERT_WEBHOOK")
    log.warning("ALERTE : %s", text)
    if not url:
        return False
    try:
        # « content » pour Discord, « text » pour Slack : chacun ignore la clé de l'autre.
        r = (session or requests).post(url, json={"content": text, "text": text}, timeout=15)
        r.raise_for_status()
        return True
    except requests.RequestException as exc:  # une alerte perdue ne doit pas faire échouer le pipeline
        log.error("Webhook injoignable : %s", exc)
        return False
