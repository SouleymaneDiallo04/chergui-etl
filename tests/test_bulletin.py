import json

import pytest

from chergui.bulletin import numbers_in_text, rejected_numbers, template_bulletin, write_bulletin

FACTS = {
    "emis_le": "10 août",
    "emis_le_ar": "10 غشت",
    "annee": 2023,
    "periode": "du 11 août au 13 août",
    "periode_ar": "من 11 غشت إلى 13 غشت",
    "nombre_villes_suivies": 12,
    "nombre_villes_concernees": 1,
    "villes_concernees": ["Agadir"],
    "villes_concernees_ar": ["أكادير"],
    "plus_fort_ecart": {
        "ville": "Agadir",
        "ville_ar": "أكادير",
        "date": "11 août",
        "date_ar": "11 غشت",
        "tmax_c": 48.1,
        "ecart_normale_c": 17.8,
        "humidite_min_pct": 6,
        "probabilite_chergui_pct": 64,
    },
    "villes": [],
}


def test_numbers_in_text_reads_arabic_digits_and_decimal_comma():
    assert numbers_in_text("٤٨٫١ درجة et 17,8 °C, -3.1") == [48.1, 17.8, -3.1]


def test_exact_and_rounded_numbers_are_accepted():
    assert rejected_numbers("Agadir : 48,1 °C (environ 48), soit 17,8 °C de plus ; 64 % ; 12 villes.", FACTS) == []


def test_invented_number_is_rejected():
    assert rejected_numbers("Agadir atteindra 50 °C le 11 août.", FACTS) == ["50"]


def test_templates_pass_their_own_check():
    for facts in (FACTS, {**FACTS, "villes_concernees": [], "villes_concernees_ar": []}):
        fr, ar = template_bulletin(facts)
        assert rejected_numbers(fr, facts) == [] and rejected_numbers(ar, facts) == []


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": json.dumps(self.payload, ensure_ascii=False)}}]}


class _FakeMistral:
    """Renvoie les réponses prévues, dans l'ordre, et garde les messages reçus."""

    def __init__(self, *payloads):
        self.payloads = list(payloads)
        self.calls = []

    def post(self, url, headers, json, timeout):
        self.calls.append(json["messages"])
        return _Response(self.payloads.pop(0))


def test_llm_text_is_published_when_numbers_check_out():
    good = {"fr": "Chergui à Agadir le 11 août : 48,1 °C.", "ar": "الشركي في أكادير يوم 11 غشت: 48٫1 درجة."}
    b = write_bulletin(FACTS, api_key="k", model="m", session=_FakeMistral(good))
    assert (b.source, b.attempts, b.text_fr) == ("mistral", 1, good["fr"])


def test_hallucinated_number_triggers_retry_with_feedback():
    bad = {"fr": "Agadir : 51 °C.", "ar": "أكادير: 48 درجة."}
    good = {"fr": "Agadir : 48,1 °C.", "ar": "أكادير: 48 درجة."}
    fake = _FakeMistral(bad, good)
    b = write_bulletin(FACTS, api_key="k", model="m", session=fake)
    assert (b.source, b.attempts) == ("mistral", 2)
    assert "51" in fake.calls[1][-1]["content"]


def test_falls_back_to_template_after_two_refusals():
    bad = {"fr": "Agadir : 51 °C.", "ar": "أكادير: 51 درجة."}
    b = write_bulletin(FACTS, api_key="k", model="m", session=_FakeMistral(bad, bad))
    assert b.source == "modèle"
    assert "51" in b.rejected
    assert "48.1" in b.text_fr


@pytest.mark.parametrize("key", [None, ""])
def test_without_api_key_uses_template(monkeypatch, key):
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    b = write_bulletin(FACTS, api_key=key)
    assert (b.source, b.attempts) == ("modèle", 0)
