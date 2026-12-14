from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from airflow.sdk import dag, task


@dag(
    dag_id="mlops_import_steelpricing",
    start_date=datetime(2026, 12, 14, tzinfo=UTC),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 1,
        "retry_delay": timedelta(seconds=10),
        "execution_timeout": timedelta(minutes=3),
    },
    tags=["mlops", "steelpricing"],
)
def import_steelpricing():
    @task
    def verify_import_and_score():
        from mlops.common import config_root
        from mlops.steelpricing_tracking import record_candidates

        return record_candidates(
            config_root(),
            Path(os.environ["MLOPS_STEELPRICING_BUNDLE"]),
            os.environ["MLOPS_STEELPRICING_SHA256"],
        )

    verify_import_and_score()


steelpricing_workflow = import_steelpricing()
