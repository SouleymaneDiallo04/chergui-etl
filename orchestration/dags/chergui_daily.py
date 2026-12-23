"""Pipeline quotidien de la plateforme Chergui.

Chaque tâche appelle la même ligne de commande `chergui` que le planificateur GitHub Actions
du déploiement en ligne : une seule implémentation, deux orchestrateurs.
"""

from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.empty import EmptyOperator
from airflow.sdk import DAG, task

CHERGUI = "/opt/chergui-venv/bin/chergui"

with DAG(
    dag_id="chergui_daily",
    description="Ingestion, entrepôt, modèle, vérification et bulletin du Chergui",
    schedule="30 6 * * *",  # 7 h 30 au Maroc
    start_date=pendulum.datetime(2026, 12, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 2,
        "retry_delay": timedelta(minutes=10),
        "execution_timeout": timedelta(hours=1),
    },
    tags=["chergui", "météo", "ml"],
) as dag:

    def chergui(task_id: str, args: str, **kw) -> BashOperator:
        return BashOperator(task_id=task_id, bash_command=f"{CHERGUI} {args}", cwd="/opt/airflow/mlflow", **kw)

    ingest = chergui("ingest_era5", "run --no-raw-files")
    forecast = chergui("ingest_forecast", "forecast")
    # dbt build : modèles et 50 tests ; un test qui échoue arrête tout ce qui suit.
    build = chergui("build_warehouse", "transform --freshness")

    @task.branch(task_id="retrain_on_monday")
    def retrain_on_monday(logical_date=None) -> str:
        return "train" if logical_date.weekday() == 0 else "keep_champion"

    branch = retrain_on_monday()
    train = chergui("train", "train")
    keep = EmptyOperator(task_id="keep_champion")
    predict = chergui("predict", "predict", trigger_rule="none_failed_min_one_success")
    verify = chergui("verify_forecasts", "transform --select fct_chergui_outlook+")
    monitor = chergui("monitor_drift", "monitor --fail-on-drift")
    bulletin = chergui("bulletin", "bulletin")
    alert = chergui(
        "alert_on_failure",
        'notify "Échec du pipeline Chergui du {{ ds }} : voir Airflow, DAG chergui_daily."',
        trigger_rule="one_failed",
        retries=0,
    )

    [ingest, forecast] >> build >> branch >> [train, keep] >> predict >> verify >> [monitor, bulletin]
    [ingest, forecast, build, train, predict, verify, monitor, bulletin] >> alert
