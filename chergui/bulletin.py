"""Bulletin Chergui du jour, rédigé par Mistral en français et en arabe, puis contrôlé.

Le modèle de langage ne reçoit que des faits calculés par la plateforme. Avant publication,
chaque nombre du texte est comparé aux faits : un chiffre inventé ou déformé fait rejeter le
texte. Après deux refus, le bulletin est produit par un modèle de phrases, sans LLM.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date

import psycopg
import requests
from psycopg.types.json import Jsonb

log = logging.getLogger(__name__)

MISTRAL_URL = "https://api.mistral.ai/v1/chat/completions"
DEFAULT_MODEL = "mistral-small-latest"
MAX_ATTEMPTS = 2
MONTHS_FR = [
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
]
# Noms des mois en usage au Maroc.
MONTHS_AR = ["يناير", "فبراير", "مارس", "أبريل", "ماي", "يونيو", "يوليوز", "غشت", "شتنبر", "أكتوبر", "نونبر", "دجنبر"]

FACTS_QUERY = """
SELECT c.city_name, c.city_name_ar, o.day, o.lead_days, o.tmax_c, o.tmax_anomaly_c, o.rh_min_pct,
       o.nwp_rule_chergui, o.ml_probability, o.ml_alert
FROM marts.fct_chergui_outlook o
JOIN marts.dim_city c USING (city_key)
WHERE o.issued_on = %s AND o.lead_days BETWEEN 1 AND 3
ORDER BY c.city_name, o.day
"""


def _fr_date(d: date) -> str:
    return f"{d.day} {MONTHS_FR[d.month - 1]}"


def _ar_date(d: date) -> str:
    return f"{d.day} {MONTHS_AR[d.month - 1]}"


def gather_facts(conn: psycopg.Connection, issued_on: date) -> dict:
    rows = conn.execute(FACTS_QUERY, (issued_on,)).fetchall()
    if not rows:
        raise RuntimeError(f"aucune annonce pour le {issued_on} : lancer forecast, transform et predict")
    cities: dict[str, dict] = {}
    for name, name_ar, day, _lead, tmax, anom, rh, rule, proba, alert in rows:
        c = cities.setdefault(name, {"ville": name, "ville_ar": name_ar, "jours": []})
        c["jours"].append(
            {
                "date": _fr_date(day),
                "date_ar": _ar_date(day),
                "tmax_c": round(float(tmax), 1),
                "ecart_normale_c": round(float(anom), 1),
                "humidite_min_pct": round(float(rh)),
                "chergui_selon_prevision": bool(rule),
                "probabilite_chergui_pct": None if proba is None else round(100 * float(proba)),
                "alerte_modele": bool(alert),
            }
        )
    concerned = sorted(
        n for n, c in cities.items() if any(j["chergui_selon_prevision"] or j["alerte_modele"] for j in c["jours"])
    )
    concerned_ar = [cities[n]["ville_ar"] for n in concerned]
    first = cities[next(iter(cities))]["jours"]
    hottest = max(((n, j) for n, c in cities.items() for j in c["jours"]), key=lambda t: t[1]["ecart_normale_c"])
    return {
        "emis_le": _fr_date(issued_on),
        "emis_le_ar": _ar_date(issued_on),
        "annee": issued_on.year,
        "periode": f"du {first[0]['date']} au {first[-1]['date']}",
        "periode_ar": f"من {first[0]['date_ar']} إلى {first[-1]['date_ar']}",
        "nombre_villes_suivies": len(cities),
        "nombre_villes_concernees": len(concerned),
        "villes_concernees": concerned,
        "villes_concernees_ar": concerned_ar,
        "plus_fort_ecart": {"ville": hottest[0], "ville_ar": cities[hottest[0]]["ville_ar"], **hottest[1]},
        "villes": list(cities.values()),
    }


# --- contrôle des chiffres ---------------------------------------------------------------

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
_NUMBER = re.compile(r"(?<![\w.])[-−]?\d+(?:[.,]\d+)?")


def numbers_in_text(text: str) -> list[float]:
    t = text.translate(_ARABIC_DIGITS)
    return [float(m.group().replace(",", ".").replace("−", "-")) for m in _NUMBER.finditer(t)]


def allowed_numbers(facts: dict) -> set[float]:
    out: set[float] = set()

    def walk(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, int | float):
            out.add(round(float(v), 1))
            out.add(float(round(v)))  # un arrondi à l'unité reste exact
            out.add(abs(round(float(v), 1)))  # « 3,1 °C sous la normale »
        elif isinstance(v, str):
            out.update(float(x) for x in re.findall(r"\d+", v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(facts)
    return out


def rejected_numbers(text: str, facts: dict) -> list[str]:
    allowed = allowed_numbers(facts)
    bad = []
    for x in numbers_in_text(text):
        if not any(abs(x - a) < 0.051 for a in allowed):
            bad.append(f"{x:g}")
    return bad


# --- rédaction ------------------------------------------------------------------------------

SYSTEM_PROMPT = """Tu es prévisionniste. Tu rédiges le bulletin Chergui du jour pour le grand public marocain.
Le Chergui est un vent chaud et très sec venu de l'intérieur des terres.
Règles strictes :
- Utilise uniquement les faits fournis en JSON. N'invente aucun chiffre, aucune ville, aucune date.
- Recopie les nombres tels quels (tu peux les arrondir à l'unité). Pas de pourcentage calculé par toi.
- Si aucune ville n'est concernée, dis-le simplement : pas de Chergui attendu.
- Donne un conseil pratique seulement si au moins une ville est concernée.
- Au plus 90 mots par langue. Ton sobre, sans titre ni émoji.
Réponds en JSON : {"fr": "...", "ar": "..."} ; "ar" est en arabe standard, avec les chiffres 0-9."""


@dataclass
class Bulletin:
    text_fr: str
    text_ar: str
    source: str
    attempts: int
    check_passed: bool
    llm_model: str | None = None
    rejected: list[str] = field(default_factory=list)


def call_mistral(facts: dict, feedback: str | None, api_key: str, model: str, session=None) -> dict:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
    ]
    if feedback:
        messages.append({"role": "user", "content": feedback})
    r = (session or requests).post(
        MISTRAL_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json={"model": model, "messages": messages, "temperature": 0.2, "response_format": {"type": "json_object"}},
        timeout=60,
    )
    r.raise_for_status()
    content = json.loads(r.json()["choices"][0]["message"]["content"])
    if not isinstance(content.get("fr"), str) or not isinstance(content.get("ar"), str):
        raise ValueError("réponse sans champs 'fr' et 'ar'")
    return content


def template_bulletin(facts: dict) -> tuple[str, str]:
    """Repli sans LLM : des phrases fixes, remplies avec les faits."""
    n = facts["nombre_villes_suivies"]
    concerned = facts["villes_concernees"]
    if not concerned:
        fr = (
            f"Bulletin du {facts['emis_le']} : aucun épisode de Chergui n'est attendu {facts['periode']} "
            f"dans les {n} villes suivies."
        )
        ar = f"نشرة {facts['emis_le_ar']}: لا يُتوقع هبوب الشركي {facts['periode_ar']} في أي من المدن الـ{n} المتابَعة."
        return fr, ar
    p = facts["plus_fort_ecart"]
    fr = (
        f"Bulletin du {facts['emis_le']} : Chergui possible {facts['periode']} à {', '.join(concerned)}. "
        f"Écart le plus fort à {p['ville']} le {p['date']} : {p['tmax_c']} °C, soit {p['ecart_normale_c']} °C "
        "au-dessus de la normale. Buvez régulièrement et évitez les efforts aux heures chaudes."
    )
    ar = (
        f"نشرة {facts['emis_le_ar']}: احتمال هبوب الشركي {facts['periode_ar']} في: "
        f"{'، '.join(facts['villes_concernees_ar'])}. أعلى فارق عن المعدل في {p['ville_ar']} يوم {p['date_ar']}: "
        f"{p['tmax_c']} درجة، أي {p['ecart_normale_c']} درجة فوق المعدل. "
        "اشربوا الماء بانتظام وتجنبوا المجهود البدني في ساعات الحر."
    )
    return fr, ar


def write_bulletin(facts: dict, api_key: str | None = None, model: str | None = None, session=None) -> Bulletin:
    api_key = api_key if api_key is not None else os.environ.get("MISTRAL_API_KEY")
    model = model or os.environ.get("CHERGUI_MISTRAL_MODEL", DEFAULT_MODEL)
    rejected: list[str] = []
    if api_key:
        feedback = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                out = call_mistral(facts, feedback, api_key, model, session)
            except (requests.RequestException, ValueError, KeyError, json.JSONDecodeError) as exc:
                log.warning("Mistral, tentative %d : %s", attempt, exc)
                continue
            rejected = rejected_numbers(out["fr"], facts) + rejected_numbers(out["ar"], facts)
            if not rejected:
                return Bulletin(out["fr"].strip(), out["ar"].strip(), "mistral", attempt, True, model)
            log.warning("Mistral, tentative %d : chiffres absents des faits %s", attempt, rejected)
            feedback = (
                f"Ces nombres ne figurent pas dans les faits : {', '.join(rejected)}. "
                "Réécris le bulletin en n'utilisant que les nombres des faits."
            )
    fr, ar = template_bulletin(facts)
    return Bulletin(fr, ar, "modèle", MAX_ATTEMPTS if api_key else 0, True, None, rejected)


def store_bulletin(conn: psycopg.Connection, issued_on: date, facts: dict, b: Bulletin) -> None:
    with conn.transaction():
        conn.execute(
            """INSERT INTO ops.bulletins (issued_on, source, llm_model, attempts, text_fr, text_ar, facts,
                                          check_passed, rejected_numbers)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (issued_on) DO UPDATE SET source = EXCLUDED.source, llm_model = EXCLUDED.llm_model,
                   attempts = EXCLUDED.attempts, text_fr = EXCLUDED.text_fr, text_ar = EXCLUDED.text_ar,
                   facts = EXCLUDED.facts, check_passed = EXCLUDED.check_passed,
                   rejected_numbers = EXCLUDED.rejected_numbers, created_at = now()""",
            (
                issued_on,
                b.source,
                b.llm_model,
                b.attempts,
                b.text_fr,
                b.text_ar,
                Jsonb(facts),
                b.check_passed,
                b.rejected,
            ),
        )
