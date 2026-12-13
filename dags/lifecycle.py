from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from airflow.sdk import Param, dag, get_current_context, task

DEFAULTS = {
    "owner": "mlops-control",
    "retries": 1,
    "retry_delay": timedelta(seconds=10),
    "execution_timeout": timedelta(minutes=5),
}


def configuration():
    from mlops.common import config_root

    ctx = get_current_context()
    return config_root(), ctx["params"]["commit"], ctx["run_id"]


@dag(
    dag_id="mlops_train_forecast",
    start_date=datetime(2026, 1, 1, tzinfo=UTC),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    max_active_tasks=2,
    dagrun_timeout=timedelta(minutes=20),
    default_args=DEFAULTS,
    params={
        "phase": Param("initial", enum=["initial", "retrain"]),
        "commit": Param("0" * 40, type="string", pattern="^[a-f0-9]{40}$"),
        "trigger": Param("manual", enum=["manual", "new_data", "drift_replay"]),
    },
    tags=["mlops", "training"],
)
def forecast_dag():
    @task
    def acquire_and_validate() -> dict:
        from mlops.training import acquire

        root, commit, _ = configuration()
        if commit == "0" * 40:
            raise ValueError("Provide the full checked-out Git commit SHA.")
        options = get_current_context()["params"]
        if options["trigger"] == "drift_replay":
            from mlops.common import read_json

            shift = read_json(root / "monitoring" / "injected_shift_replay.json")
            if options["phase"] != "retrain" or not shift["feature_drift_detected"]:
                raise ValueError(
                    "Replay trigger requires a detected feature shift and retrain phase."
                )
        source = Path(os.environ["MLOPS_SOURCE"]).resolve()
        return acquire(root, source, options["phase"], commit)

    @task
    def features_and_train(card: dict) -> dict[str, str]:
        from mlops.training import fit

        root, commit, _ = configuration()
        fit(root, card, get_current_context()["params"]["phase"], commit)
        return {"dataset_version": card["dataset_version"]}

    @task
    def offline_evaluation(pointer: dict[str, str]) -> str:
        from mlops.common import read_json
        from mlops.training import evaluate, job_dir

        root, commit, _ = configuration()
        phase = get_current_context()["params"]["phase"]
        fitted = read_json(job_dir(root, phase, commit) / "fit.json")
        if pointer["dataset_version"] != fitted["dataset_version"]:
            raise ValueError("Training output does not match the selected dataset.")
        return evaluate(root, fitted, phase, commit)["status"]

    @task
    def mlflow_registry_and_reports(card: dict, status: str) -> dict:
        from mlops.common import read_json
        from mlops.training import job_dir, register

        root, commit, run_id = configuration()
        phase = get_current_context()["params"]["phase"]
        job = job_dir(root, phase, commit)
        fitted = read_json(job / "fit.json")
        report = read_json(job / "evaluation.json")
        if status != report["status"]:
            raise ValueError("Evaluation artifact differs from the orchestrator task output.")
        return register(root, card, fitted, report, phase, commit, airflow_run_id=run_id)

    dataset = acquire_and_validate()
    trained = features_and_train(dataset)
    evaluated = offline_evaluation(trained)
    mlflow_registry_and_reports(dataset, evaluated)


@dag(
    dag_id="mlops_monitor_forecast",
    start_date=datetime(2026, 1, 1, tzinfo=UTC),
    schedule="15 7 2 * *",
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(minutes=10),
    default_args=DEFAULTS,
    params={
        "dataset_version": Param("", type="string", pattern="^([a-f0-9]{64})?$"),
        "scenario": Param("historical", enum=["historical", "injected_replay"]),
    },
    tags=["mlops", "monitoring"],
)
def monitor_dag():
    @task
    def drift_and_performance() -> dict:
        from mlops.common import config_root
        from mlops.contracts import FORECAST_MODEL
        from mlops.drift import run_monitoring
        from mlops.registry import Catalog

        root = config_root()
        parameters = get_current_context()["params"]
        active, _, _ = Catalog(root).route(FORECAST_MODEL, "airflow-monitoring")
        version = parameters["dataset_version"] or active.dataset_version
        report = run_monitoring(root, version, replay=parameters["scenario"] == "injected_replay")
        return {
            "dataset_version": version,
            "drift_detected": report["feature_drift_detected"],
            "report": report["scenario"],
        }

    drift_and_performance()


training_workflow = forecast_dag()
monitor_workflow = monitor_dag()
