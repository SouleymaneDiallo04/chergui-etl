import pytest

from chergui.warehouse import WAREHOUSE_DIR, dbt_env


def test_dbt_env_splits_database_url():
    env = dbt_env("postgresql://alice:s3cret@db.example.org:6543/meteo?sslmode=require")
    assert env == {
        "CHERGUI_PGHOST": "db.example.org",
        "CHERGUI_PGPORT": "6543",
        "CHERGUI_PGUSER": "alice",
        "CHERGUI_PGPASSWORD": "s3cret",
        "CHERGUI_PGDATABASE": "meteo",
        "CHERGUI_PGSSLMODE": "require",
    }


def test_dbt_env_defaults_port_and_sslmode():
    env = dbt_env("postgresql://bob@localhost/chergui")
    assert env["CHERGUI_PGPORT"] == "5432"
    assert env["CHERGUI_PGSSLMODE"] == "prefer"
    assert env["CHERGUI_PGPASSWORD"] == ""


def test_dbt_env_rejects_incomplete_url():
    with pytest.raises(ValueError, match="host"):
        dbt_env("postgresql:///chergui")


def test_warehouse_project_is_shipped():
    assert (WAREHOUSE_DIR / "dbt_project.yml").is_file()
    assert (WAREHOUSE_DIR / "profiles.yml").is_file()
