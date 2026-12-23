from datetime import date

import pytest

from chergui.config import City, load_cities
from chergui.extract import RawResponse, fetch_city, save_raw_file, year_windows

AGADIR = City("agadir", "Agadir", "أكادير", "Souss-Massa", 30.4278, -9.5981, True)


def test_year_windows_split_on_calendar_years():
    assert year_windows(date(2022, 11, 5), date(2024, 2, 1)) == [
        (date(2022, 11, 5), date(2022, 12, 31)),
        (date(2023, 1, 1), date(2023, 12, 31)),
        (date(2024, 1, 1), date(2024, 2, 1)),
    ]
    assert year_windows(date(2024, 3, 1), date(2024, 2, 1)) == []


def test_cities_file_is_valid():
    cities = load_cities()
    assert len(cities) == 12
    assert all(20 < c.lat < 37 and -18 < c.lon < 0 for c in cities)


class FakeResponse:
    def __init__(self, payload, url="https://archive-api.open-meteo.com/v1/archive?x"):
        self._payload, self.url = payload, url

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    def get(self, url, params, timeout):
        self.calls.append(params)
        return FakeResponse(self.payload)


def test_fetch_city_sends_expected_params(agadir_payload):
    session = FakeSession(agadir_payload)
    raw = fetch_city(session, AGADIR, date(2023, 8, 9), date(2023, 8, 12))
    params = session.calls[0]
    assert params["start_date"] == "2023-08-09" and params["timezone"] == "Africa/Casablanca"
    assert "relative_humidity_2m_min" in params["daily"]
    assert raw.city_slug == "agadir" and len(raw.sha256) == 64


def test_fetch_city_raises_on_api_error():
    session = FakeSession({"error": True, "reason": "Parameter 'start_date' is out of range"})
    with pytest.raises(RuntimeError, match="out of range"):
        fetch_city(session, AGADIR, date(1900, 1, 1), date(1900, 1, 2))


def test_raw_file_written_once(tmp_path, agadir_payload):
    raw = RawResponse("agadir", date(2023, 8, 9), date(2023, 8, 12), "u", agadir_payload, None)
    first = save_raw_file(raw, tmp_path)
    second = save_raw_file(raw, tmp_path)
    assert first == second and first.exists()
    assert len(list((tmp_path / "agadir").iterdir())) == 1


def test_hash_ignores_generation_time(agadir_payload):
    other = dict(agadir_payload, generationtime_ms=123.456)
    a = RawResponse("agadir", date(2023, 8, 9), date(2023, 8, 12), "u", agadir_payload, None)
    b = RawResponse("agadir", date(2023, 8, 9), date(2023, 8, 12), "u", other, None)
    assert a.sha256 == b.sha256
    changed = dict(agadir_payload, daily=dict(agadir_payload["daily"], temperature_2m_max=[0, 0, 0, 0]))
    assert RawResponse("agadir", date(2023, 8, 9), date(2023, 8, 12), "u", changed, None).sha256 != a.sha256
