import math
from datetime import date

import pandas as pd
import pytest

from chergui.transform import MEASURES, clean, payload_to_frame


def test_payload_to_frame_flattens_daily_block(agadir_payload):
    frame = payload_to_frame(agadir_payload, "agadir")
    assert list(frame.columns) == ["city_slug", "day", *MEASURES]
    assert len(frame) == 4
    assert (frame["city_slug"] == "agadir").all()


def test_payload_without_variable_is_rejected(agadir_payload):
    del agadir_payload["daily"]["relative_humidity_2m_min"]
    with pytest.raises(ValueError, match="relative_humidity_2m_min"):
        payload_to_frame(agadir_payload, "agadir")


def test_clean_types_real_payload(agadir_payload):
    df, report = clean(payload_to_frame(agadir_payload, "agadir"))
    assert report.rows_in == report.rows_out == 4
    assert df["day"].tolist() == [date(2023, 8, d) for d in (9, 10, 11, 12)]
    assert df["tmax_c"].dtype == "float64"
    assert df.loc[df["day"] == date(2023, 8, 11), "tmax_c"].item() > 45


def _frame(**overrides):
    row = {
        "city_slug": "fes",
        "day": "2024-07-01",
        "tmax_c": 35.0,
        "tmin_c": 20.0,
        "precip_mm": 0.0,
        "wind_max_kmh": 20.0,
        "wind_dir_deg": 90.0,
        "rh_min_pct": 15.0,
        "rh_mean_pct": 30.0,
    }
    row.update(overrides)
    return pd.DataFrame([row])


def test_out_of_range_value_is_nulled_not_dropped():
    df, report = clean(_frame(tmax_c=71.0))
    assert len(df) == 1
    assert math.isnan(df["tmax_c"].item())
    assert report.out_of_range_nulled == {"tmax_c": 1}


def test_tmin_above_tmax_nulls_both():
    df, report = clean(_frame(tmax_c=20.0, tmin_c=25.0))
    assert report.inconsistent_tmin_tmax == 1
    assert math.isnan(df["tmax_c"].item()) and math.isnan(df["tmin_c"].item())


def test_north_wind_360_becomes_0():
    df, _ = clean(_frame(wind_dir_deg=360.0))
    assert df["wind_dir_deg"].item() == 0.0


def test_empty_rows_and_duplicates_are_dropped():
    empty = {m: None for m in MEASURES}
    frame = pd.concat([_frame(), _frame(tmax_c=36.0), _frame(day="2024-07-02", **empty)], ignore_index=True)
    df, report = clean(frame)
    assert report.empty_rows_dropped == 1
    assert report.duplicates_dropped == 1
    assert df["tmax_c"].item() == 36.0  # la dernière version du jour est gardée


def test_unparseable_values_become_missing():
    df, _ = clean(_frame(precip_mm="n/a"))
    assert math.isnan(df["precip_mm"].item())
