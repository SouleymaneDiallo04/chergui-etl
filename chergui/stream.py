"""Flux temps réel : conditions courantes des 12 villes via Kafka.

Producteur : interroge Open-Meteo (mise à jour toutes les 15 minutes) et publie un message par
ville sur `weather.current`, avec la ville pour clé.
Consommateur : écrit chaque observation de façon idempotente (clé ville + heure), évalue le signal
de Chergui et publie une alerte sur `chergui.alerts`. Les offsets ne sont validés qu'après
l'écriture en base : un redémarrage relit au pire quelques messages, sans doublon. Un message
illisible part sur `weather.current.dlq` au lieu de bloquer le flux.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime

import psycopg
import requests

from chergui.config import City

log = logging.getLogger(__name__)

TOPIC = "weather.current"
DLQ_TOPIC = "weather.current.dlq"
ALERT_TOPIC = "chergui.alerts"
CURRENT_URL = "https://api.open-meteo.com/v1/forecast"
CURRENT_VARS = "temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m"


def bootstrap() -> str:
    return os.environ.get("KAFKA_BOOTSTRAP", "127.0.0.1:29092")


@dataclass(frozen=True)
class Observation:
    city_slug: str
    observed_at: str  # AAAA-MM-JJTHH:MM, heure du Maroc
    temperature_c: float
    rh_pct: float
    wind_kmh: float | None
    wind_dir_deg: float | None

    @staticmethod
    def from_message(raw: bytes) -> Observation:
        d = json.loads(raw)
        obs = Observation(
            city_slug=str(d["city_slug"]),
            observed_at=str(d["observed_at"]),
            temperature_c=float(d["temperature_c"]),
            rh_pct=float(d["rh_pct"]),
            wind_kmh=None if d.get("wind_kmh") is None else float(d["wind_kmh"]),
            wind_dir_deg=None if d.get("wind_dir_deg") is None else float(d["wind_dir_deg"]),
        )
        datetime.fromisoformat(obs.observed_at)  # lève une erreur si l'heure est illisible
        if not (-30 <= obs.temperature_c <= 60 and 0 <= obs.rh_pct <= 100):
            raise ValueError(f"valeurs hors bornes : {obs}")
        return obs


def fetch_current(cities: list[City], session: requests.Session) -> list[Observation]:
    """Une seule requête pour toutes les villes."""
    r = session.get(
        CURRENT_URL,
        params={
            "latitude": ",".join(str(c.lat) for c in cities),
            "longitude": ",".join(str(c.lon) for c in cities),
            "current": CURRENT_VARS,
            "timezone": "Africa/Casablanca",
        },
        timeout=30,
    )
    r.raise_for_status()
    payload = r.json()
    payload = payload if isinstance(payload, list) else [payload]
    out = []
    for city, loc in zip(cities, payload, strict=True):
        cur = loc["current"]
        out.append(
            Observation(
                city.slug,
                cur["time"],
                cur["temperature_2m"],
                cur["relative_humidity_2m"],
                cur.get("wind_speed_10m"),
                cur.get("wind_direction_10m"),
            )
        )
    return out


@dataclass(frozen=True)
class Rule:
    min_anomaly_c: float
    max_rh_min_pct: float
    wind_from_min_deg: float
    wind_from_max_deg: float


def chergui_signal(obs: Observation, tmax_median_c: float | None, rule: Rule) -> tuple[bool, float | None]:
    """Les trois critères de la règle journalière, appliqués à l'observation du moment.

    La température courante est comparée à la médiane des maximales du jour : le signal ne
    s'allume donc qu'aux heures chaudes, ce qui est voulu.
    """
    if tmax_median_c is None:
        return False, None
    anomaly = obs.temperature_c - tmax_median_c
    wind_ok = obs.wind_dir_deg is not None and rule.wind_from_min_deg <= obs.wind_dir_deg <= rule.wind_from_max_deg
    return (anomaly >= rule.min_anomaly_c and obs.rh_pct <= rule.max_rh_min_pct and wind_ok), anomaly


# --- producteur ---------------------------------------------------------------------------------


def produce_forever(cities: list[City], interval_s: int = 900, once: bool = False) -> None:
    from confluent_kafka import Producer

    from chergui.extract import build_session

    producer = Producer({"bootstrap.servers": bootstrap(), "enable.idempotence": True, "acks": "all"})
    session = build_session()
    while True:
        try:
            for obs in fetch_current(cities, session):
                producer.produce(TOPIC, key=obs.city_slug, value=json.dumps(asdict(obs)).encode())
            producer.flush(30)
            log.info("%d observations publiées sur %s", len(cities), TOPIC)
        except requests.RequestException as exc:
            log.error("Open-Meteo injoignable, nouvel essai au prochain passage : %s", exc)
        if once:
            return
        time.sleep(interval_s)


# --- consommateur -------------------------------------------------------------------------------

CLIMATOLOGY_SQL = """
SELECT city_slug, tmax_median_c FROM intermediate.int_city_climatology
WHERE doy = extract(doy FROM %s::date)::int
"""
RULE_SQL = "SELECT min_anomaly_c, max_rh_min_pct, wind_from_min_deg, wind_from_max_deg FROM reference.chergui_rule"


def _store(conn: psycopg.Connection, obs: Observation, signal: bool, anomaly: float | None) -> bool:
    """Écrit l'observation ; renvoie True si une nouvelle alerte doit partir."""
    conn.execute(
        """INSERT INTO ops.live_observations
               (city_slug, observed_at, temperature_c, rh_pct, wind_kmh, wind_dir_deg, anomaly_c, chergui_signal)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (city_slug, observed_at) DO NOTHING""",
        (
            obs.city_slug,
            obs.observed_at,
            obs.temperature_c,
            obs.rh_pct,
            obs.wind_kmh,
            obs.wind_dir_deg,
            anomaly,
            signal,
        ),
    )
    if not signal:
        return False
    # Une alerte par ville et par période de 6 heures, pas une toutes les 15 minutes.
    recent = conn.execute(
        """SELECT 1 FROM ops.live_alerts WHERE city_slug = %s
           AND observed_at > %s::timestamp - interval '6 hours'""",
        (obs.city_slug, obs.observed_at),
    ).fetchone()
    return recent is None


def consume_forever(max_messages: int | None = None, idle_timeout_s: float | None = None) -> int:
    from confluent_kafka import Consumer, Producer

    from chergui.alerts import send_alert
    from chergui.config import database_url

    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap(),
            "group.id": "chergui-live",
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    producer = Producer({"bootstrap.servers": bootstrap()})
    consumer.subscribe([TOPIC])
    handled, idle_since = 0, time.monotonic()
    climatology: dict[str, float] = {}
    clim_day = None
    with psycopg.connect(database_url()) as conn:
        rule = Rule(*conn.execute(RULE_SQL).fetchone())
        while max_messages is None or handled < max_messages:
            msg = consumer.poll(1.0)
            if msg is None:
                if idle_timeout_s is not None and time.monotonic() - idle_since > idle_timeout_s:
                    break
                continue
            idle_since = time.monotonic()
            if msg.error():
                log.error("Kafka : %s", msg.error())
                continue
            try:
                obs = Observation.from_message(msg.value())
            except (ValueError, KeyError, TypeError) as exc:
                producer.produce(DLQ_TOPIC, key=msg.key(), value=msg.value(), headers={"error": str(exc)[:200]})
                producer.flush(10)
                consumer.commit(message=msg, asynchronous=False)
                log.warning("Message illisible envoyé sur %s : %s", DLQ_TOPIC, exc)
                handled += 1
                continue
            day = obs.observed_at[:10]
            if day != clim_day:
                climatology = dict(conn.execute(CLIMATOLOGY_SQL, (day,)).fetchall())
                clim_day = day
            signal, anomaly = chergui_signal(obs, climatology.get(obs.city_slug), rule)
            with conn.transaction():
                alert = _store(conn, obs, signal, anomaly)
                if alert:
                    text = (
                        f"Chergui en cours à {obs.city_slug} ({obs.observed_at}) : {obs.temperature_c:.1f} °C, "
                        f"{anomaly:+.1f} °C par rapport à la normale, humidité {obs.rh_pct:.0f} %."
                    )
                    conn.execute(
                        "INSERT INTO ops.live_alerts (city_slug, observed_at, message) VALUES (%s, %s, %s)",
                        (obs.city_slug, obs.observed_at, text),
                    )
            if alert:
                producer.produce(ALERT_TOPIC, key=obs.city_slug, value=text.encode())
                producer.flush(10)
                send_alert(text)
            consumer.commit(message=msg, asynchronous=False)  # seulement après l'écriture en base
            handled += 1
    consumer.close()
    return handled
