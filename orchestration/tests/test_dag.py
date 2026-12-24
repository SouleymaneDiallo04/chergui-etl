"""Vérifie que le DAG se charge dans Airflow et que son graphe est celui attendu."""

from pathlib import Path

try:  # Airflow 3.1+
    from airflow.dag_processing.dagbag import DagBag
except ImportError:  # pragma: no cover
    from airflow.models.dagbag import DagBag

DAGS = Path(__file__).resolve().parents[1] / "dags"


def _dag():
    bag = DagBag(dag_folder=str(DAGS), include_examples=False)
    assert bag.import_errors == {}
    return bag.get_dag("chergui_daily")


def test_dag_loads_without_error():
    dag = _dag()
    assert dag is not None
    assert len(dag.tasks) == 11


def test_dag_graph():
    dag = _dag()
    down = {t.task_id: set(t.downstream_task_ids) for t in dag.tasks}
    assert "build_warehouse" in down["ingest_era5"] & down["ingest_forecast"]
    assert down["build_warehouse"] == {"retrain_on_monday", "alert_on_failure"}
    assert {"train", "keep_champion"} <= down["retrain_on_monday"]
    assert "verify_forecasts" in down["predict"]
    assert {"monitor_drift", "bulletin"} <= down["verify_forecasts"]
    assert dag.get_task("predict").trigger_rule == "none_failed_min_one_success"
    assert dag.get_task("alert_on_failure").trigger_rule == "one_failed"
