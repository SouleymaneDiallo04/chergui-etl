import json

import pytest

from chergui.alerts import send_alert
from chergui.stream import Observation, Rule, chergui_signal

RULE = Rule(min_anomaly_c=8, max_rh_min_pct=20, wind_from_min_deg=0, wind_from_max_deg=180)


def _obs(**kw):
    base = {
        "city_slug": "agadir",
        "observed_at": "2023-08-11T14:00",
        "temperature_c": 47.0,
        "rh_pct": 8.0,
        "wind_kmh": 25.0,
        "wind_dir_deg": 60.0,
    }
    return Observation(**{**base, **kw})


def test_signal_needs_heat_dryness_and_land_wind():
    assert chergui_signal(_obs(), 30.4, RULE) == (True, pytest.approx(16.6))
    assert chergui_signal(_obs(rh_pct=45), 30.4, RULE)[0] is False
    assert chergui_signal(_obs(wind_dir_deg=270), 30.4, RULE)[0] is False
    assert chergui_signal(_obs(temperature_c=33), 30.4, RULE)[0] is False
    assert chergui_signal(_obs(wind_dir_deg=None), 30.4, RULE)[0] is False


def test_signal_without_climatology_stays_off():
    assert chergui_signal(_obs(), None, RULE) == (False, None)


def test_message_roundtrip():
    raw = json.dumps(_obs().__dict__).encode()
    assert Observation.from_message(raw) == _obs()


@pytest.mark.parametrize(
    "bad",
    [
        b"pas du json",
        b'{"city_slug": "agadir"}',
        json.dumps({**_obs().__dict__, "rh_pct": 140}).encode(),
        json.dumps({**_obs().__dict__, "observed_at": "hier"}).encode(),
    ],
)
def test_malformed_messages_are_rejected(bad):
    with pytest.raises((ValueError, KeyError, TypeError)):
        Observation.from_message(bad)


class _Session:
    def __init__(self, fail=False):
        self.fail, self.sent = fail, []

    def post(self, url, json, timeout):
        import requests

        if self.fail:
            raise requests.ConnectionError("hors ligne")
        self.sent.append(json)

        class R:
            def raise_for_status(self):
                pass

        return R()


def test_alert_goes_to_webhook_in_discord_and_slack_shape():
    s = _Session()
    assert send_alert("Chergui à Agadir", webhook="https://hooks.example/x", session=s) is True
    assert s.sent == [{"content": "Chergui à Agadir", "text": "Chergui à Agadir"}]


def test_unreachable_webhook_does_not_raise():
    assert send_alert("x", webhook="https://hooks.example/x", session=_Session(fail=True)) is False


def test_no_webhook_only_logs(monkeypatch):
    monkeypatch.delenv("CHERGUI_ALERT_WEBHOOK", raising=False)
    assert send_alert("x") is False
