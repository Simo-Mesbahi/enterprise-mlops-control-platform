# Airflow pipelines

The training DAG mlops_train_forecast runs acquisition and quality, feature construction and training, offline evaluation, then registry and reports. All tasks execute in Airflow with an explicit timeout, one retry and a bounded active-run limit. The benchmark pins the upstream file hash and output cutoff. Missing or invalid input blocks the DAG. Monitoring has a separate monthly schedule and an explicit historical or controlled-shift run parameter.

The replay uses the Airflow CLI test runner for real isolated DagRuns and records terminal task states. Airflow's production scheduler, production authentication, external notifications and multi-worker execution are separate validation items.

~~~bash
export AIRFLOW_HOME="$PWD/.runtime/airflow"
export AIRFLOW__CORE__DAGS_FOLDER="$PWD/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export MLOPS_SOURCE="$PWD/data/WPU1017.csv"
uv run --no-sync airflow db migrate
uv run --no-sync airflow dags list-import-errors --local
~~~
